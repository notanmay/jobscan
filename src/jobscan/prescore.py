"""Cheap, deterministic stage-1 relevance signal (0..1).

Not the real scoring: that's Claude's job. It decides which jobs Claude looks at
first, and filters the obvious misfits, so we don't spend attention scoring a
'Staff, 10+ yrs' role for a 4-YOE candidate.
"""

from __future__ import annotations

import re

from .config import Config
from .models import Job
from .profile import Profile

_WORD = re.compile(r"[a-z0-9+#.]+")
_EXP_RANGE = re.compile(r"(\d{1,2})\s*(?:-|to)\s*(\d{1,2})")
_EXP_MIN = re.compile(r"(\d{1,2})\s*\+")

# "3-5 years", "8+ yrs", "5 years" in a description.
_YEARS = re.compile(
    r"(?<![\d.$])(\d{1,2})\s*\+?\s*(?:(?:-|–|—|to)\s*(\d{1,2})\s*\+?\s*)?(?:years?|yrs?)\b", re.I)
_EXPERIENCE = re.compile(r"experience|\bexp\b", re.I)

# Years a title implies. Most boards give no number of years, only a title.
_EXECUTIVE = {"principal", "staff", "director", "vp", "avp", "svp", "president", "head", "chief"}
_SENIOR = {"senior", "sr", "lead"}
_JUNIOR = {"intern", "internship", "trainee", "fresher", "apprentice"}
_EXECUTIVE_YEARS = 8
_SENIOR_YEARS = 5


def _tokens(s: str) -> set[str]:
    return set(_WORD.findall((s or "").lower()))


def prescore(job: Job, profile: Profile, config: Config) -> float:
    role = _role_match(job.title, config.roles, profile.titles)
    skill = _skill_hits(job, profile)
    exp = _exp_fit(job, profile, config)
    loc = _loc_fit(job, config)
    score = 0.35 * role + 0.25 * skill + 0.30 * exp + 0.10 * loc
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
    hits = sum(1 for s in profile.skills if _mentions(haystack, s.lower()))
    return min(1.0, hits / 8.0)


def _mentions(haystack: str, skill: str) -> bool:
    """Whole-word match, so 'Git' isn't found in 'digital'. Allows for common spelling
    differences: Node.js / NodeJS, REST API / REST APIs."""
    pattern = re.escape(skill).replace(r"\.", r"[. ]?")
    return re.search(rf"(?<![a-z0-9]){pattern}s?(?![a-z0-9])", haystack) is not None


def _exp_fit(job: Job, profile: Profile, config: Config) -> float:
    """1 when the years asked for fit the user's band, falling to 0 as they move away."""
    lo, hi = _years(job)

    # A title the user already holds or is looking for says nothing about a mismatch.
    own = set().union(*(_tokens(t) for t in [*config.roles, *profile.titles]))
    title = {w.strip(".") for w in _tokens(job.title)} - own
    if title & _EXECUTIVE:
        lo = max(lo or 0, _EXECUTIVE_YEARS)
        hi = max(hi, lo) if hi is not None else None
    elif lo is None and hi is None and title & _SENIOR:
        lo = _SENIOR_YEARS
    elif lo is None and hi is None and title & _JUNIOR:
        hi = 0

    if lo is None and hi is None:
        return 0.5  # unknown -> neutral
    lo = lo if lo is not None else 0
    hi = hi if hi is not None else 99
    gap = max(lo - config.exp_max, config.exp_min - hi, 0)
    return max(0.0, 1.0 - gap / 2) if gap else 1.0


def _years(job: Job):
    lo, hi = _parse_exp(job.experience_required)
    if lo is None and hi is None:
        lo, hi = _years_in_text(job.description)
    return lo, hi


def years_asked(job: Job) -> str:
    """The experience a job asks for, such as "3-5 years", or "" if it doesn't say."""
    lo, hi = _years(job)
    if lo is None:
        return ""
    return f"{lo}-{hi} years" if hi is not None else f"{lo}+ years"


def _years_in_text(text: str):
    """First "N years" near the word experience. Skips "20 years of history"."""
    for m in _YEARS.finditer(text or ""):
        lo = int(m.group(1))
        hi = int(m.group(2)) if m.group(2) else None
        if lo > 20 or (hi is not None and hi < lo):
            continue
        if _EXPERIENCE.search(text[max(0, m.start() - 60):m.end() + 60]):
            return lo, hi
    return None, None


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
