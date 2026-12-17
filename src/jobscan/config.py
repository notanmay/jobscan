"""Load and validate config.yaml. The Apify token comes from the env, never here."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from . import _yamllite

APIFY_TOKEN_ENV = "APIFY_TOKEN"

DEFAULT_SOURCES = {
    "indeed": True,
    "linkedin": True,
    "naukri": True,
    "spool": True,
    "wellfound": True,
}


class ConfigError(Exception):
    pass


@dataclass
class Config:
    resume: str
    roles: list[str]
    locations: list[str]
    keywords: list[str] = field(default_factory=list)  # stack-specific search phrases
    search_location: str = "India"   # region every board searches
    exp_min: int = 0
    exp_max: int = 99
    freshness_days: int = 7
    results_wanted: int = 40
    country: str = "IN"          # ISO code, for spool `countries`
    country_indeed: str = "India"  # jobspy `country_indeed`
    sources: dict[str, bool] = field(default_factory=lambda: dict(DEFAULT_SOURCES))
    output: str = "tracking/tracker.csv"
    prescore_min_keep: float = 0.2
    rate_per_day: int = 50       # how many of a day's new jobs Claude rates
    min_stars: int = 0           # `show` hides jobs rated below this

    # resolved paths (filled by load)
    base_dir: Path = field(default_factory=Path.cwd)

    def search_keywords(self) -> list[str]:
        """Phrases for the keyword-based actors.

        Prefer the explicit, stack-specific `keywords` list (one actor run per
        phrase) and fall back to `roles` when it is not set. Running several
        narrow phrases ("backend engineer nodejs typescript", "software engineer
        backend aws serverless", ...) returns far more on-target, description-rich
        results than a single broad title query.
        """
        return self.keywords or self.roles

    @property
    def resume_path(self) -> Path:
        return (self.base_dir / Path(self.resume).expanduser()).resolve()

    @property
    def output_path(self) -> Path:
        return (self.base_dir / Path(self.output).expanduser()).resolve()

    def enabled_sources(self) -> list[str]:
        return [name for name, on in self.sources.items() if on]

    def cities(self) -> list[str]:
        """Preferred cities (config locations minus 'remote'/country), for the prescore."""
        out = []
        for loc in self.locations:
            city = loc.split(",")[0].strip()
            low = city.lower()
            if low in {"remote", "anywhere", "india", ""}:
                continue
            out.append(city)
        if out:
            return out
        return [self.locations[0]] if self.locations else []


def load(path: str | os.PathLike) -> Config:
    p = Path(path).resolve()
    if not p.exists():
        raise ConfigError(
            f"Config not found at {p}. Run `jobscan init` to create one."
        )
    try:
        raw = _yamllite.load(p.read_text(encoding="utf-8"))
        return _build(raw, p)
    except (ValueError, TypeError, AttributeError) as e:
        raise ConfigError(f"Invalid config {p}: {e}") from e


def _str_list(raw: dict, key: str) -> list[str]:
    value = raw.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"`{key}` must be a list")
    return [str(v) for v in value]


def _build(raw: dict, p: Path) -> Config:
    missing = [k for k in ("resume", "roles", "locations") if not raw.get(k)]
    if missing:
        raise ConfigError(f"Config {p} is missing required key(s): {', '.join(missing)}")

    exp = raw.get("experience") or {}
    sources = dict(DEFAULT_SOURCES)
    sources.update(raw.get("sources") or {})
    prescore = raw.get("prescore") or {}
    min_keep = float(prescore.get("min_keep", 0.2))
    if not 0 <= min_keep <= 1:  # above 1, every job would be silently filtered out
        raise ValueError(f"`prescore.min_keep` must be between 0 and 1, not {min_keep:g}. "
                         "For a star rating, set `min_stars` instead and leave this at 0.2")
    rate_per_day = int(raw.get("rate_per_day", 50))
    if rate_per_day < 0:
        raise ValueError(f"`rate_per_day` must be 0 (no limit) or more, not {rate_per_day}")
    min_stars = int(raw.get("min_stars", 0))
    if not 0 <= min_stars <= 5:
        raise ValueError(f"`min_stars` must be between 0 and 5, not {min_stars}")

    return Config(
        resume=str(raw["resume"]),
        roles=_str_list(raw, "roles"),
        locations=_str_list(raw, "locations"),
        keywords=_str_list(raw, "keywords"),
        search_location=str(raw.get("search_location", "India")),
        exp_min=int(exp.get("min", 0)),
        exp_max=int(exp.get("max", 99)),
        freshness_days=int(raw.get("freshness_days", 7)),
        results_wanted=int(raw.get("results_wanted", 40)),
        country=str(raw.get("country", "IN")),
        country_indeed=str(raw.get("country_indeed", "India")),
        sources=sources,
        output=str(raw.get("output", "tracking/tracker.csv")),
        prescore_min_keep=min_keep,
        rate_per_day=rate_per_day,
        min_stars=min_stars,
        base_dir=p.parent,
    )


def apify_token() -> str:
    token = os.environ.get(APIFY_TOKEN_ENV, "").strip()
    if not token:
        raise ConfigError(
            f"{APIFY_TOKEN_ENV} is not set. jobscan needs an Apify API token to scan.\n"
            "Get one at https://console.apify.com/account/integrations and run:\n"
            f"  export {APIFY_TOKEN_ENV}=apify_api_xxx"
        )
    return token
