#!/usr/bin/env python3
"""Self-heal the Dashboard tab's pivot/funnel formulas.

The Dashboard's funnel counts and QUERY pivots reference the 'Tracker v2' data
region (e.g. =COUNTIF('Tracker v2'!D2:D,"Applied")). New jobs are inserted at the
TOP of Tracker v2 (row 2, newest-first) by sheets_upsert_job.py, so any formula
whose range starts BELOW row 2 silently drops the newest rows and the dashboard
goes stale. This has happened before: the live start row drifted from 2 -> 95,
excluding the top ~93 rows.

This tool scans every Dashboard cell, and for any formula referencing
'Tracker v2'!<COL><N>:<COL...> normalises the hardcoded start row <N> back to 2
(the first data row; row 1 is the header). Only changed cells are written back.
Idempotent: run any time the dashboard looks stale after a scrape/upsert.

Usage:
    python tools/tracker/fix_dashboard_ranges.py [--dry-run] [--tab Dashboard]
"""
from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from _cli import run  # noqa: E402
from _sheets import (DEFAULT_TAB, resolve_sheet_id, get_sheets_service,  # noqa: E402
                     _col_letter)

# One source of truth for the data tab's name (JOB_TRACKER_TAB); renaming the tab
# in Sheets rewrites the formulas, so the pattern below has to follow it.
DATA_TAB = DEFAULT_TAB
FIRST_DATA_ROW = 2  # row 1 is the header

# Matches a range start inside a data-tab reference: !A95: or !A95 (open col).
# The quotes are optional: Sheets stores a one-word tab title unquoted
# (Tracker!D2:D) and only quotes titles that need it ('Tracker v2'!D2:D).
_REF_RE = re.compile(rf"('?{re.escape(DATA_TAB)}'?!\$?)([A-Z]+)(\d+)")


def _normalise(formula: str) -> str:
    def repl(m: re.Match) -> str:
        prefix, col, row = m.group(1), m.group(2), m.group(3)
        if int(row) != FIRST_DATA_ROW:
            return f"{prefix}{col}{FIRST_DATA_ROW}"
        return m.group(0)
    return _REF_RE.sub(repl, formula)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tab", default="Dashboard")
    ap.add_argument("--sheet-id", default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    args.sheet_id = resolve_sheet_id(args.sheet_id)

    svc = get_sheets_service()
    grid = (svc.spreadsheets().values()
            .get(spreadsheetId=args.sheet_id,
                 range=f"'{args.tab}'!A1:Z100",
                 valueRenderOption="FORMULA").execute().get("values", []))

    fixes = []  # (a1, old, new)
    for r, row in enumerate(grid, start=1):
        for c, cell in enumerate(row):
            if not isinstance(cell, str) or not cell.startswith("="):
                continue
            new = _normalise(cell)
            if new != cell:
                a1 = f"{_col_letter(c)}{r}"
                fixes.append((a1, cell, new))

    if not fixes:
        print(f"Dashboard already healthy — all '{DATA_TAB}' references start at "
              f"row {FIRST_DATA_ROW}. Nothing to do.")
        return 0

    for a1, old, new in fixes:
        print(f"  {a1}:\n     - {old}\n     + {new}")

    if args.dry_run:
        print(f"\ndry-run: {len(fixes)} cell(s) would be rewritten. Nothing written.")
        return 0

    data = [{"range": f"'{args.tab}'!{a1}", "values": [[new]]} for a1, _, new in fixes]
    svc.spreadsheets().values().batchUpdate(
        spreadsheetId=args.sheet_id,
        body={"valueInputOption": "USER_ENTERED", "data": data}).execute()
    print(f"\nwrote: {len(fixes)} cell(s). Dashboard now counts the full "
          f"{DATA_TAB} data region.")
    return 0


if __name__ == "__main__":
    run(main)
