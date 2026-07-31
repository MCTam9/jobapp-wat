"""Set a tracker row's Status (+ optional Applied date) and fill COLOUR, by link.

The recurring "I applied to X" / "X closed" operation, made deterministic instead
of ad-hoc Sheets API calls. Encodes the row-colour convention (see memory
tracker-color-convention):

    new      -> white   (open, not yet applied)
    applied  -> yellow
    closed   -> grey    (no longer accepting; kept on record, never deleted)

Colour follows Status automatically; override with --color if needed. Other
statuses (Interview, Rejected, ...) leave the fill unchanged unless --color given.
Non-destructive: updates one row in place, never deletes.

    python tools/tracker/sheets_set_status.py --link "<url>" --status Applied --applied 2026-06-12
    python tools/tracker/sheets_set_status.py --company AECOM --position "AI Solution Engineer" --status Applied --applied 2026-06-12
    python tools/tracker/sheets_set_status.py --link "<url>" --status Closed --dry-run

Env: GOOGLE_APPLICATION_CREDENTIALS, JOB_TRACKER_SHEET_ID (or --sheet-id).
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _cli import run  # noqa: E402
from _sheets import (resolve_sheet_id,  # noqa: E402
                     COLUMNS, DEFAULT_TAB, _col_letter, _sheet_gid,
                     find_row, get_sheets_service, read_existing_rows)

# The row-fill convention. RGB 0-1.
_GREY = {"red": 0.85, "green": 0.85, "blue": 0.85}
STATUS_COLORS = {
    "new": {"red": 1, "green": 1, "blue": 1},            # white / clear
    "applied": {"red": 1, "green": 0.9, "blue": 0.45},   # yellow
    "closed": _GREY,                                      # grey (role closed, neutral)
    "withdrawn": _GREY,                                  # grey (we pulled out, neutral)
    "rejected": {"red": 0.96, "green": 0.78, "blue": 0.78},  # red (they said no)
}
_COL = {key: i for i, (_, key) in enumerate(COLUMNS)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--link", help="exact listing link (preferred, unambiguous key)")
    ap.add_argument("--company", help="match by company (with --position) when no link")
    ap.add_argument("--position", help="match by position substring (with --company)")
    ap.add_argument("--status", required=True, help="e.g. Applied, Closed, New, Interview, Rejected")
    ap.add_argument("--applied", help="Applied date (YYYY-MM-DD) to set in the Applied column")
    ap.add_argument("--color", choices=sorted(STATUS_COLORS), help="override the status->colour mapping")
    ap.add_argument("--sheet-id", default=None)
    ap.add_argument("--tab", default=DEFAULT_TAB)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.link and not (args.company and args.position):
        print("  error: pass --link, or --company and --position", file=sys.stderr)
        return 2
    args.sheet_id = resolve_sheet_id(args.sheet_id)

    svc = get_sheets_service()
    target = find_row(read_existing_rows(svc, args.sheet_id, args.tab),
                      link=args.link, company=args.company, position=args.position)
    row, link = target["_row"], (target.get("link") or "")

    color_key = args.color or args.status.lower()
    color = STATUS_COLORS.get(color_key)
    plan = [f"Status -> {args.status!r}"]
    if args.applied:
        plan.append(f"Applied -> {args.applied}")
    plan.append(f"colour -> {color_key if color else 'unchanged'}")
    print(f"  row {row} ({link[:50]}): " + ", ".join(plan))

    if args.dry_run:
        print("  dry-run: nothing written.")
        return 0

    data = [{"range": f"{args.tab}!{_col_letter(_COL['status'])}{row}", "values": [[args.status]]}]
    if args.applied:
        data.append({"range": f"{args.tab}!{_col_letter(_COL['applied'])}{row}", "values": [[args.applied]]})
    svc.spreadsheets().values().batchUpdate(
        spreadsheetId=args.sheet_id,
        body={"valueInputOption": "USER_ENTERED", "data": data}).execute()
    if color:
        gid = _sheet_gid(svc, args.sheet_id, args.tab)
        svc.spreadsheets().batchUpdate(spreadsheetId=args.sheet_id, body={"requests": [{"repeatCell": {
            "range": {"sheetId": gid, "startRowIndex": row - 1, "endRowIndex": row,
                      "startColumnIndex": 0, "endColumnIndex": len(COLUMNS)},
            "cell": {"userEnteredFormat": {"backgroundColor": color}},
            "fields": "userEnteredFormat.backgroundColor"}}]}).execute()
    print(f"  wrote: row {row} updated.")
    return 0


if __name__ == "__main__":
    run(main)
