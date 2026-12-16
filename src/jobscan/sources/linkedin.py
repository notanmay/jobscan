"""LinkedIn via Apify actor curious_coder/linkedin-jobs-scraper.

Runs one search per keyword phrase (e.g. "backend engineer nodejs typescript"),
region-wide (config.search_location, default "India"), and keeps the full
`descriptionText` — the rich descriptions are what make downstream scoring work.
"""

from __future__ import annotations

from .. import apify
from ..config import Config
from ..models import Job
from .base import absolute_date, first, per_keyword

NEEDS_TOKEN = True
ACTOR = "curious_coder/linkedin-jobs-scraper"

# Runs can take minutes each; give them generous headroom.
RUN_TIMEOUT = 900


def _date_posted(days: int) -> str:
    """Map freshness_days to the actor's datePosted enum."""
    if days <= 1:
        return "past24Hours"
    if days <= 7:
        return "pastWeek"
    return "pastMonth"


def search(config: Config, token: str) -> list[Job]:
    date_posted = _date_posted(config.freshness_days)

    def run(keyword: str) -> list[Job]:
        run_input = {
            "keywords": keyword,
            "location": config.search_location,
            "datePosted": date_posted,
            "scrapeCompany": False,  # on by default; slow, and we use none of its fields
            "limitPerSource": config.results_wanted,
        }
        items = apify.run_actor(ACTOR, run_input, token, timeout=RUN_TIMEOUT)
        return [_to_job(it) for it in items]

    return per_keyword(config.search_keywords(), run)


def _to_job(it: dict) -> Job:
    return Job(
        source="linkedin",
        title=first(it, "title", "jobTitle"),
        company=first(it, "companyName", "company"),
        location=first(it, "location", "place"),
        url=first(it, "link", "jobUrl", "applyUrl", "url"),
        posted_at=absolute_date(first(it, "postedAtRelative", "postedAt", "publishedAt")),
        salary=first(it, "salary"),
        experience_required=first(it, "seniorityLevel", "experienceLevel"),
        description=first(it, "descriptionText", "description"),
    )
