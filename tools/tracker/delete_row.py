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
                     COLUMNS, DEFAULT_TAB, find_row, get_sheets_service,
                     read_existing_rows, _sheet_gid)

_COL = {key: i for i, (_, key) in enumerate(COLUMNS)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--link")
    ap.add_argument("--row", type=int)
    ap.add_argument("--expect-company", default=None,
                    help="required with --row: the row's Company as the sheet reads "
                         "it NOW. Row numbers shift when jobs insert at the top")
    ap.add_argument("--company")
    ap.add_argument("--position")
    ap.add_argument("--sheet-id", default=None)
    ap.add_argument("--tab", default=DEFAULT_TAB)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--confirm", metavar="COMPANY", default=None,
                    help="the target row's Company, exactly as --dry-run prints it. "
                         "Required to delete: a bare yes/no flag is one an agent can "
                         "pass as easily as --dry-run, so the gate is the data")
    args = ap.parse_args()
    if not (args.link or args.row or args.company):
        die("pass --link, --row, or --company.", EXIT_USAGE)
    args.sheet_id = resolve_sheet_id(args.sheet_id)

    svc = get_sheets_service()
    rows = read_existing_rows(svc, args.sheet_id, args.tab)
    target = find_row(rows, link=args.link, row=args.row,
                      expect_company=args.expect_company,
                      company=args.company, position=args.position)
    r = target["_row"]
    label = f"row {r}: {target.get('company')} | {target.get('position')} | {target.get('link')}"
    if args.dry_run:
        print(f"  dry-run: would DELETE {label}")
        print(f"  to proceed: --confirm {target.get('company')!r}")
        return 0

    actual = (target.get("company") or "").strip()
    if (args.confirm or "").strip() != actual:
        die(f"refusing to delete {label}.\n"
            f"  --confirm must be the row's Company, exactly: {actual!r}"
            + (f" (got {args.confirm!r})" if args.confirm else " (not given)"),
            EXIT_REFUSED, fix="run --dry-run first and show the user the target row")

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
