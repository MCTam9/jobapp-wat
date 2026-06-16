#!/usr/bin/env python3
"""Tidy the drop-down list on the tracker's Status column.

The tracker is a native Sheets **Table**, and Status is a DROPDOWN typed column
whose option list lives in the table's columnProperties (NOT a cell-level
dataValidation, which the API rejects on typed columns with "not allowed on
cells in typed columns"). So this edits the option list via `updateTable`,
writing back the FULL columnProperties so other typed columns (e.g. Sector) are
preserved untouched.

Canonical Status list, in pipeline order, kept in sync with the colour
convention (memory tracker-color-convention) and STATUS_COLORS in
sheets_set_status.py:

    New / Interested / Applied / Interview / Offer / Rejected / Withdrawn / Closed

(Adds New + Closed, which were in use but missing from the old list; drops the
unused informal "Ghosted". Keeps Offer as a real pipeline stage.)

Usage:
  python tools/tracker/set_status_validation.py --dry-run
  python tools/tracker/set_status_validation.py
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from _sheets import (COLUMNS, DEFAULT_TAB, _sheet_gid,  # noqa: E402
                     get_sheets_service)

CANONICAL_STATUSES = [
    "New", "Interested", "Applied", "Interview", "Offer",
    "Rejected", "Withdrawn", "Closed",
]
_STATUS_COL = next(i for i, (_, k) in enumerate(COLUMNS) if k == "status")  # 3 (col D)


def _find_table(svc, sid, gid):
    """Return (tableId, columnProperties[]) for the table on tab `gid`."""
    meta = svc.spreadsheets().get(
        spreadsheetId=sid,
        fields="sheets(properties(sheetId),tables(tableId,range,columnProperties))",
    ).execute()
    for sh in meta.get("sheets", []):
        if sh.get("properties", {}).get("sheetId") != gid:
            continue
        for t in sh.get("tables", []):
            if t.get("range", {}).get("sheetId") == gid:
                return t["tableId"], t.get("columnProperties", [])
    raise SystemExit(f"  error: no table found on tab gid {gid}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sheet-id", default=os.environ.get("JOB_TRACKER_SHEET_ID"))
    ap.add_argument("--tab", default=DEFAULT_TAB)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.sheet_id:
        print("  error: --sheet-id or $JOB_TRACKER_SHEET_ID required", file=sys.stderr)
        return 2

    svc = get_sheets_service()
    gid = _sheet_gid(svc, args.sheet_id, args.tab)
    table_id, cps = _find_table(svc, args.sheet_id, gid)

    # Mutate only the Status column entry; keep every other column as-is.
    new_cps, before, found = [], None, False
    for cp in cps:
        idx = cp.get("columnIndex", 0)
        cp = {**cp, "columnIndex": idx}  # make index explicit for write-back
        if idx == _STATUS_COL or cp.get("columnName") == "Status":
            found = True
            old = cp.get("dataValidationRule", {}).get("condition", {}).get("values", [])
            before = [v.get("userEnteredValue") for v in old]
            cp["columnType"] = "DROPDOWN"
            cp["dataValidationRule"] = {
                "condition": {
                    "type": "ONE_OF_LIST",
                    "values": [{"userEnteredValue": s} for s in CANONICAL_STATUSES],
                }
            }
        new_cps.append(cp)
    if not found:
        raise SystemExit("  error: Status column not found in table columnProperties")

    print(f"  table {table_id} on '{args.tab}' (gid {gid}), Status dropdown:")
    print(f"    before: {' / '.join(before) if before else '(none)'}")
    print(f"    after:  {' / '.join(CANONICAL_STATUSES)}")
    if args.dry_run:
        print("  dry-run: nothing written.")
        return 0

    svc.spreadsheets().batchUpdate(
        spreadsheetId=args.sheet_id,
        body={"requests": [{
            "updateTable": {
                "table": {"tableId": table_id, "columnProperties": new_cps},
                "fields": "columnProperties",
            }
        }]},
    ).execute()
    print("  wrote: Status dropdown list tidied.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
