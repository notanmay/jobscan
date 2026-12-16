"""Cheap, deterministic stage-1 relevance signal (0..1).

Not the real scoring — that's Claude's job. This only exists to filter the
obvious misfits before Claude looks at anything, so we don't spend attention
scoring a 'Staff, 10+ yrs' role for a 4-YOE candidate.
"""

from __future__ import annotations

import re

from .config import Config
from .models import Job
from .profile import Profile

_WORD = re.compile(r"[a-z0-9+#.]+")
_EXP_RANGE = re.compile(r"(\d{1,2})\s*(?:-|to)\s*(\d{1,2})")
_EXP_MIN = re.compile(r"(\d{1,2})\s*\+")


def _tokens(s: str) -> set[str]:
    return set(_WORD.findall((s or "").lower()))


def prescore(job: Job, profile: Profile, config: Config) -> float:
    role = _role_match(job.title, config.roles, profile.titles)
    skill = _skill_hits(job, profile)
    exp = _exp_fit(job.experience_required, config)
    loc = _loc_fit(job, config)
    score = 0.40 * role + 0.30 * skill + 0.15 * exp + 0.15 * loc
    return round(min(1.0, score), 3)


def _role_match(title: str, roles: list[str], past_titles: list[str]) -> float:
    title_tokens = _tokens(title)
    if not title_tokens:
        return 0.0
    best = 0.0
    for phrase in list(roles) + list(past_titles):
        pt = _tokens(phrase)
        if not pt:
            continue
        overlap = len(pt & title_tokens) / len(pt)
        best = max(best, overlap)
    return best


def _skill_hits(job: Job, profile: Profile) -> float:
    if not profile.skills:
        return 0.5  # neutral when we couldn't parse skills
    haystack = f"{job.title} {job.description} {job.experience_required}".lower()
    hits = sum(1 for s in profile.skills if s.lower() in haystack)
    return min(1.0, hits / 5.0)


def _exp_fit(experience_required: str, config: Config) -> float:
    lo, hi = _parse_exp(experience_required)
    if lo is None and hi is None:
        return 0.5  # unknown -> neutral
    lo = lo if lo is not None else 0
    hi = hi if hi is not None else 99
    # overlap between the job's band and the candidate's acceptable band
    if hi < config.exp_min or lo > config.exp_max:
        return 0.0
    return 1.0


def _parse_exp(text: str):
    if not text:
        return None, None
    m = _EXP_RANGE.search(text)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = _EXP_MIN.search(text)
    if m:
        return int(m.group(1)), None
    m = re.search(r"(\d{1,2})", text)
    if m:
        v = int(m.group(1))
        return v, v
    return None, None


def _loc_fit(job: Job, config: Config) -> float:
    if str(job.remote).strip().lower() in {"true", "yes", "1", "remote"}:
        return 1.0
    loc = (job.location or "").lower()
    for city in config.cities():
        if city.lower() in loc:
            return 1.0
    return 0.3
