"""Delete a single Tracker v2 row (dedup/cleanup only).

The tracker convention is to KEEP dead rows (closed/withdrawn stay grey, never
deleted) — this tool is NOT for that. Its only sanctioned use is removing an
accidental DUPLICATE: the same role logged twice (e.g. once by agency name, once
by client name, with different links so link-dedup missed it). Merge the good
fields onto the keeper first (set_fields.py), then delete the surplus row here.

Match the row by --link (preferred, unambiguous), --row (1-based), or
--company [+ --position]. Always --dry-run first. Deletes exactly one row; if a
company/position match is ambiguous it refuses and asks for --row/--link.

    python tools/tracker/delete_row.py --link "<url>" --dry-run
    python tools/tracker/delete_row.py --link "<url>"

Env: GOOGLE_APPLICATION_CREDENTIALS, JOB_TRACKER_SHEET_ID (or --sheet-id).
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _cli import EXIT_REFUSED, EXIT_USAGE, die, run  # noqa: E402
from _sheets import (resolve_sheet_id,  # noqa: E402
                     COLUMNS, DEFAULT_TAB, get_sheets_service,
                     read_existing_rows, _sheet_gid)

_COL = {key: i for i, (_, key) in enumerate(COLUMNS)}


def _find(rows, *, link, row, company, position) -> dict:
    if row:
        hits = [r for r in rows if r["_row"] == row]
    elif link:
        lk = link.strip()
        hits = [r for r in rows if (r.get("link") or "").strip() == lk]
    else:
        def norm(s): return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()
        hits = [r for r in rows
                if company.lower() in (r.get("company") or "").lower()
                and (not position or norm(position) in norm(r.get("position")))]
    if not hits:
        die("no row matched.", EXIT_REFUSED)
    if len(hits) > 1:
        die(f"{len(hits)} rows matched (rows {[r['_row'] for r in hits]}); "
            f"disambiguate with --row/--link.", EXIT_REFUSED)
    return hits[0]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--link")
    ap.add_argument("--row", type=int)
    ap.add_argument("--company")
    ap.add_argument("--position")
    ap.add_argument("--sheet-id", default=None)
    ap.add_argument("--tab", default=DEFAULT_TAB)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if not (args.link or args.row or args.company):
        die("pass --link, --row, or --company.", EXIT_USAGE)
    args.sheet_id = resolve_sheet_id(args.sheet_id)

    svc = get_sheets_service()
    rows = read_existing_rows(svc, args.sheet_id, args.tab)
    target = _find(rows, link=args.link, row=args.row,
                   company=args.company, position=args.position)
    r = target["_row"]
    label = f"row {r}: {target.get('company')} | {target.get('position')} | {target.get('link')}"
    if args.dry_run:
        print(f"  dry-run: would DELETE {label}")
        return 0

    gid = _sheet_gid(svc, args.sheet_id, args.tab)
    svc.spreadsheets().batchUpdate(
        spreadsheetId=args.sheet_id,
        body={"requests": [{"deleteDimension": {"range": {
            "sheetId": gid, "dimension": "ROWS",
            "startIndex": r - 1, "endIndex": r,  # 0-based, end-exclusive
        }}}]}).execute()
    print(f"  deleted {label}")
    return 0


if __name__ == "__main__":
    run(main)
