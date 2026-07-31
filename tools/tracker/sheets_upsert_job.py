"""Upsert scraped jobs into the Tracker v2 tab, deduped by link.

Reads a JSON file of jobs (a list, or {"jobs": [...]}) matching
tools/_schemas/job.json and INSERTS new ones at the top (row 2, under the header,
keeping the tracker newest-first) / updates existing rows whose link already
appears in the sheet. Non-destructive: only inserts or updates the matched row,
never deletes.

Usage:
    python tools/tracker/sheets_upsert_job.py --input .tmp/jobs_raw.json
    python tools/tracker/sheets_upsert_job.py --input .tmp/jobs_raw.json --dry-run
    python tools/tracker/sheets_upsert_job.py --input f.json --status "New" --tab "Tracker v2"

Env: GOOGLE_APPLICATION_CREDENTIALS, JOB_TRACKER_SHEET_ID (or --sheet-id).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _cli import run  # noqa: E402
from _jobio import load_jobs as _load_jobs  # noqa: E402
from _sheets import (resolve_sheet_id,  # noqa: E402
                     DEFAULT_TAB, build_header, ensure_header,
                     execute_sheet_writes, get_sheets_service, plan_sheet_writes,
                     read_existing_rows)


def load_jobs(path: Path) -> list[dict]:
    # Shared loud loader: list / {'jobs':[...]} / single bare job dict; raises on a
    # bad shape (single-input stage) and mirrors title<->position + score<->match_score
    # so a --url JD fetch logs with a populated Position and Match Score.
    return _load_jobs(path)


_REPO = Path(__file__).resolve().parents[2]


def validate_jobs(jobs: list[dict]) -> list[str]:
    """Enforce the tracker invariants that were previously prose-only discipline:
    every row should carry Sector + Salary, and a TAILORED row (one with a
    cv_version / cover_letter) must also carry a match_score and point at artifact
    files that actually exist on disk (the tailor<->log reciprocity). Returns a list
    of human-readable issues (empty = clean)."""
    issues: list[str] = []
    for j in jobs:
        who = f"{j.get('company', '?')} | {j.get('position', j.get('title', '?'))}"
        if not str(j.get("sector", "")).strip():
            issues.append(f"{who}: Sector is blank")
        if not str(j.get("salary", "")).strip():
            issues.append(f"{who}: Salary is blank")
        tailored = j.get("cv_version") or j.get("cover_letter")
        if tailored:
            if j.get("match_score") in (None, ""):
                issues.append(f"{who}: tailored row missing match_score")
            for key in ("cv_version", "cover_letter"):
                rel = j.get(key)
                if rel and not (_REPO / rel).exists():
                    issues.append(f"{who}: {key} file not found: {rel}")
    return issues


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--input", type=Path, required=True, help="JSON file of jobs")
    ap.add_argument("--sheet-id", default=None,
                    help="Spreadsheet id (default: $JOB_TRACKER_SHEET_ID)")
    ap.add_argument("--tab", default=DEFAULT_TAB, help=f"Tab name (default: {DEFAULT_TAB})")
    ap.add_argument("--status", default="New",
                    help="Status for jobs that don't carry one (default: New)")
    ap.add_argument("--dry-run", action="store_true",
                    help="Plan only — print what would be written, touch nothing")
    ap.add_argument("--require-complete", action="store_true",
                    help="Abort if any row is missing Sector/Salary, or a tailored row "
                         "lacks match_score or points at a missing CV/letter file")
    ap.add_argument("--replace-row", action="store_true",
                    help="Rewrite the WHOLE row on an update, blanking columns this "
                         "input does not carry. Default is to patch only supplied fields")
    args = ap.parse_args()

    args.sheet_id = resolve_sheet_id(args.sheet_id)

    jobs = load_jobs(args.input)
    print(f"  loaded {len(jobs)} job(s) from {args.input}", flush=True)

    issues = validate_jobs(jobs)
    if issues:
        print(f"  ⚠ {len(issues)} tracker-invariant issue(s):", file=sys.stderr)
        for it in issues:
            print(f"    - {it}", file=sys.stderr)
        if args.require_complete:
            print("  aborting (--require-complete). Fill Sector/Salary/match_score or "
                  "fix the artifact paths, then re-run.", file=sys.stderr)
            return 3

    service = get_sheets_service()
    ensure_header(service, args.sheet_id, args.tab, build_header())
    # Full rows, not just the link map: they carry company/position too, which is
    # what lets a link-less job match an existing row instead of appending a
    # duplicate on every run.
    existing = read_existing_rows(service, args.sheet_id, args.tab)
    plan = plan_sheet_writes(jobs, existing, default_status=args.status,
                             mode="replace" if args.replace_row else "patch")

    n_up, n_app = len(plan["updates"]), len(plan["appends"])
    print(f"  plan: {n_app} new, {n_up} update(s) (vs {len(existing)} existing rows)", flush=True)

    if args.dry_run:
        for row in plan["appends"][:10]:
            print(f"    + {row[0]} | {row[1]}")
        if n_app > 10:
            print(f"    ... and {n_app - 10} more")
        print("  dry-run: nothing written.")
        return 0

    result = execute_sheet_writes(service, args.sheet_id, args.tab, plan)
    print(f"  wrote: {result['appended']} inserted at top, {result['updated']} updated.", flush=True)
    return 0


if __name__ == "__main__":
    run(main)
