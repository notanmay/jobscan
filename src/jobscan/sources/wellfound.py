"""Wellfound (AngelList Talent) via Apify actor memo23/wellfound-jobs-scraper.

Unlike LinkedIn/Naukri, this actor maps its keyword onto Wellfound's own role pages
(/role/l/backend-engineer/india), so it needs plain role names, not stack phrases.
Several roles go in one comma-separated run. Without a location it searches the
whole world.
"""

from __future__ import annotations

import re

from .. import apify
from ..config import Config
from ..models import Job
from .base import first, locations_str, years_experience

NEEDS_TOKEN = True
ACTOR = "memo23/wellfound-jobs-scraper"


def search(config: Config, token: str) -> list[Job]:
    run_input = {
        "keyword": ", ".join(config.roles),
        "location": re.sub(r"[^a-z0-9]+", "-", config.search_location.lower()).strip("-"),
        "maxAgeMinutes": config.freshness_days * 24 * 60,
        "maxItems": config.results_wanted,
        "descriptionFormat": "text",
        # Listings come without descriptions. This fetches each job page; most are
        # blocked, but only successes are charged.
        "enrichJobDetail": True,
    }
    return [_to_job(it) for it in apify.run_actor(ACTOR, run_input, token)]


def _to_job(it: dict) -> Job:
    return Job(
        source="wellfound",
        title=first(it, "jobTitle", "title", "role"),
        company=first(it, "companyName", "company", "startupName"),
        location=locations_str(it.get("locations"))
        or first(it, "jobLocationType", "remoteKind"),
        remote=first(it, "remote", "isRemote", "remoteKind"),
        url=first(it, "jobUrl", "applyUrl", "url", "link"),
        posted_at=first(it, "postedAt", "publishedAt", "postedDate", "createdAt"),
        salary=first(it, "compensation", "salary"),
        experience_required=years_experience(it),
        description=first(it, "jobDescription", "jobDescriptionSnippet", "description"),
    )
