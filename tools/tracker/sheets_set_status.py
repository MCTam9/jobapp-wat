"""Set a tracker row's Status (+ optional Applied date) and fill COLOUR.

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
    python tools/tracker/sheets_set_status.py --row 38 --expect-company Acme --status Rejected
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
from _cli import EXIT_USAGE, die, run  # noqa: E402
from _sheets import (resolve_sheet_id, STATUS_FILLS as _SHARED_FILLS,  # noqa: E402
                     COLUMNS, DEFAULT_TAB, _col_letter, _sheet_gid, advance_stage,
                     find_row, get_sheets_service, read_existing_rows)

# The row-fill convention. RGB 0-1.
_GREY = {"red": 0.85, "green": 0.85, "blue": 0.85}
STATUS_COLORS = {s.lower(): c for s, c in _SHARED_FILLS.items()}
_COL = {key: i for i, (_, key) in enumerate(COLUMNS)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--link", help="exact listing link (preferred, unambiguous key)")
    ap.add_argument("--row", type=int, help="1-based tracker row, as query.py prints it. "
                                            "Needs --expect-company: row numbers shift")
    ap.add_argument("--expect-company", default=None,
                    help="required with --row: the row's Company as the sheet reads "
                         "it NOW. Row numbers shift when jobs insert at the top")
    ap.add_argument("--company", help="match by company (with --position) when no link")
    ap.add_argument("--position", help="match by position substring (with --company)")
    ap.add_argument("--status", required=True, help="e.g. Applied, Closed, New, Interview, Rejected")
    ap.add_argument("--applied", help="Applied date (YYYY-MM-DD) to set in the Applied column")
    ap.add_argument("--color", choices=sorted(STATUS_COLORS), help="override the status->colour mapping")
    ap.add_argument("--sheet-id", default=None)
    ap.add_argument("--tab", default=DEFAULT_TAB)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.link and not args.row and not (args.company and args.position):
        die("pass --link, --row, or --company and --position", EXIT_USAGE)
    args.sheet_id = resolve_sheet_id(args.sheet_id)

    svc = get_sheets_service()
    target = find_row(read_existing_rows(svc, args.sheet_id, args.tab),
                      link=args.link, row=args.row, expect_company=args.expect_company,
                      company=args.company, position=args.position)
    row, link = target["_row"], (target.get("link") or "")

    color_key = args.color or args.status.lower()
    color = STATUS_COLORS.get(color_key)
    plan = [f"Status -> {args.status!r}"]
    if args.applied:
        plan.append(f"Applied -> {args.applied}")
    plan.append(f"colour -> {color_key if color else 'unchanged'}")
    _stage = advance_stage(target.get("furthest_stage"), args.status)
    if _stage and _stage != (target.get("furthest_stage") or "").strip():
        plan.append(f"furthest stage -> {_stage}")
    print(f"  row {row} ({link[:50]}): " + ", ".join(plan))

    if args.dry_run:
        print("  dry-run: nothing written.")
        return 0

    data = [{"range": f"{args.tab}!{_col_letter(_COL['status'])}{row}", "values": [[args.status]]}]
    # Keep the high-water mark current in the SAME write as the status. Status
    # regresses (Interview -> Rejected); Furthest Stage must not, or the
    # Dashboard's interview rate silently decays back to counting live rows only.
    stage = advance_stage(target.get("furthest_stage"), args.status)
    if stage and stage != (target.get("furthest_stage") or "").strip():
        data.append({"range": f"{args.tab}!{_col_letter(_COL['furthest_stage'])}{row}",
                     "values": [[stage]]})
        print(f"  furthest stage -> {stage!r}")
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
