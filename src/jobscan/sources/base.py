"""Shared helpers for source adapters (defensive field extraction)."""

from __future__ import annotations

import math
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any, Callable

from ..models import Job

MAX_PARALLEL = 4  # Apify plans cap concurrent runs, and four is safely under the limit we hit

_RELATIVE = re.compile(r"(\d+)\+?\s*(minute|hour|day|week|month)s?\s+ago", re.IGNORECASE)
_UNIT = {
    "minute": timedelta(minutes=1),
    "hour": timedelta(hours=1),
    "day": timedelta(days=1),
    "week": timedelta(weeks=1),
    "month": timedelta(days=30),
}


def per_keyword(keywords: list[str], run: Callable[[str], list[Job]]) -> list[Job]:
    """Run one search per phrase, in parallel, keeping the rest if one fails.

    Each run is paid for, so a failure is only raised when nothing came back. Runs
    spend minutes waiting on Apify, so doing them one by one multiplies the wait.
    """
    def attempt(keyword: str) -> tuple[list[Job], str]:
        try:
            return run(keyword), ""
        except Exception as e:  # noqa: BLE001 - isolate per-phrase failures
            return [], f"{keyword!r}: {e}"

    jobs: list[Job] = []
    failures: list[str] = []
    with ThreadPoolExecutor(max_workers=MAX_PARALLEL) as pool:
        for found, failure in pool.map(attempt, keywords):  # keeps keyword order
            jobs.extend(found)
            if failure:
                failures.append(failure)
    if failures and not jobs:
        raise RuntimeError("; ".join(failures))
    for failure in failures:
        print(f"  ! search skipped, {failure}", file=sys.stderr)
    return jobs


def absolute_date(text: str, now: datetime | None = None) -> str:
    """Turn "3 hours ago" or a Unix timestamp into a date; leave other formats alone.

    The tracker outlives the scan, so a relative age is wrong by the next day and
    can't be sorted against the ISO dates other boards return.
    """
    if re.fullmatch(r"\d{10}|\d{13}", text):  # seconds or milliseconds
        return datetime.fromtimestamp(int(text[:10])).strftime("%Y-%m-%d %H:%M")
    now = now or datetime.now()
    if text.lower() == "just now":
        return now.strftime("%Y-%m-%d %H:%M")
    m = _RELATIVE.search(text)
    if not m:
        return text
    posted = now - int(m.group(1)) * _UNIT[m.group(2).lower()]
    return posted.strftime("%Y-%m-%d %H:%M")


def s(v: Any) -> str:
    """Coerce a scraped value to a clean string; NaN/None -> ''."""
    if v is None:
        return ""
    if isinstance(v, float):
        try:
            if math.isnan(v):
                return ""
        except (TypeError, ValueError):
            pass
    return str(v).strip()


def first(d: dict, *keys: str, default: str = "") -> str:
    """Return the first present, non-empty value among `keys`, as a string.

    Source output schemas drift between actor versions, so adapters try several
    plausible key names rather than hard-coding one.
    """
    for k in keys:
        if k in d:
            val = s(d.get(k))
            if val:
                return val
    return default


def dig(d: dict, *paths: str, default: str = "") -> str:
    """Dotted-path lookup across candidate paths; first non-empty value wins.

    e.g. dig(item, "basicInfo.companyName", "companyDetail.name").
    """
    for path in paths:
        cur = d
        ok = True
        for part in path.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                ok = False
                break
        if ok:
            val = s(cur)
            if val:
                return val
    return default


def locations_str(v, limit: int = 3) -> str:
    """Normalize a location field that may be a str, list[str], or list[dict].

    Naukri returns [{'label': 'Bengaluru', ...}]; Wellfound returns ['Bengaluru'].
    """
    if v is None:
        return ""
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, (list, tuple)):
        labels = []
        for item in v:
            if isinstance(item, str):
                label = item.strip()
            elif isinstance(item, dict):
                label = s(item.get("label") or item.get("name")
                         or item.get("city") or item.get("location"))
            else:
                label = ""
            if label:
                labels.append(label)
        seen, out = set(), []
        for label in labels:
            if label.lower() not in seen:
                seen.add(label.lower())
                out.append(label)
        return ", ".join(out[:limit])
    return s(v)


def years_experience(it: dict) -> str:
    """Build an experience string from yearsExperienceMin/Max (spool, wellfound)."""
    lo = first(it, "yearsExperienceMin")
    hi = first(it, "yearsExperienceMax")
    if lo and hi:
        return f"{lo}-{hi} years"
    if lo:
        return f"{lo}+ years"
    if hi:
        return f"up to {hi} years"
    return first(it, "experienceLevel", "experience")
