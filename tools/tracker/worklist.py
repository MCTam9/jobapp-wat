"""Follow-up and ghosting worklist: read the tracker back, never write it.

`next_followup` exists as a tracker column and nothing read it back; 186 rows
sit Applied-and-silent with no reminder anywhere. This reports three groups,
sorted by urgency, and never touches the sheet -- `sheets_set_status.py` and
`set_fields.py` are the only tools that write.

    1. due            next_followup <= --today
    2. stale-contact   Applied more than --followup-days ago, last_contact blank
                       (suggest a follow-up)
    3. suggest-closed  Applied more than --close-days ago, still Status=Applied,
                       last_contact blank (suggest Closed; prints the exact
                       sheets_set_status.py command as a dry-run plan)

Rows whose Notes contain PRIORITY sort first within each group (see the
"dream job" convention in workflows/tailor_application.md).

    python tools/tracker/worklist.py
    python tools/tracker/worklist.py --json
    python tools/tracker/worklist.py --today 2026-09-08 --followup-days 14 --close-days 45
    python tools/tracker/worklist.py --input .tmp/fixture_rows.json --today 2026-09-08

Dates are parsed strictly against the tracker's two known formats
(YYYY-MM-DD for next_followup, DD/MM/YYYY for Applied/Last Contact). Anything
else -- blank, "TBC", a different format -- is skipped, counted, and never
crashes the run.

Env: GOOGLE_APPLICATION_CREDENTIALS, JOB_TRACKER_SHEET_ID (or --sheet-id). Not
needed with --input.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _cli import EXIT_OK, die, read_json, run  # noqa: E402
from _sheets import DEFAULT_TAB, resolve_sheet_id  # noqa: E402

DEFAULT_FOLLOWUP_DAYS = 14
DEFAULT_CLOSE_DAYS = 45


# ---------------------------------------------------------------- date parsing
# The tracker mixes two formats in the wild: next_followup is written ISO
# (2026-09-09), Applied/Last Contact are written UK (08/09/2026, from the
# sheet's own date formatting). Both are unambiguous once anchored to an exact
# pattern, so both are accepted; anything else (blank, "TBC", US MM/DD/YYYY,
# a half-typed date) is not guessed at, it is skipped and counted.
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y")


def parse_date_strict(value) -> date | None:
    """One of the tracker's two known date formats, or None.

    Pure. Never raises: the caller counts the misses instead of the run
    crashing on one row with "TBC" or a malformed date typed by hand.
    """
    s = str(value or "").strip()
    if not s:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


# -------------------------------------------------------------------- grouping
def is_priority(row: dict) -> bool:
    return "PRIORITY" in str(row.get("notes") or "")


def build_worklist(rows: list[dict], *, today: date,
                    followup_days: int = DEFAULT_FOLLOWUP_DAYS,
                    close_days: int = DEFAULT_CLOSE_DAYS) -> dict:
    """Pure: classify tracker rows into the three groups. No network, no I/O.

    Returns {"due": [...], "stale_contact": [...], "suggest_closed": [...],
    "skipped_dates": <count>}. Each row entry carries the original row plus
    `_reason` and, for suggest_closed, `_plan` (the exact CLI command).
    A row can land in more than one group: a stale silence that also crossed
    the close threshold is worth seeing in both places, not silently merged.
    """
    due: list[dict] = []
    stale_contact: list[dict] = []
    suggest_closed: list[dict] = []
    skipped = 0

    for r in rows:
        status = str(r.get("status") or "").strip()
        last_contact = str(r.get("last_contact") or "").strip()

        next_followup_raw = r.get("next_followup")
        if str(next_followup_raw or "").strip():
            nf = parse_date_strict(next_followup_raw)
            if nf is None:
                skipped += 1
            elif nf <= today:
                due.append({**r, "_reason": f"next follow-up {nf.isoformat()} has passed"})

        applied_raw = r.get("applied")
        if str(applied_raw or "").strip():
            applied = parse_date_strict(applied_raw)
            if applied is None:
                skipped += 1
            else:
                age = (today - applied).days
                if age > followup_days and not last_contact:
                    stale_contact.append({
                        **r, "_reason": f"applied {age}d ago, no contact logged"})
                if age > close_days and status == "Applied" and not last_contact:
                    plan = (
                        "python tools/tracker/sheets_set_status.py "
                        f"--link {r.get('link', '')!r} --status Closed"
                    )
                    suggest_closed.append({
                        **r,
                        "_reason": f"applied {age}d ago, still Applied, no contact",
                        "_plan": plan,
                    })

    def sort_key(row: dict):
        return (0 if is_priority(row) else 1,)

    due.sort(key=sort_key)
    stale_contact.sort(key=sort_key)
    suggest_closed.sort(key=sort_key)

    return {
        "due": due,
        "stale_contact": stale_contact,
        "suggest_closed": suggest_closed,
        "skipped_dates": skipped,
    }


# ------------------------------------------------------------------- printing
_GROUP_TITLES = {
    "due": "1. Due follow-ups (next_followup has passed)",
    "stale_contact": "2. Applied, no contact logged (suggest a follow-up)",
    "suggest_closed": "3. Applied and silent (suggest Closed -- dry-run plan)",
}


def _who(row: dict) -> str:
    row_no = row.get("_row")
    prefix = f"row {row_no}: " if row_no else ""
    star = "* " if is_priority(row) else "  "
    return f"{star}{prefix}{row.get('company') or '?'} | {row.get('position') or '?'}"


def print_table(worklist: dict) -> None:
    for key in ("due", "stale_contact", "suggest_closed"):
        group = worklist[key]
        print(f"\n{_GROUP_TITLES[key]}  ({len(group)})")
        if not group:
            print("    (none)")
            continue
        for row in group:
            print(f"    {_who(row)} -- {row['_reason']}")
            if key == "suggest_closed":
                print(f"      dry-run plan: {row['_plan']}")
    total = sum(len(worklist[k]) for k in ("due", "stale_contact", "suggest_closed"))
    print(f"\n  {total} item(s) across 3 group(s).")
    if worklist["skipped_dates"]:
        print(f"  skipped {worklist['skipped_dates']} unparseable date(s) "
              f"(expected YYYY-MM-DD).")


def to_json(worklist: dict) -> str:
    def strip(row: dict) -> dict:
        return {k: v for k, v in row.items() if not k.startswith("_")} | {
            k: v for k, v in row.items() if k in ("_row", "_reason", "_plan")}
    payload = {
        "due": [strip(r) for r in worklist["due"]],
        "stale_contact": [strip(r) for r in worklist["stale_contact"]],
        "suggest_closed": [strip(r) for r in worklist["suggest_closed"]],
        "skipped_dates": worklist["skipped_dates"],
    }
    return json.dumps(payload, indent=2)


# ---------------------------------------------------------------------- main
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--input", type=Path, default=None,
                    help="JSON file of tracker rows (query.py/_sheets shape), "
                         "instead of reading the live sheet -- for offline tests")
    ap.add_argument("--today", default=None,
                    help="YYYY-MM-DD, default: today. Pass it for deterministic runs")
    ap.add_argument("--followup-days", type=int, default=DEFAULT_FOLLOWUP_DAYS,
                    help=f"days applied with no contact before suggesting a "
                         f"follow-up (default: {DEFAULT_FOLLOWUP_DAYS})")
    ap.add_argument("--close-days", type=int, default=DEFAULT_CLOSE_DAYS,
                    help=f"days applied-and-silent before suggesting Closed "
                         f"(default: {DEFAULT_CLOSE_DAYS})")
    ap.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    ap.add_argument("--output", type=Path, default=None, help="write the JSON here")
    ap.add_argument("--sheet-id", default=None)
    ap.add_argument("--tab", default=DEFAULT_TAB)
    return ap


def main() -> int:
    args = build_parser().parse_args()

    if args.today:
        today = parse_date_strict(args.today)
        if today is None:
            die(f"--today must be YYYY-MM-DD, got {args.today!r}")
    else:
        today = date.today()

    if args.input:
        rows = read_json(args.input, "--input")
        if not isinstance(rows, list):
            die("--input must be a JSON list of tracker row objects")
    else:
        from _sheets import get_sheets_service, read_existing_rows
        args.sheet_id = resolve_sheet_id(args.sheet_id)
        rows = read_existing_rows(get_sheets_service(), args.sheet_id, args.tab)

    rows = [r for r in rows if any(str(v).strip() for k, v in r.items() if k != "_row")]

    worklist = build_worklist(rows, today=today, followup_days=args.followup_days,
                              close_days=args.close_days)

    if args.json or args.output:
        payload = to_json(worklist)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(payload, encoding="utf-8")
            print(f"  worklist -> {args.output}")
        else:
            print(payload)
    else:
        print_table(worklist)

    return EXIT_OK


if __name__ == "__main__":
    run(main)
