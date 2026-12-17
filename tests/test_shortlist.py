"""Choosing the day's jobs to rate: shortlist -> pick -> pending."""

import json

import pytest

from jobscan import cli, config, shortlist, tracker
from jobscan.models import Job


@pytest.fixture
def project(tmp_path):
    (tmp_path / "resume.md").write_text("## Skills\nJira\n")
    path = tmp_path / "c.yaml"
    path.write_text("resume: resume.md\nroles: [x]\nlocations: [Pune]\noutput: t.csv\n"
                    "rate_per_day: 2\n")
    return path


def _add(project, *ids, description=""):
    tracker.merge(project.with_name("t.csv"), [
        Job(source="indeed", title=f"Job {i}", company="C", job_id=i, prescore=1 - n / 1000,
            description=description) for n, i in enumerate(ids)], 0.0)


def _age(project, *ids):
    out = project.with_name("t.csv")
    rows = tracker.read_rows(out)
    for i in ids:
        rows[i]["first_seen"] = "2020-01-01"
    tracker._write(out, rows, tracker.read_descriptions(out))


def _run(project, capsys, *args):
    code = cli.main([*args, "--config", str(project)])
    out = capsys.readouterr()
    return code, out.out + out.err


def _pending(project, capsys):
    data = json.loads(_run(project, capsys, "pending")[1])
    return [j["job_id"] for j in data["jobs"]], data["pending_count"], data["not_selected"]


def test_only_picked_jobs_are_rated_and_the_day_has_a_limit(project, capsys):
    _add(project, "old", "a", "b", "c", "d")
    _age(project, "old")
    _, text = _run(project, capsys, "shortlist")
    assert "Pick the best 2" in text and "Job c" in text and "Job old" not in text
    assert _pending(project, capsys) == ([], 0, 5)  # nothing is rated before picking

    code, text = _run(project, capsys, "pick", "b", "c", "d")
    assert code == 1 and "only 2" in text
    assert _run(project, capsys, "pick", "d,b")[0] == 0
    assert _pending(project, capsys) == (["b", "d"], 2, 3)

    tracker.apply_scores(project.with_name("t.csv"), [{"job_id": "b", "stars": 4}])
    assert _pending(project, capsys) == (["d"], 1, 3)
    assert "Nothing to choose" in _run(project, capsys, "shortlist")[1]
    assert _run(project, capsys, "pick", "a")[0] == 1  # today's two are used up


def test_more_goes_beyond_the_limit_and_the_day(project, capsys):
    _add(project, "old", "a", "b", "c", "d")
    _age(project, "old")
    _run(project, capsys, "pick", "a", "b")
    assert "Job old" in _run(project, capsys, "shortlist", "--more", "1")[1]
    assert _run(project, capsys, "pick", "--more", "1", "old")[0] == 0
    assert _pending(project, capsys)[1] == 3


def test_a_small_day_needs_no_picking(project, capsys):
    _add(project, "a", "b")
    assert "Nothing to choose" in _run(project, capsys, "shortlist")[1]
    assert _pending(project, capsys) == (["a", "b"], 2, 0)


def test_zero_rates_everything(project, capsys):
    project.write_text(project.read_text().replace("per_day: 2", "per_day: 0"))
    _add(project, "old", "a", "b", "c")
    _age(project, "old")
    assert "Nothing to choose" in _run(project, capsys, "shortlist")[1]
    assert _pending(project, capsys)[1:] == (4, 0)


def test_rescan_keeps_a_pick(project, capsys):
    _add(project, "a", "b", "c")
    _run(project, capsys, "pick", "c")
    _add(project, "a", "b", "c")
    assert _pending(project, capsys)[0] == ["c"]


def test_unknown_and_rated_ids_are_skipped(project, capsys):
    _add(project, "a", "b", "c")
    tracker.apply_scores(project.with_name("t.csv"), [{"job_id": "a", "stars": 4}])
    assert "Picked 0 jobs" in _run(project, capsys, "pick", "a")[1]
    assert "1 skipped" in _run(project, capsys, "pick", "zzz")[1]


def test_big_list_is_paged_to_fit_command_output(project, capsys):
    ids = [f"j{n:03}" for n in range(350)]
    _add(project, *ids, description="About us. Requirements: " + "jira " * 100)
    _, first = _run(project, capsys, "shortlist")
    count = int(first.split("Page 1 of ")[1].split(".")[0])
    texts = [first] + [_run(project, capsys, "shortlist", "--page", str(n))[1]
                       for n in range(2, count + 1)]
    assert count > 1 and all(len(t) < 30_000 for t in texts)
    listed = [line[:4] for t in texts for line in t.splitlines() if line.startswith("j")]
    listed = [i for i in listed if i != "job_"]
    assert listed == ids[:shortlist.MAX_JOBS]
    assert _run(project, capsys, "shortlist", "--page", str(count + 1))[0] == 1


def test_line_shows_years_and_the_requirements():
    text = "<p>We sell shoes.</p><b>Requirements</b>\n3-5 years of experience with Jira"
    line = shortlist._line({"job_id": "x", "title": "PM", "company": "C", "location": "Pune"}, text)
    assert line == ("x | PM | C | Pune | 3-5 years | "
                    "Requirements 3-5 years of experience with Jira")


def test_default_is_50_and_negative_is_refused(project):
    text = project.read_text()
    project.write_text(text.replace("rate_per_day: 2\n", ""))
    assert config.load(project).rate_per_day == 50
    project.write_text(text.replace("per_day: 2", "per_day: -1"))
    with pytest.raises(config.ConfigError, match="rate_per_day"):
        config.load(project)
