"""Indeed: venv provisioning and the subprocess hand-off, without network."""

import json
import subprocess
from types import SimpleNamespace

import pytest

from jobscan import bootstrap
from jobscan.config import Config
from jobscan.sources import jobspy_source


def test_existing_venv_is_reused(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path))
    monkeypatch.setattr(bootstrap, "_probe", lambda py, code: True)
    monkeypatch.setattr(bootstrap.subprocess, "run", lambda *a, **k: pytest.fail("reinstalled"))
    assert bootstrap.ensure_jobspy_python().startswith(str(tmp_path))


def test_broken_venv_is_rebuilt_from_scratch(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path))
    commands = []
    # broken at first, importable once the install has run
    monkeypatch.setattr(bootstrap, "_probe", lambda py, code: len(commands) == 2)
    monkeypatch.setattr(bootstrap, "_base_python", lambda: "py")
    monkeypatch.setattr(bootstrap.subprocess, "run", lambda cmd, **k: commands.append(cmd))
    bootstrap.ensure_jobspy_python()
    assert "--clear" in commands[0]
    assert bootstrap.JOBSPY_SPEC in commands[1]


def test_old_python_looks_for_a_newer_one(monkeypatch):
    monkeypatch.setattr(bootstrap.sys, "version_info", (3, 9, 6))
    monkeypatch.setattr(bootstrap.shutil, "which",
                        lambda name, path: "/x/python3.12" if name == "python3.12" else None)
    monkeypatch.setattr(bootstrap, "_probe", lambda py, code: True)
    assert bootstrap._base_python() == "/x/python3.12"

    monkeypatch.setattr(bootstrap.shutil, "which", lambda name, path: None)
    with pytest.raises(bootstrap.BootstrapError, match="3.10"):
        bootstrap._base_python()


def test_search_uses_keywords_region_wide(monkeypatch):
    sent = {}

    def fake_run(cmd, input, **kw):
        sent.update(json.loads(input))
        row = {"title": "Backend", "company": "Acme", "location": "KA, India",
               "job_url": "https://in.indeed.com/1", "min_amount": None}
        return SimpleNamespace(returncode=0, stdout=json.dumps([row]), stderr="")

    monkeypatch.setattr(jobspy_source, "ensure_jobspy_python", lambda: "py")
    monkeypatch.setattr(subprocess, "run", fake_run)
    cfg = Config(resume="r", roles=["x"], locations=["Bengaluru"], keywords=["a", "b"],
                 freshness_days=2)
    jobs = jobspy_source.search(cfg)
    assert sent["search_terms"] == ["a", "b"]
    assert sent["location"] == "India"
    assert sent["hours_old"] == 48
    assert jobs[0].company == "Acme" and jobs[0].salary == ""
