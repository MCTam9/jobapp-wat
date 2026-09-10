#!/usr/bin/env python3
"""Reset every tracker row to one fixed height and stop long Notes text from
re-expanding it.

Why this exists: no tool ever set a row height or a wrap strategy on the
tracker, so whatever it did was either a manual one-off resize or the Sheets
API default. Two things drift it apart from there:

1. Long free text in a wrap-enabled cell (Notes, most often) auto-expands that
   row's height to fit the wrapped content — so a row logging a rejection email
   ends up taller than a plain status-update row right above it.
2. `execute_sheet_writes` (tools/_sheets.py) inserts new job rows with
   `inheritFromBefore=False`, which pulls formatting from the row below rather
   than a hand-set height above, so freshly-scraped rows can land at a
   different height than older, manually-resized ones.

Fix: CLIP text wrapping on the whole data region (long Notes text is still
there in full, just not wrapped — click the cell to read it) and force one
row height. That is deterministic and future writes cannot re-drift it,
because a clipped cell's row never grows to fit its content.

Usage:
  python tools/tracker/fix_row_heights.py --dry-run
  python tools/tracker/fix_row_heights.py --confirm          # 30px, the user's setting
  python tools/tracker/fix_row_heights.py --confirm --height 21
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from _cli import run  # noqa: E402
from _sheets import (COLUMNS, DEFAULT_TAB, _sheet_gid,  # noqa: E402
                     get_sheets_service, resolve_sheet_id)

DEFAULT_HEIGHT = 30  # the user's chosen fixed height (Sheets' own default is 21)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--height", type=int, default=DEFAULT_HEIGHT,
                     help=f"row height in pixels (default: {DEFAULT_HEIGHT})")
    ap.add_argument("--sheet-id", default=None)
    ap.add_argument("--tab", default=DEFAULT_TAB)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--confirm", action="store_true",
                     help="required to write; --dry-run alone only reports")
    args = ap.parse_args()

    if not args.dry_run and not args.confirm:
        print("  refused: pass --dry-run to preview or --confirm to write.",
              file=sys.stderr)
        return 2

    args.sheet_id = resolve_sheet_id(args.sheet_id)
    n_cols = len(COLUMNS)

    svc = get_sheets_service()
    gid = _sheet_gid(svc, args.sheet_id, args.tab)
    meta = svc.spreadsheets().get(
        spreadsheetId=args.sheet_id,
        ranges=[f"{args.tab}!A1:A"], fields="sheets.properties.gridProperties"
    ).execute()
    n_rows = meta["sheets"][0]["properties"]["gridProperties"]["rowCount"]

    print(f"  '{args.tab}': {n_rows} rows x {n_cols} cols -> "
          f"clip wrap, height {args.height}px, header (row 1) untouched")
    if args.dry_run:
        print("  dry-run: nothing written.")
        return 0

    reqs = [
        {"repeatCell": {  # clip data rows so long Notes text can't re-expand height
            "range": {"sheetId": gid, "startRowIndex": 1, "endRowIndex": n_rows,
                      "startColumnIndex": 0, "endColumnIndex": n_cols},
            "cell": {"userEnteredFormat": {"wrapStrategy": "CLIP"}},
            "fields": "userEnteredFormat.wrapStrategy"}},
        {"updateDimensionProperties": {  # one fixed height, data rows only
            "range": {"sheetId": gid, "dimension": "ROWS",
                      "startIndex": 1, "endIndex": n_rows},
            "properties": {"pixelSize": args.height},
            "fields": "pixelSize"}},
    ]
    svc.spreadsheets().batchUpdate(
        spreadsheetId=args.sheet_id, body={"requests": reqs}).execute()
    print("  wrote: rows clipped and reset to a fixed height.")
    return 0


if __name__ == "__main__":
    run(main)
