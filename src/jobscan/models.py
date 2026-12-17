"""Canonical job record + the CSV schema shared across the pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field

# Canonical column order for tracker.csv. Everything that reads or writes the
# tracker goes through this list so the file stays stable across versions.
CSV_COLUMNS = [
    "job_id",
    "source",
    "title",
    "company",
    "location",
    "remote",
    "url",
    "posted_at",
    "salary",
    "experience_required",
    "score",             # 1-5 stars, written by Claude via apply-scores
    "verdict",           # strong / good / stretch / weak
    "matched_skills",    # "; "-joined
    "missing_skills",    # "; "-joined
    "score_reason",      # one line
    "prescore",          # 0..1 deterministic stage-1 signal
    "status",            # new | picked | scored | filtered | applied | rejected | interested
    "notes",             # user-owned, free text
    "first_seen",        # YYYY-MM-DD
    "last_seen",         # YYYY-MM-DD
    "description_excerpt",
]

# Fields refreshed from the latest scan when a job is seen again.
VOLATILE_FIELDS = {
    "source",
    "title",
    "company",
    "location",
    "remote",
    "url",
    "posted_at",
    "salary",
    "experience_required",
    "prescore",
    "description_excerpt",
}

# Fields that belong to the user or to Claude's scoring and must never be
# overwritten by a re-scan once they hold a value.
PRESERVED_FIELDS = {
    "score",
    "verdict",
    "matched_skills",
    "missing_skills",
    "score_reason",
    "status",
    "notes",
    "first_seen",
}

# Statuses a user may set by hand that a re-scan or apply-scores must not clobber.
USER_STATUSES = {"applied", "rejected", "interested", "ignored"}


@dataclass
class Job:
    """A freshly scraped job, before it is merged into the tracker."""

    source: str
    title: str
    company: str
    location: str = ""
    remote: str = ""
    url: str = ""
    posted_at: str = ""
    salary: str = ""
    experience_required: str = ""
    description: str = ""

    # computed downstream
    job_id: str = ""
    prescore: float = 0.0

    def excerpt(self, limit: int = 500) -> str:
        text = " ".join((self.description or "").split())
        return text[:limit]
