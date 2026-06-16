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
from _sheets import (COLUMNS, DEFAULT_TAB, _col_letter, _sheet_gid,  # noqa: E402
                     get_sheets_service, read_existing_links)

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


def _find_row(svc, sid, tab, *, link, company, position) -> tuple[int, str]:
    """Return (1-based row, matched link). Prefer exact link; else company+position."""
    if link:
        row = read_existing_links(svc, sid, tab).get(link.strip())
        if not row:
            raise SystemExit(f"  error: link not found in {tab}: {link}")
        return row, link.strip()
    # company + position fallback: read Company/Position/Link columns
    rng = f"{tab}!A2:{_col_letter(_COL['link'])}"
    rows = svc.spreadsheets().values().get(spreadsheetId=sid, range=rng).execute().get("values", [])
    def norm(s): return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()
    hits = []
    for i, r in enumerate(rows, start=2):
        comp = r[_COL["company"]] if len(r) > _COL["company"] else ""
        pos = r[_COL["position"]] if len(r) > _COL["position"] else ""
        if company.lower() in comp.lower() and (not position or norm(position) in norm(pos) or norm(pos) in norm(position)):
            hits.append((i, r[_COL["link"]] if len(r) > _COL["link"] else ""))
    if not hits:
        raise SystemExit(f"  error: no row matches company={company!r} position={position!r}")
    if len(hits) > 1:
        raise SystemExit(f"  error: {len(hits)} rows match (rows {[h[0] for h in hits]}); pass --link to disambiguate")
    return hits[0]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--link", help="exact listing link (preferred, unambiguous key)")
    ap.add_argument("--company", help="match by company (with --position) when no link")
    ap.add_argument("--position", help="match by position substring (with --company)")
    ap.add_argument("--status", required=True, help="e.g. Applied, Closed, New, Interview, Rejected")
    ap.add_argument("--applied", help="Applied date (YYYY-MM-DD) to set in the Applied column")
    ap.add_argument("--color", choices=sorted(STATUS_COLORS), help="override the status->colour mapping")
    ap.add_argument("--sheet-id", default=os.environ.get("JOB_TRACKER_SHEET_ID"))
    ap.add_argument("--tab", default=DEFAULT_TAB)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.link and not (args.company and args.position):
        print("  error: pass --link, or --company and --position", file=sys.stderr)
        return 2
    if not args.sheet_id:
        print("  error: --sheet-id or $JOB_TRACKER_SHEET_ID required", file=sys.stderr)
        return 2

    svc = get_sheets_service()
    row, link = _find_row(svc, args.sheet_id, args.tab,
                          link=args.link, company=args.company, position=args.position)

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
    sys.exit(main())
