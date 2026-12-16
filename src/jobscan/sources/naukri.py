"""Naukri via Apify actor valig/naukri-jobs-scraper.

One run per keyword phrase, region-wide (config.search_location). This actor
returns a richer record than the older naukri scrapers: nested company.name,
experience.{text,minimum,maximum}, salary.label, description.full, and a
locations list.
"""

from __future__ import annotations

from .. import apify
from ..config import Config
from ..models import Job
from .base import absolute_date, dig, first, locations_str, per_keyword

NEEDS_TOKEN = True
ACTOR = "valig/naukri-jobs-scraper"
JOB_AGES = (1, 3, 7, 15, 30)


def _job_age(days: int) -> str:
    """Round up to the nearest window the actor accepts; it rejects other values."""
    return str(next((d for d in JOB_AGES if days <= d), JOB_AGES[-1]))


def search(config: Config, token: str) -> list[Job]:
    job_age = _job_age(config.freshness_days)

    def run(keyword: str) -> list[Job]:
        run_input = {
            "keywords": keyword,
            "location": config.search_location,
            "jobAge": job_age,
            "limit": config.results_wanted,
        }
        if config.exp_min:
            run_input["experience"] = config.exp_min  # years floor
        return [_to_job(it) for it in apify.run_actor(ACTOR, run_input, token)]

    return per_keyword(config.search_keywords(), run)


def _to_job(it: dict) -> Job:
    exp = it.get("experience") if isinstance(it.get("experience"), dict) else {}
    return Job(
        source="naukri",
        title=first(it, "title"),
        company=dig(it, "company.name", "companyDetail.name", "basicInfo.companyName"),
        location=locations_str(it.get("locations")) or first(it, "location"),
        url=first(it, "url"),
        posted_at=absolute_date(first(it, "createdDateText", "createdDate")),
        salary=dig(it, "salary.label", "salaryDetail.label"),
        experience_required=first(exp, "text") or _exp_range(exp),
        description=dig(it, "description.full", "description.short")
        or first(it, "description"),
    )


def _exp_range(exp: dict) -> str:
    lo, hi = exp.get("minimum"), exp.get("maximum")
    if lo is not None and hi is not None:
        return f"{lo}-{hi} Yrs"
    if lo is not None:
        return f"{lo}+ Yrs"
    return ""
