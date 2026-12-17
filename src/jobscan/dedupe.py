"""Stable job identity + cross-source de-duplication."""

from __future__ import annotations

import hashlib
import re
from typing import Iterable

from .models import Job
from .places import canonical

# Higher = more trusted. ATS-direct (spool) is the most reliable and the most
# ghost-job-resistant, so it wins when the same role shows up from two sources.
SOURCE_TRUST = {
    "spool": 3,
    "linkedin": 1,
    "naukri": 1,
    "indeed": 1,
    "wellfound": 1,
}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def job_id(company: str, title: str, location: str) -> str:
    """Short, stable id derived from the fields a human uses to tell jobs apart.

    Deliberately ignores source and url so the same posting from LinkedIn and
    from the company's ATS collapses to one id, however each writes the city.
    """
    return _hash(company, title, canonical(location))


def legacy_job_id(company: str, title: str, location: str) -> str:
    """The id versions up to 0.1.1 gave this job, from the location as written."""
    return _hash(company, title, location)


def _hash(company: str, title: str, location: str) -> str:
    raw = f"{_norm(company)}|{_norm(title)}|{_norm(location)}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def source_trust(source: str) -> int:
    return SOURCE_TRUST.get((source or "").lower(), 0)


def dedupe(jobs: Iterable[Job]) -> list[Job]:
    """Collapse jobs sharing a job_id, keeping the richest/most-trusted record.

    Winner = highest source trust, then longest description (more to score on).
    """
    best: dict[str, Job] = {}
    for job in jobs:
        if not job.job_id:
            job.job_id = job_id(job.company, job.title, job.location)
        current = best.get(job.job_id)
        if current is None or _is_better(job, current):
            best[job.job_id] = job
    return list(best.values())


def _is_better(candidate: Job, incumbent: Job) -> bool:
    ct, it = source_trust(candidate.source), source_trust(incumbent.source)
    if ct != it:
        return ct > it
    return len(candidate.description or "") > len(incumbent.description or "")
