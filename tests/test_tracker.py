import csv

import pytest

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


def _table(path):
    with path.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.reader(f))


def _save(path, table, encoding="utf-8"):
    with path.open("w", newline="", encoding=encoding) as f:
        csv.writer(f).writerows(table)


def _edit(path, encoding="utf-8", **values):
    """Change the only row's cells the way a spreadsheet would: rewrite the whole file."""
    header, row = _table(path)
    for column, value in values.items():
        if column not in header:
            header, row = header + [column], row + [""]
        row[header.index(column)] = value
    _save(path, [header, row], encoding)


def test_file_saved_by_excel_with_a_bom_keeps_user_data(tmp_path):
    out = tmp_path / "tracker.csv"
    tracker.merge(out, [_job()], 0.2)
    _edit(out, encoding="utf-8-sig", status="applied", notes="call Priya")
    assert out.read_bytes().startswith(b"\xef\xbb\xbf")

    summary = tracker.merge(out, [_job(), _job(title="SRE")], 0.2)
    assert summary["total"] == 2
    row = tracker.read_rows(out)[_job().job_id]
    assert (row["status"], row["notes"]) == ("applied", "call Priya")


@pytest.mark.parametrize("write", [
    lambda out: tracker.merge(out, [_job()], 0.2),
    lambda out: tracker.apply_scores(out, [{"job_id": "x", "stars": 5}]),
])
@pytest.mark.parametrize("content", [
    "id,title,status\n1,Backend Engineer,applied\n",             # column renamed
    "job_id;title;status\nabc;Backend Engineer;applied\n",       # saved with semicolons
    "job_id,title,status\n,Backend Engineer,applied\n",          # ids cleared
])
def test_tracker_without_any_job_id_is_not_overwritten(tmp_path, content, write):
    out = tmp_path / "tracker.csv"
    out.write_text(content)
    with pytest.raises(tracker.TrackerError, match="job_id"):
        write(out)
    assert out.read_text() == content


def test_tracker_with_only_a_header_or_blank_rows_is_usable(tmp_path):
    out = tmp_path / "tracker.csv"
    out.write_text("title,status\n,\n\n")
    assert tracker.merge(out, [_job()], 0.2)["total"] == 1


def test_non_utf8_file_is_a_clear_error(tmp_path):
    out = tmp_path / "tracker.csv"
    out.write_bytes("job_id,notes\nabc,caf\u00e9\n".encode("cp1252"))
    with pytest.raises(tracker.TrackerError, match="UTF-8"):
        tracker.merge(out, [_job()], 0.2)


def test_columns_the_user_added_are_preserved(tmp_path):
    out = tmp_path / "tracker.csv"
    tracker.merge(out, [_job()], 0.2)
    _edit(out, recruiter="Asha", interview="Friday")

    tracker.merge(out, [_job(), _job(title="SRE")], 0.2)
    tracker.apply_scores(out, [{"job_id": _job().job_id, "stars": 4}])
    row = tracker.read_rows(out)[_job().job_id]
    assert (row["recruiter"], row["interview"], row["score"]) == ("Asha", "Friday", "4")
    assert _table(out)[0][-2:] == ["recruiter", "interview"]


def test_columns_without_a_header_are_preserved(tmp_path):
    out = tmp_path / "tracker.csv"
    tracker.merge(out, [_job()], 0.2)
    header, row = _table(out)
    _save(out, [header + ["", ""], row + ["first", "second"]])
    tracker.merge(out, [_job()], 0.2)
    assert _table(out)[1][-2:] == ["first", "second"]


@pytest.mark.parametrize("mangled", ["1.23457E+11", "12345678901", ""])
def test_ids_damaged_by_a_spreadsheet_are_repaired(tmp_path, mangled):
    """Excel reads an all-digit id as a number and saves it as 1.23457E+11."""
    out = tmp_path / "tracker.csv"
    tracker.merge(out, [_job(), _job(title="SRE")], 0.2)
    header, *rows = _table(out)
    rows[0][0], rows[0][header.index("notes")] = mangled, "keep me"
    _save(out, [header, *rows])

    assert tracker.merge(out, [_job()], 0.2)["total"] == 2
    assert tracker.read_rows(out)[_job().job_id]["notes"] == "keep me"


# --- rows saved before locations were normalized ---

def _old_tracker(path, *entries):
    """A tracker as the previous version wrote it: ids from the raw location text."""
    rows, descriptions = {}, {}
    for location, values in entries:
        jid = dedupe.legacy_job_id("Acme", "Backend Engineer", location)
        rows[jid] = {"job_id": jid, "title": "Backend Engineer", "company": "Acme",
                     "location": location, "status": "new", "first_seen": "2026-12-01",
                     "last_seen": "2026-12-01", **values}
        descriptions[jid] = f"jd from {location}"
    tracker._write(path, rows, descriptions)


def test_old_row_keeps_its_data_after_the_id_change(tmp_path):
    out = tmp_path / "tracker.csv"
    _old_tracker(out, ("Bangalore, Karnataka, India", {
        "status": "applied", "notes": "call Priya", "score": "4", "verdict": "good",
        "score_reason": "fits"}))

    summary = tracker.merge(out, [_job(location="Bengaluru", description="")], 0.2)
    assert summary == {"added": 0, "updated": 1, "filtered": 0, "total": 1}
    row = tracker.read_rows(out)[_job().job_id]
    assert (row["status"], row["notes"], row["score"], row["score_reason"], row["first_seen"]) == (
        "applied", "call Priya", "4", "fits", "2026-12-01")
    assert tracker.read_descriptions(out)[_job().job_id] == "jd from Bangalore, Karnataka, India"


def test_old_rows_for_the_same_job_are_combined_without_losing_data(tmp_path):
    out = tmp_path / "tracker.csv"
    _old_tracker(
        out,
        ("Bengaluru", {"status": "scored", "score": "4", "verdict": "good", "score_reason": "a",
                       "last_seen": "2026-12-05"}),
        ("Bangalore", {"status": "applied", "notes": "call Priya", "recruiter": "Asha",
                       "first_seen": "2026-11-20"}),
        ("Bengaluru, Karnataka, India", {"status": "rejected", "notes": "too far", "score": "2",
                                         "verdict": "weak", "score_reason": "b"}),
        ("Pune", {"status": "interested"}),
    )
    rows = tracker.read_rows(out)
    assert len(rows) == 2
    row = rows[_job().job_id]
    assert row["status"] == "applied"
    for kept in ("call Priya", "too far", "rejected"):
        assert kept in row["notes"]
    assert (row["score"], row["verdict"], row["score_reason"]) == ("4", "good", "a")
    assert (row["first_seen"], row["last_seen"]) == ("2026-11-20", "2026-12-05")
    assert row["recruiter"] == "Asha"
    assert rows[_job(location="Pune").job_id]["status"] == "interested"


def test_combining_old_rows_is_stable(tmp_path):
    out = tmp_path / "tracker.csv"
    _old_tracker(out, ("Bengaluru", {"notes": "a"}), ("Bangalore", {"notes": "b"}))
    first = tracker.read_rows(out)
    tracker._write(out, first, tracker.read_descriptions(out))
    assert tracker.read_rows(out) == first


def test_old_row_is_found_even_if_the_user_edited_its_title(tmp_path):
    out = tmp_path / "tracker.csv"
    _old_tracker(out, ("Bangalore", {"notes": "mine", "title": "Backend Engineer (nice one)"}))
    tracker.merge(out, [_job(location="Bangalore")], 0.2)
    rows = tracker.read_rows(out)
    assert list(rows) == [_job().job_id]
    assert rows[_job().job_id]["notes"] == "mine"


def test_scores_prepared_before_the_id_change_still_apply(tmp_path):
    out = tmp_path / "tracker.csv"
    _old_tracker(out, ("Bangalore", {}))
    old_id = dedupe.legacy_job_id("Acme", "Backend Engineer", "Bangalore")
    assert tracker.apply_scores(out, [{"job_id": old_id, "stars": 5}])["applied"] == 1
    assert tracker.read_rows(out)[_job().job_id]["score"] == "5"
