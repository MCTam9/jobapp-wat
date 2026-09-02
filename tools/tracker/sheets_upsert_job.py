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
                     CV_ARTIFACT_RE, DEFAULT_TAB, build_header, ensure_header,
                     execute_sheet_writes, get_sheets_service, plan_sheet_writes,
                     read_existing_rows)


def load_jobs(path: Path) -> list[dict]:
    # Shared loud loader: list / {'jobs':[...]} / single bare job dict; raises on a
    # bad shape (single-input stage) and mirrors title<->position + score<->match_score
    # so a --url JD fetch logs with a populated Position and Match Score.
    return _load_jobs(path)


_REPO = Path(__file__).resolve().parents[2]


def validate_jobs(jobs: list[dict]) -> tuple[list[str], list[str]]:
    """Check the tracker invariants. Returns (hard, soft) issue lists.

    Severity is conditional on what the row IS, which is the distinction the
    warn-everything version lacked:

    - A TAILORED row (one carrying cv_version/cover_letter) represents a package
      that has been written and is about to be sent. Its artifact paths must be
      canonical and must resolve to a real file, and it must carry a score. Those
      are HARD: a broken pointer here is how the tracker ends up citing a
      package that does not exist.
    - A raw SCRAPED row legitimately has no Sector/Salary yet; the agent fills
      them in when it triages. Those stay SOFT, or every routine scrape upsert
      would abort.

    The old version warned about everything and blocked on nothing unless
    --require-complete was passed, and that flag appeared in no workflow doc.
    """
    hard: list[str] = []
    soft: list[str] = []
    for j in jobs:
        who = f"{j.get('company', '?')} | {j.get('position', j.get('title', '?'))}"
        for key, label in (("sector", "Sector"), ("salary", "Salary")):
            if not str(j.get(key, "")).strip():
                soft.append(f"{who}: {label} is blank")
        tailored = j.get("cv_version") or j.get("cover_letter")
        if not tailored:
            continue
        if j.get("match_score") in (None, ""):
            hard.append(f"{who}: tailored row missing match_score")
        for key in ("cv_version", "cover_letter"):
            rel = str(j.get(key) or "").strip()
            if not rel:
                continue
            if not CV_ARTIFACT_RE.match(rel):
                hard.append(f"{who}: {key}={rel!r} must be output/pending/<Package>/"
                            f"<file>.pdf or output/sent/<Package>/<file>.pdf")
            elif not (_REPO / rel).is_file():
                # .exists() accepted a bare DIRECTORY, which is how three
                # incompatible path formats accumulated in the live tracker.
                hard.append(f"{who}: {key} is not a file: {rel}")
    return hard, soft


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
                    help="Also abort on SOFT issues (blank Sector/Salary). Tailored-row "
                         "problems are hard by default and need no flag")
    ap.add_argument("--allow-incomplete", action="store_true",
                    help="Write anyway despite a tailored row with a broken artifact "
                         "path or no score. The documented escape hatch, not the default")
    ap.add_argument("--allow-title-only-score", action="store_true",
                    help="write match_score even when it came from a title-only "
                         "pre-rank (has_jd false). Off by default so every score in "
                         "the tracker is JD-backed by construction")
    ap.add_argument("--replace-row", action="store_true",
                    help="Rewrite the WHOLE row on an update, blanking columns this "
                         "input does not carry. Default is to patch only supplied fields")
    args = ap.parse_args()

    args.sheet_id = resolve_sheet_id(args.sheet_id)

    jobs = load_jobs(args.input)
    print(f"  loaded {len(jobs)} job(s) from {args.input}", flush=True)

    # A title-only pre-rank is not a match score. score_match computes `has_jd`
    # but it is not a tracker column, so once written the number is
    # indistinguishable from a full-JD score -- which is exactly how Orbital sat
    # at "4" (a thin-snippet score, never refreshed) until a re-score put it at
    # 50. Dropping it keeps "every score in the tracker is JD-backed" true by
    # construction, rather than by remembering to re-score.
    if not args.allow_title_only_score:
        dropped = 0
        for j in jobs:
            if j.get("has_jd") is False and str(j.get("match_score") or "").strip():
                j.pop("match_score", None)
                j.pop("score", None)
                dropped += 1
        if dropped:
            print(f"  dropped {dropped} title-only score(s); re-score with the fetched "
                  f"JD to populate Match Score", flush=True)

    hard, soft = validate_jobs(jobs)
    for it in soft:
        print(f"  ⚠ {it}", file=sys.stderr)
    for it in hard:
        print(f"  ✗ {it}", file=sys.stderr)
    if hard and not args.allow_incomplete:
        print(f"  aborting: {len(hard)} tailored-row problem(s). A tailored row points "
              f"at a package about to be sent, so a broken pointer is not a warning. "
              f"Fix the paths/score, or pass --allow-incomplete to write anyway.",
              file=sys.stderr)
        return 3
    if soft and args.require_complete:
        print("  aborting (--require-complete): fill Sector/Salary first.", file=sys.stderr)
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
    if result["appended"]:
        # Say it at the moment of invalidation, not in a doc nobody re-reads.
        # Inserting at row 2 pushes every existing row down, so any row number
        # read BEFORE this call now points at a different company. find_row's
        # --expect-company gate catches the write; this explains it.
        n = result["appended"]
        print(f"  ⚠ every row number read before this call is now stale by {n}: "
              f"rows shifted DOWN {n}. Re-read with query.py, and patch by "
              f"--company/--link rather than --row.", file=sys.stderr, flush=True)
    return 0


if __name__ == "__main__":
    run(main)
