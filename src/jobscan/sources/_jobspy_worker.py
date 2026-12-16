"""Run a JobSpy scrape and emit rows as JSON. Runs inside the JobSpy venv.

Executed by the venv's Python as a standalone script, NOT imported into the jobscan
process, so it must not import anything from the `jobscan` package. Reads one JSON
object of scrape parameters from stdin, writes a JSON list of records to stdout.
"""

import json
import sys


def main() -> int:
    params = json.load(sys.stdin)
    from jobspy import scrape_jobs

    rows, failures = [], []
    for search_term in params["search_terms"]:
        try:
            df = scrape_jobs(
                site_name=["indeed"],
                search_term=search_term,
                location=params["location"],
                country_indeed=params["country_indeed"],
                results_wanted=params["results_wanted"],
                hours_old=params["hours_old"],
            )
        except Exception as e:  # keep the other terms' results
            failures.append(f"{search_term!r}: {e}")
            continue
        if df is None or df.empty:
            continue
        rows.extend(df.astype(object).where(df.notna(), None).to_dict(orient="records"))

    for failure in failures:
        print(f"  ! search skipped, {failure}", file=sys.stderr)
    if failures and not rows:
        return 1
    json.dump(rows, sys.stdout, default=str)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
