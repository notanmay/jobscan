"""Source registry + a runner that scans every enabled board.

Each adapter module exposes:
  NEEDS_TOKEN: bool
  search(config, token) -> list[Job]
The runner stamps `source` onto every returned job from the registry key, so
dedupe/trust naming stays consistent regardless of what an adapter sets.
"""

from __future__ import annotations

import sys
import time

from ..config import Config
from ..models import Job
from . import jobspy_source, linkedin, naukri, spool, wellfound

REGISTRY = {
    "indeed": jobspy_source,
    "linkedin": linkedin,
    "naukri": naukri,
    "spool": spool,
    "wellfound": wellfound,
}


def run_sources(config: Config, token: str) -> tuple[list[Job], dict[str, str]]:
    """Scan all enabled sources. Returns (jobs, errors_by_source).

    One source failing (an actor erroring, a transient HTTP issue) must not sink
    the whole scan, so failures are collected per-source instead of raised.
    """
    jobs: list[Job] = []
    errors: dict[str, str] = {}
    for name in config.enabled_sources():
        module = REGISTRY.get(name)
        if module is None:
            errors[name] = "unknown source (not in registry)"
            continue
        started = time.monotonic()
        try:
            found = module.search(config, token)
        except Exception as e:  # noqa: BLE001 - isolate per-source failures
            errors[name] = f"{type(e).__name__}: {e}"
            continue
        minutes = (time.monotonic() - started) / 60
        print(f"  {name}: {len(found)} results in {minutes:.1f} min", file=sys.stderr, flush=True)
        for job in found:
            job.source = name
            jobs.append(job)
    return jobs, errors
