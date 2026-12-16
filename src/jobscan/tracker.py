"""Stateful CSV tracker: merge fresh scan results without losing user state.

The CSV is the product. It is read, merged, and rewritten each scan. Rules:
  - a job already present keeps its status/notes/score* and first_seen; only
    volatile fields and last_seen refresh.
  - a new job is appended as status=new (or filtered if it failed the pre-score).
Full job descriptions live in a sidecar JSON (<output>.descriptions.json) so the
CSV stays small and spreadsheet-friendly while Claude still gets the whole JD.
"""

from __future__ import annotations

import csv
import json
import os
from datetime import date
from pathlib import Path

from .models import CSV_COLUMNS, USER_STATUSES, VOLATILE_FIELDS, Job


def _sidecar_path(output: Path) -> Path:
    return output.with_suffix(output.suffix + ".descriptions.json")


def read_rows(output: Path) -> dict[str, dict]:
    if not output.exists():
        return {}
    with output.open(newline="", encoding="utf-8") as f:
        return {row["job_id"]: row for row in csv.DictReader(f) if row.get("job_id")}


def read_descriptions(output: Path) -> dict[str, str]:
    p = _sidecar_path(output)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _blank_row(job_id: str) -> dict:
    return {col: "" for col in CSV_COLUMNS} | {"job_id": job_id}


def merge(output: Path, jobs: list[Job], min_keep: float) -> dict:
    """Merge scanned jobs into the tracker CSV. Returns a summary dict."""
    today = date.today().isoformat()
    rows = read_rows(output)
    descriptions = read_descriptions(output)

    added = updated = filtered = 0
    for job in jobs:
        jid = job.job_id
        descriptions[jid] = job.description or descriptions.get(jid, "")
        existing = rows.get(jid)
        if existing is None:
            row = _blank_row(jid)
            _apply_volatile(row, job)
            row["first_seen"] = today
            row["last_seen"] = today
            if job.prescore < min_keep:
                row["status"] = "filtered"
                filtered += 1
            else:
                row["status"] = "new"
                added += 1
            rows[jid] = row
        else:
            _apply_volatile(existing, job)
            existing["last_seen"] = today
            updated += 1

    # prune sidecar to ids still in the tracker
    descriptions = {jid: descriptions.get(jid, "") for jid in rows}

    _write(output, rows, descriptions)
    return {
        "added": added,
        "updated": updated,
        "filtered": filtered,
        "total": len(rows),
    }


def _apply_volatile(row: dict, job: Job) -> None:
    for fieldname in VOLATILE_FIELDS:
        value = getattr(job, fieldname, None)
        if fieldname == "description_excerpt":
            value = job.excerpt()
        if fieldname == "prescore":
            value = job.prescore
        if value not in (None, ""):
            row[fieldname] = value
    # PRESERVED_FIELDS (status/notes/score*/first_seen) are intentionally untouched.


def _write(output: Path, rows: dict[str, dict], descriptions: dict[str, str]) -> None:
    """Write both files via a temp file + rename: the CSV holds the user's own notes
    and statuses, so an interrupted write must never leave it truncated."""
    if not output.parent.exists():
        output.parent.mkdir(parents=True)
        # A folder we made holds only our files, so keep it out of the user's git
        # history. Never done for a folder that already existed: it could be theirs.
        (output.parent / ".gitignore").write_text("*\n", encoding="utf-8")
    sidecar = _sidecar_path(output)
    tmp_csv, tmp_sidecar = (p.with_name(p.name + ".tmp") for p in (output, sidecar))
    with tmp_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for row in rows.values():
            writer.writerow({col: row.get(col, "") for col in CSV_COLUMNS})
    tmp_sidecar.write_text(json.dumps(descriptions, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_sidecar, sidecar)
    os.replace(tmp_csv, output)


def apply_scores(output: Path, scores: list[dict]) -> dict:
    """Write Claude's scores back. Returns a summary dict.

    Each score: {job_id, stars, verdict, matched_skills, missing_skills, reason}.
    A row whose status the user already set (applied/rejected/...) keeps that
    status; everything else moves to 'scored'.
    """
    rows = read_rows(output)
    descriptions = read_descriptions(output)
    applied = skipped = 0
    for entry in scores:
        jid = entry.get("job_id")
        row = rows.get(jid)
        if row is None:
            skipped += 1
            continue
        row["score"] = _stars(entry.get("stars"))
        row["verdict"] = str(entry.get("verdict", "")).strip()
        row["matched_skills"] = _join(entry.get("matched_skills"))
        row["missing_skills"] = _join(entry.get("missing_skills"))
        row["score_reason"] = str(entry.get("reason", "")).strip()
        if row.get("status") not in USER_STATUSES:
            row["status"] = "scored"
        applied += 1
    _write(output, rows, descriptions)
    return {"applied": applied, "skipped": skipped}


def _stars(v) -> str:
    try:
        n = int(round(float(v)))
    except (TypeError, ValueError):
        return ""
    return str(max(1, min(5, n)))


def _join(v) -> str:
    if isinstance(v, (list, tuple)):
        return "; ".join(str(x).strip() for x in v if str(x).strip())
    return str(v or "").strip()
