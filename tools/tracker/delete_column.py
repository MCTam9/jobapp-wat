"""Delete a column from a tracker tab by its HEADER NAME (structural, one-off).

Finds the header cell in row 1 whose text matches --header (case-insensitive) and
deletes that whole column via deleteDimension (data shifts left). Use for retiring
a column from the schema; remember to also drop it from _sheets.COLUMNS so the
code's column map stays in sync.

SAFETY: a column delete shifts every column to its right. Check that nothing
(other tabs' formulas, named ranges) references columns to the right by LETTER
before running. The Dashboard tab references Tracker v2 cols A/C/D/E only.

    python tools/tracker/delete_column.py --header City --dry-run
    python tools/tracker/delete_column.py --header City

Env: GOOGLE_APPLICATION_CREDENTIALS, JOB_TRACKER_SHEET_ID (or --sheet-id).
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _cli import EXIT_REFUSED, EXIT_USAGE, die, run  # noqa: E402
from _sheets import (resolve_sheet_id,  # noqa: E402
                     DEFAULT_TAB, _col_letter, _sheet_gid,
                     get_sheets_service)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--header", required=True, help="exact header text to delete")
    ap.add_argument("--sheet-id", default=None)
    ap.add_argument("--tab", default=DEFAULT_TAB)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--confirm", metavar="HEADER", default=None,
                    help="the exact header text being deleted. Required to proceed: "
                         "a bare yes/no flag is one an agent can pass as easily as "
                         "--dry-run, so the gate is the data")
    args = ap.parse_args()
    args.sheet_id = resolve_sheet_id(args.sheet_id)

    svc = get_sheets_service()
    header = (svc.spreadsheets().values()
              .get(spreadsheetId=args.sheet_id, range=f"{args.tab}!1:1")
              .execute().get("values", [[]]))[0]
    idx = next((i for i, h in enumerate(header)
                if h.strip().lower() == args.header.strip().lower()), None)
    if idx is None:
        die(f"header {args.header!r} not found in {args.tab}. Headers: {header}",
            EXIT_USAGE)

    print(f"  {args.tab}: delete column {_col_letter(idx)} ({header[idx]!r})")
    if args.dry_run:
        print("  dry-run: nothing written.")
        print(f"  to proceed: --confirm {header[idx]!r}")
        return 0

    if (args.confirm or "").strip() != header[idx].strip():
        die(f"refusing to delete column {_col_letter(idx)} ({header[idx]!r}); this "
            f"drops every value in it.\n"
            f"  --confirm must be the header text, exactly: {header[idx]!r}"
            + (f" (got {args.confirm!r})" if args.confirm else " (not given)"),
            EXIT_REFUSED, fix="run --dry-run first and show the user the column")

    gid = _sheet_gid(svc, args.sheet_id, args.tab)
    svc.spreadsheets().batchUpdate(spreadsheetId=args.sheet_id, body={"requests": [{
        "deleteDimension": {"range": {"sheetId": gid, "dimension": "COLUMNS",
                                      "startIndex": idx, "endIndex": idx + 1}}}]}).execute()
    print(f"  deleted column {_col_letter(idx)}. Update _sheets.COLUMNS to match.")
    return 0


if __name__ == "__main__":
    run(main)
