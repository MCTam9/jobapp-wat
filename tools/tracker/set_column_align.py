#!/usr/bin/env python3
"""Force a consistent horizontal alignment on one tracker column.

Why this exists: a bare currency figure like "£55,000" is auto-detected as a
number and right-aligns, while text values ("£30-35k (est.)", "Undisclosed",
ranges) stay left, so a column ends up visually ragged. This applies one
alignment to the WHOLE column below the header (no end row), so existing AND
future rows render consistently.

Usage:
  python tools/tracker/set_column_align.py --header Salary --align LEFT
  python tools/tracker/set_column_align.py --header Salary --align LEFT --dry-run
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from _sheets import (COLUMNS, DEFAULT_TAB, _sheet_gid,  # noqa: E402
                     get_sheets_service)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--header", required=True, help="column header, e.g. Salary")
    ap.add_argument("--align", default="LEFT", choices=["LEFT", "CENTER", "RIGHT"])
    ap.add_argument("--sheet-id", default=os.environ.get("JOB_TRACKER_SHEET_ID"))
    ap.add_argument("--tab", default=DEFAULT_TAB)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.sheet_id:
        print("  error: --sheet-id or $JOB_TRACKER_SHEET_ID required", file=sys.stderr)
        return 2

    headers = [h for h, _ in COLUMNS]
    if args.header not in headers:
        print(f"  error: unknown header {args.header!r}; known: {headers}", file=sys.stderr)
        return 2
    col = headers.index(args.header)

    svc = get_sheets_service()
    gid = _sheet_gid(svc, args.sheet_id, args.tab)

    print(f"  '{args.header}' column (idx {col}) on '{args.tab}' -> align {args.align} (all data rows)")
    if args.dry_run:
        print("  dry-run: nothing written.")
        return 0

    svc.spreadsheets().batchUpdate(
        spreadsheetId=args.sheet_id,
        body={"requests": [{
            "repeatCell": {
                "range": {
                    "sheetId": gid,
                    "startRowIndex": 1,            # skip header, to end of column
                    "startColumnIndex": col,
                    "endColumnIndex": col + 1,
                },
                "cell": {"userEnteredFormat": {"horizontalAlignment": args.align}},
                "fields": "userEnteredFormat.horizontalAlignment",
            }
        }]},
    ).execute()
    print("  wrote: alignment applied.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
