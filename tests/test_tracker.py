from jobscan import dedupe, tracker
from jobscan.models import Job


def _job(title="Backend Engineer", company="Acme", location="Bengaluru",
         description="jd text", prescore=1.0, source="indeed"):
    j = Job(source=source, title=title, company=company, location=location,
            description=description)
    j.job_id = dedupe.job_id(company, title, location)
    j.prescore = prescore
    return j


def test_merge_creates_then_updates_without_duplicating(tmp_path):
    out = tmp_path / "tracker.csv"
    s1 = tracker.merge(out, [_job()], 0.2)
    assert s1 == {"added": 1, "updated": 0, "filtered": 0, "total": 1}

    s2 = tracker.merge(out, [_job(description="fresher jd")], 0.2)
    assert s2["added"] == 0
    assert s2["updated"] == 1
    assert s2["total"] == 1  # same job_id -> no duplicate row


def test_rescan_preserves_user_status_and_notes(tmp_path):
    out = tmp_path / "tracker.csv"
    tracker.merge(out, [_job()], 0.2)

    rows = tracker.read_rows(out)
    jid = next(iter(rows))
    rows[jid]["status"] = "applied"
    rows[jid]["notes"] = "referred by a friend"
    tracker._write(out, rows, tracker.read_descriptions(out))

    tracker.merge(out, [_job(description="new jd")], 0.2)
    after = tracker.read_rows(out)
    assert after[jid]["status"] == "applied"
    assert after[jid]["notes"] == "referred by a friend"
    # volatile fields still refresh
    assert after[jid]["description_excerpt"] == "new jd"


def test_low_prescore_is_filtered_not_new(tmp_path):
    out = tmp_path / "tracker.csv"
    s = tracker.merge(out, [_job(prescore=0.05)], 0.2)
    assert s["filtered"] == 1 and s["added"] == 0
    assert next(iter(tracker.read_rows(out).values()))["status"] == "filtered"


def test_full_description_goes_to_sidecar_not_csv(tmp_path):
    out = tmp_path / "tracker.csv"
    long_jd = "word " * 400
    tracker.merge(out, [_job(description=long_jd)], 0.2)
    jid = next(iter(tracker.read_rows(out)))
    assert tracker.read_descriptions(out)[jid].strip() == long_jd.strip()
    # the CSV keeps only an excerpt
    assert len(tracker.read_rows(out)[jid]["description_excerpt"]) <= 500


def test_apply_scores_roundtrip(tmp_path):
    out = tmp_path / "tracker.csv"
    j = _job()
    tracker.merge(out, [j], 0.2)
    summary = tracker.apply_scores(out, [{
        "job_id": j.job_id, "stars": 4, "verdict": "good",
        "matched_skills": ["Go", "Kubernetes"], "missing_skills": ["Kafka"],
        "reason": "solid backend fit",
    }])
    assert summary == {"applied": 1, "skipped": 0}
    row = tracker.read_rows(out)[j.job_id]
    assert row["score"] == "4"
    assert row["verdict"] == "good"
    assert row["matched_skills"] == "Go; Kubernetes"
    assert row["missing_skills"] == "Kafka"
    assert row["status"] == "scored"


def test_apply_scores_keeps_user_status(tmp_path):
    out = tmp_path / "tracker.csv"
    j = _job()
    tracker.merge(out, [j], 0.2)
    rows = tracker.read_rows(out)
    rows[j.job_id]["status"] = "applied"
    tracker._write(out, rows, tracker.read_descriptions(out))

    tracker.apply_scores(out, [{"job_id": j.job_id, "stars": 5, "verdict": "strong",
                                "reason": "x"}])
    row = tracker.read_rows(out)[j.job_id]
    assert row["score"] == "5"          # score still written
    assert row["status"] == "applied"   # but user status preserved


def test_apply_scores_clamps_and_skips_unknown(tmp_path):
    out = tmp_path / "tracker.csv"
    j = _job()
    tracker.merge(out, [j], 0.2)
    summary = tracker.apply_scores(out, [
        {"job_id": j.job_id, "stars": 9},       # clamped to 5
        {"job_id": "deadbeef", "stars": 3},     # unknown -> skipped
    ])
    assert summary == {"applied": 1, "skipped": 1}
    assert tracker.read_rows(out)[j.job_id]["score"] == "5"
