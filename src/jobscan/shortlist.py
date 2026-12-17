"""Lists the latest day's new jobs, one line each, so Claude can pick which to rate."""

from __future__ import annotations

import re

from .models import Job
from .prescore import years_asked

MAX_JOBS = 300       # on a bigger day the pre-score drops the least likely ones
PAGE_CHARS = 24_000  # Claude Code cuts command output at 30,000
_SNIPPET = 250

_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_MARKUP = re.compile(r"<[^>]+>|&#?\w+;|[*#_\\]+")
_REQUIREMENTS = re.compile(
    r"requirements?\b|qualifications?\b|what you.{0,3}ll (?:need|bring)|who you are"
    r"|we.{0,3}re looking for|must[- ]have|(?:required|key) skills|skills (?:and|&|required)"
    r"|experience (?:required|with|in)\b|you have\b|\d\+?(?: ?(?:-|–|to) ?\d+)?\+? years", re.I)


def choices(rows: dict[str, dict], per_day: int) -> tuple[list[dict], int]:
    """(the latest day's unrated jobs, how many of them may still be picked)."""
    unrated = [r for r in rows.values() if r.get("status") == "new"]
    if not per_day:
        return unrated, len(unrated)
    # Only dates as jobscan writes them: a spreadsheet may have reformatted older ones.
    days = [d for d in (r.get("first_seen") or "" for r in rows.values()) if _ISO_DATE.fullmatch(d)]
    if not days:
        return unrated, per_day
    latest = [r for r in rows.values() if r.get("first_seen") == max(days)]
    used = sum(bool(r.get("score")) or r.get("status") == "picked" for r in latest)
    return [r for r in latest if r.get("status") == "new"], max(0, per_day - used)


def best_first(rows: list[dict]) -> list[dict]:
    def score(row):
        try:
            return float(row.get("prescore") or 0)
        except ValueError:
            return 0.0
    return sorted(rows, key=score, reverse=True)


def pages(rows: list[dict], descriptions: dict[str, str]) -> list[str]:
    """One line per job, split into pieces that fit in one command's output."""
    out = [""]
    for row in best_first(rows)[:MAX_JOBS]:
        line = _line(row, descriptions.get(row["job_id"], "")) + "\n"
        if out[-1] and len(out[-1]) + len(line) > PAGE_CHARS:
            out.append("")
        out[-1] += line
    return out


def _line(row: dict, description: str) -> str:
    job = Job(source="", title=row.get("title", ""), company=row.get("company", ""),
              experience_required=row.get("experience_required", ""), description=description)
    cells = [row["job_id"], job.title[:70], job.company[:24], row.get("location", "")[:24],
             years_asked(job) or "years not given", _requirements(description) or "no description"]
    return " | ".join(" ".join(c.split()) for c in cells)


def _requirements(description: str) -> str:
    text = " ".join(_MARKUP.sub(" ", description).split())
    start = _REQUIREMENTS.search(text)
    return text[start.start() if start else 0:][:_SNIPPET]
