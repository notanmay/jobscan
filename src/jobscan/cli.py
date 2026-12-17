"""jobscan command-line entrypoint.

Subcommands:
  init          scaffold a config.yaml
  scan          scan all enabled boards -> merge into the tracker CSV
  shortlist     list the day's new jobs, one line each (for Claude to pick from)
  pick          choose which of them to rate
  pending       print resume + the jobs to rate as JSON (for Claude to score)
  apply-scores  write Claude's scores back into the tracker
  show          print a digest of tracked jobs

Scoring itself is NOT done here; Claude Code does it via the bundled plugin,
calling `shortlist`, `pick`, `pending` then `apply-scores`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import config as cfgmod
from . import dedupe as dedupemod
from . import profile as profilemod
from . import shortlist
from . import tracker as trackermod
from .prescore import prescore
from .sources import REGISTRY, run_sources

# Kept identical to config.example.yaml (enforced by a test); embedded so `init`
# works from an installed wheel too.
EXAMPLE_CONFIG = """\
# jobscan config: one scan across all boards. Requires APIFY_TOKEN in the env.
resume: ./resume.md            # path to your resume markdown

# Stack-specific search phrases, one search per phrase on LinkedIn, Naukri and Indeed.
# Narrow, overlapping phrases beat a single broad title. Falls back to `roles`.
keywords:
  - backend engineer nodejs typescript
  - software engineer backend aws serverless
  - SDE backend node.js express
  - backend developer typescript postgresql
roles:                         # plain job titles, used by Wellfound and spool
  - backend engineer
  - software engineer
  - SDE
search_location: India         # region every board searches
locations:                     # preferred cities: these rank higher in the pre-score
  - Bengaluru
  - remote India
experience:
  min: 3
  max: 6
freshness_days: 1              # only jobs posted within this many days
results_wanted: 100            # max results per search; you pay per result
country: IN                    # ISO code (spool)
country_indeed: India          # which Indeed site to use
sources:                       # all on by default; set false to skip a board
  indeed: true
  linkedin: true
  naukri: true
  spool: true
  wellfound: true
rate_per_day: 50               # Claude picks and rates the best N new jobs a day (0 = all)
min_stars: 3                   # only show jobs Claude rated this high or better (1-5)
output: tracking/tracker.csv  # all of jobscan's files go in this folder
prescore:
  min_keep: 0.2                # 0 to 1, not stars: rough cut before rating, 0.2 is fine
"""


def _err(msg: str) -> int:
    print(f"jobscan: {msg}", file=sys.stderr)
    return 1


def cmd_init(args) -> int:
    dest = Path(args.config)
    if dest.exists() and not args.force:
        return _err(f"{dest} already exists (use --force to overwrite)")
    dest.write_text(EXAMPLE_CONFIG, encoding="utf-8")
    print(f"Wrote {dest}. Edit it, set your resume path, then:\n"
          f"  export APIFY_TOKEN=apify_api_xxx\n"
          f"  jobscan scan")
    return 0


def _resume_problem(path: Path) -> str:
    if not path.is_file():
        return f"resume not found at {path}"
    # Binary formats would be read as garbage and silently wreck the scoring.
    if path.suffix.lower() not in {".md", ".markdown", ".txt"}:
        return f"resume must be a markdown or text file, not {path.name}. Convert it first."
    return ""


def cmd_scan(args) -> int:
    try:
        cfg = cfgmod.load(args.config)
        if args.source:
            cfg.sources = {name: True for name in args.source}
        if args.days:
            cfg.freshness_days = args.days
        needs_token = any(
            REGISTRY[name].NEEDS_TOKEN for name in cfg.enabled_sources() if name in REGISTRY
        )
        token = cfgmod.apify_token() if needs_token else ""
    except cfgmod.ConfigError as e:
        return _err(str(e))

    problem = _resume_problem(cfg.resume_path)
    if problem:
        return _err(problem)
    prof = profilemod.load(cfg.resume_path)
    trackermod.read_rows(cfg.output_path)  # an unusable tracker must stop us before we pay

    print(f"Scanning {', '.join(cfg.enabled_sources())} ...", file=sys.stderr)
    jobs, errors = run_sources(cfg, token)
    for name, msg in errors.items():
        print(f"  ! {name}: {msg}", file=sys.stderr)
    if errors and not jobs:
        return _err("no board returned any jobs and some failed; tracker left unchanged")

    for job in jobs:
        job.job_id = dedupemod.job_id(job.company, job.title, job.location)
    jobs = dedupemod.dedupe(jobs)
    for job in jobs:
        job.prescore = prescore(job, prof, cfg)

    summary = trackermod.merge(cfg.output_path, jobs, cfg.prescore_min_keep)
    print(
        f"Scanned {len(jobs)} unique jobs -> {cfg.output_path}\n"
        f"  new: {summary['added']}  updated: {summary['updated']}  "
        f"filtered: {summary['filtered']}  total tracked: {summary['total']}"
    )
    if summary["added"]:
        print("Next: score the new jobs (run /jobscan:jobscan in Claude Code, or "
              "`jobscan pending`).")
    return 0


def cmd_pending(args) -> int:
    try:
        cfg = cfgmod.load(args.config)
    except cfgmod.ConfigError as e:
        return _err(str(e))

    problem = _resume_problem(cfg.resume_path)
    if problem:
        return _err(problem)
    rows = trackermod.read_rows(cfg.output_path)
    descriptions = trackermod.read_descriptions(cfg.output_path)
    resume_text = cfg.resume_path.read_text(encoding="utf-8", errors="replace")

    unrated = [row for row in rows.values() if row.get("status") == "new"]
    selected = [row for row in rows.values() if row.get("status") == "picked"]
    jobs, allowed = shortlist.choices(rows, cfg.rate_per_day)
    if len(jobs) <= allowed:  # few enough to rate them all, so there was nothing to pick
        selected += jobs
    # Best pre-score first, so a batch (--limit) starts with the likeliest matches.
    selected = shortlist.best_first(selected)

    pending = []
    for row in selected[:args.limit]:
        jid = row["job_id"]
        pending.append({
            "job_id": jid,
            "title": row.get("title", ""),
            "company": row.get("company", ""),
            "location": row.get("location", ""),
            "experience_required": row.get("experience_required", ""),
            "url": row.get("url", ""),
            "description": descriptions.get(jid) or row.get("description_excerpt", ""),
        })
    payload = {
        "resume": resume_text,
        "roles": cfg.roles,
        "experience": {"min": cfg.exp_min, "max": cfg.exp_max},
        "pending_count": len(selected),
        "not_selected": sum(row not in selected for row in unrated),
        "jobs": pending,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2 if args.pretty else None))
    return 0


def cmd_shortlist(args) -> int:
    try:
        cfg = cfgmod.load(args.config)
    except cfgmod.ConfigError as e:
        return _err(str(e))

    rows = trackermod.read_rows(cfg.output_path)
    jobs, allowed = shortlist.choices(rows, cfg.rate_per_day)
    if args.more:
        jobs, allowed = [r for r in rows.values() if r.get("status") == "new"], args.more
    if not jobs or not allowed or len(jobs) <= allowed:
        print("Nothing to choose. Go on with `jobscan pending`.")
        return 0

    pages = shortlist.pages(jobs, trackermod.read_descriptions(cfg.output_path))
    if args.page > len(pages):
        return _err(f"there are only {len(pages)} pages")
    print(f"{len(jobs)} unrated jobs. Pick the best {allowed} with `jobscan pick <job_id> ...`.")
    if len(jobs) > shortlist.MAX_JOBS:
        print(f"Only the {shortlist.MAX_JOBS} likeliest are listed.")
    print(f"Page {args.page} of {len(pages)}. Read every page before picking.\n"
          "job_id | title | company | location | years asked | start of the requirements")
    print(pages[args.page - 1], end="")
    return 0


def cmd_pick(args) -> int:
    try:
        cfg = cfgmod.load(args.config)
    except cfgmod.ConfigError as e:
        return _err(str(e))

    ids = list(dict.fromkeys(i for arg in args.job_ids for i in arg.replace(",", " ").split()))
    _, allowed = shortlist.choices(trackermod.read_rows(cfg.output_path), cfg.rate_per_day)
    allowed = args.more or allowed
    if len(ids) > allowed:
        return _err(f"{len(ids)} jobs given but only {allowed} may be picked; nothing was saved")
    picked = trackermod.pick(cfg.output_path, ids)
    print(f"Picked {picked} jobs to rate ({len(ids) - picked} skipped: unknown or already rated).")
    return 0


def cmd_apply_scores(args) -> int:
    try:
        cfg = cfgmod.load(args.config)
    except cfgmod.ConfigError as e:
        return _err(str(e))

    raw = sys.stdin.read() if args.file == "-" else Path(args.file).read_text("utf-8")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        return _err(f"could not parse scores JSON: {e}")
    scores = data.get("scores", data) if isinstance(data, dict) else data
    if not isinstance(scores, list):
        return _err("scores JSON must be a list, or an object with a 'scores' list")

    summary = trackermod.apply_scores(cfg.output_path, scores)
    print(f"Applied {summary['applied']} scores "
          f"({summary['skipped']} skipped: unknown job_id).")
    return 0


def cmd_show(args) -> int:
    try:
        cfg = cfgmod.load(args.config)
    except cfgmod.ConfigError as e:
        return _err(str(e))

    rows = list(trackermod.read_rows(cfg.output_path).values())
    if not rows:
        print("No jobs tracked yet. Run `jobscan scan` first.")
        return 0

    visible = [r for r in rows if r.get("status") not in {"filtered", "rejected", "ignored"}]
    min_stars = cfg.min_stars if args.min_stars is None else args.min_stars
    shown = [r for r in visible if _int(r.get("score")) >= min_stars]
    shown.sort(key=_sort_key, reverse=True)

    _print_table(shown)
    if len(shown) < len(visible):
        unrated = sum(not _int(r.get("score")) for r in visible)
        print(f"Not shown: {len(visible) - len(shown) - unrated} rated below {min_stars} stars, "
              f"{unrated} not rated yet.")
    return 0


def _float(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _int(v) -> int:
    return int(_float(v))


def _positive_int(v: str) -> int:
    n = int(v)
    if n < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return n


def _sort_key(row: dict):
    return (
        _int(row.get("score")),
        dedupemod.source_trust(row.get("source", "")),
        row.get("posted_at", ""),
    )


def _print_table(rows: list[dict]) -> None:
    cols = [
        ("score", 5), ("status", 9), ("company", 22),
        ("title", 38), ("location", 18), ("source", 9),
    ]
    header = "  ".join(name.upper().ljust(w) for name, w in cols)
    print(header)
    print("-" * len(header))
    for r in rows:
        stars = ("★" * _int(r.get("score"))) if _int(r.get("score")) else "-"
        cells = {**r, "score": stars}
        line = "  ".join(str(cells.get(name, ""))[:w].ljust(w) for name, w in cols)
        print(line)
    print(f"\n{len(rows)} jobs. Full details in the CSV.")


def build_parser() -> argparse.ArgumentParser:
    # Accept --config after the subcommand too. SUPPRESS stops the subparser's default
    # from overwriting a value given before it.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-c", "--config", default=argparse.SUPPRESS, help="path to config.yaml")

    p = argparse.ArgumentParser(prog="jobscan", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-c", "--config", default="config.yaml", help="path to config.yaml")
    sub = p.add_subparsers(dest="command", required=True)

    pi = sub.add_parser("init", parents=[common], help="scaffold a config.yaml")
    pi.add_argument("--force", action="store_true", help="overwrite existing config")
    pi.set_defaults(func=cmd_init)

    ps = sub.add_parser("scan", parents=[common],
                        help="scan all boards and merge into the tracker")
    ps.add_argument("--source", action="append", choices=sorted(REGISTRY),
                    help="scan only this board (repeatable)")
    ps.add_argument("--days", type=_positive_int,
                    help="override freshness_days for this scan")
    ps.set_defaults(func=cmd_scan)

    pl = sub.add_parser("shortlist", parents=[common],
                        help="list the day's new jobs, one line each, to pick from")
    pl.add_argument("--page", type=_positive_int, default=1, help="which page to print")
    pl.add_argument("--more", type=_positive_int, metavar="N",
                    help="choose N more from every unrated job, beyond rate_per_day")
    pl.set_defaults(func=cmd_shortlist)

    pk = sub.add_parser("pick", parents=[common], help="choose which jobs to rate")
    pk.add_argument("job_ids", nargs="+", metavar="job_id")
    pk.add_argument("--more", type=_positive_int, metavar="N",
                    help="allow N picks, beyond rate_per_day")
    pk.set_defaults(func=cmd_pick)

    pp = sub.add_parser("pending", parents=[common],
                        help="emit resume + the jobs to score as JSON")
    pp.add_argument("--limit", type=_positive_int,
                    help="emit at most N jobs, best pre-score first")
    pp.add_argument("--pretty", action="store_true", help="indent the JSON")
    pp.set_defaults(func=cmd_pending)

    pa = sub.add_parser("apply-scores", parents=[common], help="write Claude's scores back")
    pa.add_argument("file", help="JSON file of scores, or - for stdin")
    pa.set_defaults(func=cmd_apply_scores)

    pw = sub.add_parser("show", parents=[common], help="print a digest of tracked jobs")
    pw.add_argument("--min-stars", type=int,
                    help="only jobs with >= N stars (default: min_stars in the config; 0 = all)")
    pw.set_defaults(func=cmd_show)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except trackermod.TrackerError as e:
        return _err(str(e))


if __name__ == "__main__":
    raise SystemExit(main())
