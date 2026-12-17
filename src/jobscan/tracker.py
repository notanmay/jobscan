"""Stateful CSV tracker: merge fresh scan results without losing user state.

The CSV is the product. It is read, merged, and rewritten each scan. Rules:
  - a job already present keeps its status/notes/score* and first_seen; only
    volatile fields and last_seen refresh.
  - columns the user added are kept.
  - a new job is appended as status=new (or filtered if it failed the pre-score).
Full job descriptions live in a sidecar JSON (<output>.descriptions.json) so the
CSV stays small and spreadsheet-friendly while Claude still gets the whole JD.
"""

from __future__ import annotations

import csv
import json
import os
import re
from datetime import date
from pathlib import Path

from .dedupe import job_id, legacy_job_id, source_trust
from .models import CSV_COLUMNS, USER_STATUSES, VOLATILE_FIELDS, Job


# An all-digit id, after a spreadsheet has treated it as a number.
_DAMAGED_ID = re.compile(r"\d{1,11}|\d(\.\d+)?E\+\d+")

_SCORE_FIELDS = ("score", "verdict", "matched_skills", "missing_skills", "score_reason")


class TrackerError(Exception):
    """The tracker file can't be used safely. It has not been changed."""


def _sidecar_path(output: Path) -> Path:
    return output.with_suffix(output.suffix + ".descriptions.json")


def read_rows(output: Path) -> dict[str, dict]:
    return _load(output)[0]


def read_descriptions(output: Path) -> dict[str, str]:
    return _load(output)[1]


def _read_table(output: Path) -> tuple[list[str], list[dict]]:
    """The CSV's columns and its non-blank rows."""
    if not output.exists():
        return [], []
    try:
        # -sig: Excel's "CSV UTF-8" starts with a BOM, which would otherwise become part
        # of the first column's name and hide every job_id.
        with output.open(newline="", encoding="utf-8-sig") as f:
            table = list(csv.reader(f))
    except UnicodeDecodeError as e:
        raise TrackerError(f"{output} is not UTF-8. In Excel, save it as \"CSV UTF-8\".") from e
    if not table:
        return [], []
    columns: list[str] = []
    for name in table[0]:  # a dict needs distinct names, or the user's cells would be lost
        unique, n = name or "unnamed", 2
        while unique in columns:
            unique, n = f"{name or 'unnamed'}_{n}", n + 1
        columns.append(unique)
    return columns, [dict(zip(columns, cells)) for cells in table[1:] if any(cells)]


def _load(output: Path) -> tuple[dict[str, dict], dict[str, str], dict[str, str]]:
    """Returns (rows by id, descriptions by id, {old id: new id}).

    Rows saved before locations were normalized get their new id here, and rows that turn
    out to be the same job are combined. The file itself changes on the next write.
    """
    _, table = _read_table(output)
    if table and not any(row.get("job_id") for row in table):
        raise TrackerError(
            f"{output} has {len(table)} rows but no job_id values, so saving would erase them. "
            "Restore the job_id column (and commas as the separator), or move the file away "
            "to start a new tracker.")

    saved = _read_sidecar(output)
    rows: dict[str, dict] = {}
    descriptions: dict[str, str] = {}
    renamed: dict[str, str] = {}
    for row in table:
        old = row.get("job_id") or ""
        fields = [row.get(k) or "" for k in ("company", "title", "location")]
        legacy = legacy_job_id(*fields)
        jid = job_id(*fields) if not old or old == legacy or _DAMAGED_ID.fullmatch(old) else old
        if old and old != jid:
            renamed[old] = jid
        row["job_id"] = jid
        rows[jid] = _combine(rows[jid], row) if jid in rows else row
        found = (saved.get(i, "") for i in (old, legacy, jid))
        descriptions[jid] = max([descriptions.get(jid, ""), *found], key=len)
    return rows, descriptions, renamed


def _combine(a: dict, b: dict) -> dict:
    """Merge two rows for one job, keeping what the user put in either.

    Only one rating fits, so the higher one is kept.
    """
    def seen(row):
        return row.get("last_seen") or "", source_trust(row.get("source", ""))

    newer, older = (b, a) if seen(b) > seen(a) else (a, b)
    out = dict(older) | {k: v for k, v in newer.items() if v}

    # The higher rating wins, so combining never drops a job off the user's list.
    rated = max((newer, older), key=lambda r: _number(r.get("score")))
    out.update({k: rated.get(k, "") for k in _SCORE_FIELDS})

    out["first_seen"] = min(filter(None, (a.get("first_seen"), b.get("first_seen"))), default="")
    first, second = sorted((newer, older), key=_status_rank)
    out["status"] = first.get("status", "")
    notes = [a.get("notes"), b.get("notes")]
    if _status_rank(second) < _status_rank({"status": "scored"}) and (
            second["status"] != first["status"]):
        notes.append(f"also marked {second['status']}")
    out["notes"] = _join_distinct(notes)
    for column in out.keys() - set(CSV_COLUMNS):  # the user's own columns
        out[column] = _join_distinct([a.get(column), b.get(column)])
    return out


def _status_rank(row: dict) -> int:
    """Lower wins when rows are combined: what the user set beats what jobscan set."""
    order = ["applied", "interested", "<any other user status>", "rejected", "ignored",
             "scored", "picked", "new", "filtered", ""]
    status = row.get("status") or ""
    return order.index(status if status in order else "<any other user status>")


def _join_distinct(values) -> str:
    return " | ".join(dict.fromkeys(v for v in values if v))


def _number(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _read_sidecar(output: Path) -> dict[str, str]:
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
    rows, descriptions, _ = _load(output)

    added = updated = filtered = 0
    for job in jobs:
        jid = job.job_id
        descriptions[jid] = job.description or descriptions.get(jid, "")
        existing = rows.get(jid)
        if existing is None:
            # A row with an old id whose title or company the user has since edited.
            old = legacy_job_id(job.company, job.title, job.location)
            if old in rows:
                existing = rows[jid] = rows.pop(old) | {"job_id": jid}
                descriptions[jid] = descriptions[jid] or descriptions.get(old, "")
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
    columns = list(dict.fromkeys([*_read_table(output)[0], *CSV_COLUMNS,
                                  *(c for row in rows.values() for c in row)]))
    tmp_csv, tmp_sidecar = (p.with_name(p.name + ".tmp") for p in (output, sidecar))
    with tmp_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        for row in rows.values():
            writer.writerow({col: row.get(col, "") for col in columns})
    tmp_sidecar.write_text(json.dumps(descriptions, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_sidecar, sidecar)
    os.replace(tmp_csv, output)


def pick(output: Path, job_ids: list[str]) -> int:
    """Mark unrated jobs as chosen for rating. Returns how many were marked."""
    rows, descriptions, renamed = _load(output)
    chosen = [rows.get(renamed.get(i, i)) for i in job_ids]
    chosen = [row for row in chosen if row and row.get("status") == "new"]
    for row in chosen:
        row["status"] = "picked"
    _write(output, rows, descriptions)
    return len(chosen)


def apply_scores(output: Path, scores: list[dict]) -> dict:
    """Write Claude's scores back. Returns a summary dict.

    Each score: {job_id, stars, verdict, matched_skills, missing_skills, reason}.
    A row whose status the user already set (applied/rejected/...) keeps that
    status; everything else moves to 'scored'.
    """
    rows, descriptions, renamed = _load(output)
    applied = skipped = 0
    for entry in scores:
        jid = entry.get("job_id")
        row = rows.get(renamed.get(jid, jid))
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
