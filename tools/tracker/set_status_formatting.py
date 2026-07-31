"""Install/repair native conditional-formatting rules that colour a Tracker v2 row
by its Status text — so the fill follows Status **automatically**, no matter how
Status changes (the in-sheet dropdown, `sheets_upsert_job.py`, or
`sheets_set_status.py`).

Why this exists
---------------
`sheets_set_status.py` sets the row fill *imperatively* — it only recolours when
that one tool runs. Change Status any other way (edit the dropdown by hand, or let
the upsert write a row) and the colour goes stale. The tab already carried a set of
status colour rules, but two gaps meant it didn't hold up:
  1. **No `Closed` rule** (and no `New` rule) — so a role flipped to `Closed` matched
     nothing and kept its old colour instead of going grey. This was the reported bug.
  2. The rules' ranges were **hard-capped at row 316**, so rows past that (the tracker
     grows) fell out of every rule and lost their colour.

This tool is the authoritative source for the whole status→fill palette. It clears
the tab's existing status rules and re-writes the full canonical set with
**open-ended** ranges (row 2 → end of sheet), so every current and future row is
covered. Idempotent: re-running reproduces the same set exactly. The Dashboard is on
its own tab and is untouched.

Palette (RGB 0-1) — mirrors the colours already in use on the sheet, plus the two
that were missing (memory `tracker-color-convention`):
    New        white          Interested lavender      Applied   yellow
    Interview  light green    Offer      green          Rejected  red
    Ghosted    light grey     Withdrawn  grey           Closed    grey

Usage:
    python tools/tracker/set_status_formatting.py --dry-run
    python tools/tracker/set_status_formatting.py

Env: GOOGLE_APPLICATION_CREDENTIALS, JOB_TRACKER_SHEET_ID (or --sheet-id).
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _sheets import (COLUMNS, DEFAULT_TAB, _col_letter, _sheet_gid,  # noqa: E402
                     get_sheets_service)


def _rgb(r, g, b):
    return {"red": r, "green": g, "blue": b}


# Status text (exact cell casing) -> row fill. Authoritative for the sheet's
# conditional formatting. Order is irrelevant (statuses are mutually exclusive).
STATUS_FILLS = [
    ("New",        _rgb(1, 1, 1)),           # white  (also auto-resets a re-opened row)
    ("Interested", _rgb(0.95, 0.95, 0.97)),  # lavender
    ("Applied",    _rgb(1, 0.9, 0.6)),        # yellow
    ("Interview",  _rgb(0.84, 0.92, 0.8)),    # light green
    ("Offer",      _rgb(0.65, 0.84, 0.58)),   # green
    ("Rejected",   _rgb(0.96, 0.8, 0.8)),     # red
    ("Ghosted",    _rgb(0.9, 0.9, 0.9)),      # light grey
    ("Withdrawn",  _rgb(0.85, 0.85, 0.85)),   # grey (we pulled out, neutral)
    ("Closed",     _rgb(0.85, 0.85, 0.85)),   # grey (role closed, neutral)
]

_STATUS_COL_LETTER = _col_letter(next(i for i, (_, k) in enumerate(COLUMNS) if k == "status"))


def _existing_status_rules(svc, sheet_id: str, gid: int):
    """Return (total_rule_count, [indices of CUSTOM_FORMULA rules keyed on the Status
    column]). We only ever remove status rules — anything else on the tab is left be."""
    meta = svc.spreadsheets().get(
        spreadsheetId=sheet_id,
        fields="sheets(properties(sheetId),conditionalFormats)").execute()
    for sh in meta.get("sheets", []):
        if sh.get("properties", {}).get("sheetId") != gid:
            continue
        cfs = sh.get("conditionalFormats", [])
        idxs = []
        needle = f"=${_STATUS_COL_LETTER}"
        for i, cf in enumerate(cfs):
            cond = cf.get("booleanRule", {}).get("condition", {})
            if cond.get("type") != "CUSTOM_FORMULA":
                continue
            vals = [v.get("userEnteredValue", "") for v in cond.get("values", [])]
            if any(v.startswith(needle) for v in vals):
                idxs.append(i)
        return len(cfs), idxs
    return 0, []


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sheet-id", default=os.environ.get("JOB_TRACKER_SHEET_ID"))
    ap.add_argument("--tab", default=DEFAULT_TAB)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.sheet_id:
        print("  error: --sheet-id or $JOB_TRACKER_SHEET_ID required", file=sys.stderr)
        return 2

    svc = get_sheets_service()
    gid = _sheet_gid(svc, args.sheet_id, args.tab)
    ncols = len(COLUMNS)
    total, status_idxs = _existing_status_rules(svc, args.sheet_id, gid)

    # Whole rows from row 2 down. Omit endRowIndex so the rule covers every future row.
    data_range = {"sheetId": gid, "startRowIndex": 1,
                  "startColumnIndex": 0, "endColumnIndex": ncols}

    print(f"  tab '{args.tab}' (gid {gid}): {total} rule(s) present, "
          f"{len(status_idxs)} are status rules -> replacing with {len(STATUS_FILLS)}")
    for text, _ in STATUS_FILLS:
        print(f"    =${_STATUS_COL_LETTER}2=\"{text}\"")

    if args.dry_run:
        print("  dry-run: nothing written.")
        return 0

    requests = []
    # Remove only the existing status rules, highest index first so indices stay valid.
    for i in sorted(status_idxs, reverse=True):
        requests.append({"deleteConditionalFormatRule": {"sheetId": gid, "index": i}})
    # Re-add the full canonical set with open-ended ranges.
    for text, fill in STATUS_FILLS:
        requests.append({"addConditionalFormatRule": {"index": 0, "rule": {
            "ranges": [data_range],
            "booleanRule": {
                "condition": {"type": "CUSTOM_FORMULA", "values": [
                    {"userEnteredValue": f'=${_STATUS_COL_LETTER}2="{text}"'}]},
                "format": {"backgroundColor": fill},
            }}}})

    svc.spreadsheets().batchUpdate(
        spreadsheetId=args.sheet_id, body={"requests": requests}).execute()
    print(f"  wrote: {len(STATUS_FILLS)} status colour rule(s) installed on '{args.tab}'.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
