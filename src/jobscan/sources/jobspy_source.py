"""Indeed via JobSpy. JobSpy is provisioned into a private venv on first run
(see jobscan.bootstrap) and the scrape runs there as a subprocess, so the
jobscan process itself stays dependency-free."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from ..bootstrap import ensure_jobspy_python
from ..config import Config
from ..models import Job
from .base import s

NEEDS_TOKEN = False

_WORKER = Path(__file__).with_name("_jobspy_worker.py")


def search(config: Config, token: str | None = None) -> list[Job]:
    py = ensure_jobspy_python()  # raises BootstrapError if setup fails

    params = {
        "search_terms": config.search_keywords(),
        "location": config.search_location,
        "country_indeed": config.country_indeed,
        "results_wanted": config.results_wanted,
        "hours_old": config.freshness_days * 24,
    }

    proc = subprocess.run(
        [py, "-I", "-X", "utf8", str(_WORKER)],
        input=json.dumps(params),
        capture_output=True,
        encoding="utf-8",
        timeout=900,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            "Indeed scrape failed in the JobSpy worker:\n"
            + (proc.stderr or "").strip()[-800:]
        )

    for line in proc.stderr.splitlines():
        if line.startswith("  ! "):  # the worker's own warnings, not JobSpy's logging
            print(line, file=sys.stderr)
    rows = json.loads(proc.stdout or "[]")
    return [_to_job(row) for row in rows]


def _to_job(row: dict) -> Job:
    return Job(
        source="indeed",
        title=s(row.get("title")),
        company=s(row.get("company")),
        location=s(row.get("location")),
        remote=s(row.get("is_remote")),
        url=s(row.get("job_url_direct")) or s(row.get("job_url")),
        posted_at=s(row.get("date_posted")),
        salary=_salary(row),
        experience_required=s(row.get("experience_range")),
        description=s(row.get("description")),
    )


def _salary(row: dict) -> str:
    mn, mx = s(row.get("min_amount")), s(row.get("max_amount"))
    if not (mn or mx):
        return ""
    cur = s(row.get("currency"))
    interval = s(row.get("interval"))
    return " ".join(p for p in (cur, f"{mn}-{mx}", interval) if p).strip()
