"""Set arbitrary Tracker v2 column values on an existing row, non-destructively.

The generic "patch a few cells" operation (location, salary, sector, deadline,
notes corrections) without rewriting the whole row or disturbing colour/status.
Match the row by --link (preferred), --row (1-based), or --company [+ --position].
Pass one or more FIELD=VALUE pairs using the COLUMNS keys (company, position,
sector, status, source, location, city, salary, applied, last_contact,
next_followup, posted, deadline, match_score, cv_version, cover_letter, link,
notes). Only the named cells are written.

    python tools/tracker/set_fields.py --row 12 location="Aldgate Tower, 2 Leman Street, London E1 8FA"
    python tools/tracker/set_fields.py --link "<url>" salary="£50,000 - £55,000" sector=A
    python tools/tracker/set_fields.py --company AECOM --position "AI Solution Engineer" location="..."

Env: GOOGLE_APPLICATION_CREDENTIALS, JOB_TRACKER_SHEET_ID (or --sheet-id).
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _cli import EXIT_USAGE, die, run  # noqa: E402
from _sheets import (resolve_sheet_id,  # noqa: E402
                     COLUMNS, DEFAULT_TAB, _col_letter, find_row,
                     get_sheets_service, read_existing_rows)

_KEYS = {key for _, key in COLUMNS}
_COL = {key: i for i, (_, key) in enumerate(COLUMNS)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--link")
    ap.add_argument("--row", type=int)
    ap.add_argument("--company")
    ap.add_argument("--position")
    ap.add_argument("--sheet-id", default=None)
    ap.add_argument("--tab", default=DEFAULT_TAB)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("pairs", nargs="+", help="FIELD=VALUE (keys = COLUMNS keys)")
    args = ap.parse_args()

    if not (args.link or args.row or args.company):
        print("  error: pass --link, --row, or --company", file=sys.stderr)
        return 2
    args.sheet_id = resolve_sheet_id(args.sheet_id)

    updates = {}
    for p in args.pairs:
        if "=" not in p:
            die(f"bad pair {p!r}, expected FIELD=VALUE", EXIT_USAGE)
        k, v = p.split("=", 1)
        k = k.strip()
        if k not in _KEYS:
            die(f"unknown field {k!r}. Valid: {sorted(_KEYS)}", EXIT_USAGE)
        updates[k] = v

    svc = get_sheets_service()
    row = find_row(read_existing_rows(svc, args.sheet_id, args.tab),
                   link=args.link, row=args.row,
                   company=args.company, position=args.position)["_row"]

    data = [{"range": f"{args.tab}!{_col_letter(_COL[k])}{row}", "values": [[v]]}
            for k, v in updates.items()]
    print(f"  row {row}: " + ", ".join(f"{k} -> {v!r}" for k, v in updates.items()))
    if args.dry_run:
        print("  dry-run: nothing written.")
        return 0
    svc.spreadsheets().values().batchUpdate(
        spreadsheetId=args.sheet_id,
        body={"valueInputOption": "USER_ENTERED", "data": data}).execute()
    print(f"  wrote: row {row}, {len(data)} cell(s).")
    return 0


if __name__ == "__main__":
    run(main)
