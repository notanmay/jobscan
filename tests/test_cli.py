"""End-to-end CLI behaviour with the boards faked out."""

import json
from pathlib import Path

import pytest

from jobscan import cli, config, tracker
from jobscan.models import Job

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def cfg_path(tmp_path, monkeypatch):
    monkeypatch.setattr(cli.cfgmod, "apify_token", lambda: "fake")
    (tmp_path / "resume.md").write_text("## Skills\nNode.js, TypeScript\n")
    path = tmp_path / "c.yaml"
    path.write_text("resume: resume.md\nroles: [backend engineer]\nlocations: [Pune]\n")
    return path


def _fake_boards(monkeypatch, jobs, errors=None):
    seen = {}

    def fake(cfg, token):
        seen["cfg"], seen["token"] = cfg, token
        return jobs, errors or {}

    monkeypatch.setattr(cli, "run_sources", fake)
    return seen


def _jobs():
    return [
        Job(source="indeed", title="Accountant", company="A", description="ledgers"),
        Job(source="indeed", title="Backend Engineer", company="B", location="Pune",
            description="Node.js TypeScript"),
    ]


def test_example_config_matches_shipped_file():
    assert cli.EXAMPLE_CONFIG == (ROOT / "config.example.yaml").read_text(encoding="utf-8")


def test_config_flag_works_before_and_after_subcommand(cfg_path, capsys):
    assert cli.main(["show", "--config", str(cfg_path)]) == 0
    assert cli.main(["--config", str(cfg_path), "show"]) == 0


def test_scan_score_show_roundtrip(cfg_path, monkeypatch, capsys):
    _fake_boards(monkeypatch, _jobs())
    assert cli.main(["scan", "--config", str(cfg_path)]) == 0
    capsys.readouterr()

    assert cli.main(["pending", "--limit", "1", "--config", str(cfg_path)]) == 0
    batch = json.loads(capsys.readouterr().out)
    assert len(batch["jobs"]) == 1
    assert batch["jobs"][0]["title"] == "Backend Engineer"  # best pre-score first

    scores = cfg_path.with_name("scores.json")
    scores.write_text(json.dumps([{"job_id": batch["jobs"][0]["job_id"], "stars": 5}]))
    assert cli.main(["apply-scores", str(scores), "--config", str(cfg_path)]) == 0
    capsys.readouterr()

    cli.main(["pending", "--config", str(cfg_path)])
    assert json.loads(capsys.readouterr().out)["pending_count"] == batch["pending_count"] - 1


def test_scan_fails_loudly_when_no_board_works(cfg_path, monkeypatch):
    _fake_boards(monkeypatch, [], {"linkedin": "HTTP 401"})
    assert cli.main(["scan", "-c", str(cfg_path)]) == 1
    assert not cfg_path.with_name("tracking").exists()


def test_scan_source_and_days_overrides(cfg_path, monkeypatch):
    seen = _fake_boards(monkeypatch, _jobs())
    cli.main(["scan", "-c", str(cfg_path), "--source", "wellfound", "--days", "7"])
    assert seen["cfg"].enabled_sources() == ["wellfound"]
    assert seen["cfg"].freshness_days == 7
    assert seen["token"] == "fake"


def test_indeed_only_scan_needs_no_token(cfg_path, monkeypatch):
    def no_token():
        raise config.ConfigError("not set")

    monkeypatch.setattr(cli.cfgmod, "apify_token", no_token)
    _fake_boards(monkeypatch, _jobs())
    assert cli.main(["scan", "-c", str(cfg_path), "--source", "indeed"]) == 0
    assert cli.main(["scan", "-c", str(cfg_path)]) == 1


@pytest.mark.parametrize("line", ["roles: backend engineer", "roles: { a: b }"])
def test_bad_config_is_a_clean_error(tmp_path, line):
    path = tmp_path / "c.yaml"
    path.write_text(f"resume: r.md\n{line}\nlocations: [Pune]\n")
    with pytest.raises(config.ConfigError):
        config.load(path)


@pytest.mark.parametrize("name", ["resume.pdf", "missing.md"])
def test_unusable_resume_is_refused(cfg_path, name, capsys):
    cfg_path.with_name("resume.pdf").write_bytes(b"%PDF-1.7 \xff")
    cfg_path.write_text(cfg_path.read_text().replace("resume.md", name))
    for command in ("scan", "pending"):  # never score against garbage or nothing
        assert cli.main([command, "-c", str(cfg_path)]) == 1
        assert "resume" in capsys.readouterr().err


def test_tilde_in_resume_path():
    cfg = config.Config(resume="~/r.md", roles=["x"], locations=["y"])
    assert cfg.resume_path == (Path.home() / "r.md").resolve()


def test_new_output_folder_ignores_itself_in_git(tmp_path):
    job = Job(source="indeed", title="T", company="C", job_id="abc", prescore=1.0)
    tracker.merge(tmp_path / "tracking" / "tracker.csv", [job], 0.2)
    assert (tmp_path / "tracking" / ".gitignore").read_text() == "*\n"

    tracker.merge(tmp_path / "tracker.csv", [job], 0.2)  # the user's own folder
    assert not (tmp_path / ".gitignore").exists()


def test_interrupted_write_keeps_the_old_tracker(tmp_path, monkeypatch):
    out = tmp_path / "tracker.csv"
    job = Job(source="indeed", title="T", company="C", job_id="abc", prescore=1.0)
    tracker.merge(out, [job], 0.2)
    before = out.read_text()

    def boom(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(tracker.csv.DictWriter, "writerow", boom)
    with pytest.raises(KeyboardInterrupt):
        tracker.merge(out, [job], 0.2)
    assert out.read_text() == before


@pytest.mark.parametrize("value", ["3", "-1"])
def test_min_keep_outside_0_to_1_is_refused(tmp_path, value):
    path = tmp_path / "config.yaml"
    path.write_text(cli.EXAMPLE_CONFIG.replace("min_keep: 0.2", f"min_keep: {value}"))
    with pytest.raises(config.ConfigError, match="between 0 and 1"):
        config.load(path)


def test_show_hides_jobs_below_min_stars(cfg_path, capsys):
    cfg_path.write_text(cfg_path.read_text() + "min_stars: 3\noutput: t.csv\n")
    jobs = [Job(source="indeed", title=t, company=t, job_id=t, prescore=1.0)
            for t in ("Great", "Okay", "Poor", "Unrated")]
    out = cfg_path.with_name("t.csv")
    tracker.merge(out, jobs, 0.2)
    tracker.apply_scores(out, [{"job_id": "Great", "stars": 5}, {"job_id": "Okay", "stars": 3},
                               {"job_id": "Poor", "stars": 2}])

    cli.main(["show", "--config", str(cfg_path)])
    text = capsys.readouterr().out
    assert "Great" in text and "Okay" in text and "Poor" not in text
    assert "1 rated below 3 stars, 1 not rated yet" in text

    cli.main(["show", "--min-stars", "0", "--config", str(cfg_path)])
    assert "Poor" in capsys.readouterr().out


def test_unusable_tracker_stops_a_scan_before_it_costs_money(cfg_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "run_sources", lambda *a: pytest.fail("scanned anyway"))
    cfg_path.write_text(cfg_path.read_text() + "output: t.csv\n")
    cfg_path.with_name("t.csv").write_text("title,notes\nSRE,mine\n")
    assert cli.main(["scan", "--config", str(cfg_path)]) == 1
    assert "job_id" in capsys.readouterr().err
