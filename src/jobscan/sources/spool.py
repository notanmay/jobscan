"""ATS-direct search via Apify actor spool/job-search.

Searches across spool's pool of verified employers' own career pages (Greenhouse,
Lever, Ashby, Workday, ...). Most ghost-job-resistant source, so dedupe trusts it
above the board scrapers.
"""

from __future__ import annotations

from .. import apify
from ..config import Config
from ..models import Job
from .base import first, years_experience

NEEDS_TOKEN = True
ACTOR = "spool/job-search"


def search(config: Config, token: str) -> list[Job]:
    run_input = {
        "jobTitles": list(config.roles),
        "countries": [config.country],
        "minYearsExperience": config.exp_min,
        "maxYearsExperience": min(config.exp_max, 30),  # the actor's ceiling
        "postedWithinDays": config.freshness_days,
        "maxResults": config.results_wanted,
        "location": config.search_location,
    }
    items = apify.run_actor(ACTOR, run_input, token)
    return [_to_job(it) for it in items]


def _to_job(it: dict) -> Job:
    return Job(
        source="spool",
        title=first(it, "jobTitle", "title", "role"),
        company=first(it, "company", "companyName", "employer"),
        location=first(it, "location", "city"),
        remote=first(it, "isRemote", "remote"),
        url=first(it, "applicationLink", "boardUrl", "url", "jobUrl"),
        posted_at=first(it, "datePosted", "postedAt", "postedDate", "publishedAt"),
        experience_required=years_experience(it),
        description=first(it, "descriptionText", "description", "jobDescription"),
    )
