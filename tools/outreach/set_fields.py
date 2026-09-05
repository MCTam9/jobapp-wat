"""Patch cells on an Outreach row, and log a send or a follow-up correctly.

The generic "change something about this conversation" operation. Match the row
by --company (anchored, so "SOM" cannot land on "Thomson") or --row, then pass
FIELD=VALUE pairs using the OUTREACH_COLUMNS keys.

    python tools/outreach/set_fields.py --company Crossworks status=Replied
    python tools/outreach/set_fields.py --company "Fairhaven Studio" email=studio@fairhaven.example.com
    python tools/outreach/set_fields.py --company Crossworks --sent
    python tools/outreach/set_fields.py --company Crossworks --followup-sent

--sent and --followup-sent exist because the cadence is the part a human gets
wrong. Setting `status=Sent` by hand and forgetting `next_followup` produces a
row that looks handled and is actually dropped, which is the single most common
way a warm lead dies. --sent stamps today AND schedules the nudge in one motion;
--followup-sent advances the count, re-schedules, and closes the row to `Cold`
when the two-nudge cadence is spent. Both read config/outreach.yaml.

Env: GOOGLE_APPLICATION_CREDENTIALS, JOB_TRACKER_SHEET_ID (or --sheet-id).
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _cli import EXIT_OK, EXIT_REFUSED, EXIT_USAGE, die, run  # noqa: E402
from _sheets import _col_letter, get_sheets_service, resolve_sheet_id  # noqa: E402
from _outreach import (OUTREACH_COLUMNS, OUTREACH_KEYS,  # noqa: E402
                       add_outreach_args, cadence, find_outreach_row,
                       load_config, next_followup_date, read_outreach_rows,
                       validate_field)

_COL = {key: i for i, (_, key) in enumerate(OUTREACH_COLUMNS)}


def _today(arg: str | None) -> date:
    if not arg:
        return date.today()
    try:
        return date.fromisoformat(arg)
    except ValueError:
        die(f"--as-of must be YYYY-MM-DD, got {arg!r}", EXIT_USAGE)


def plan_send(today: date, config: dict) -> dict:
    """Cells to write when an email has just gone out."""
    nxt = next_followup_date(today, 0, config)
    return {"status": "Sent", "last_contact": today.isoformat(),
            "next_followup": nxt or "", "followups": "0"}


def plan_followup(today: date, done: int, config: dict) -> dict:
    """Cells to write when a NUDGE has just gone out.

    When the cadence is spent the row goes to `Cold` with no next date, so it
    leaves the worklist by construction rather than by anyone deciding to stop.
    """
    now_done = done + 1
    nxt = next_followup_date(today, now_done, config)
    cells = {"last_contact": today.isoformat(), "followups": str(now_done),
             "next_followup": nxt or ""}
    if nxt is None:
        cells["status"] = "Cold"
    return cells


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--company")
    ap.add_argument("--row", type=int)
    ap.add_argument("--sent", action="store_true",
                    help="log that the first email went out today (status, date, "
                         "and the scheduled follow-up, together)")
    ap.add_argument("--followup-sent", action="store_true",
                    help="log that a nudge went out today; closes to Cold when the "
                         "cadence is spent")
    ap.add_argument("--as-of", help="treat this YYYY-MM-DD as today")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true",
                    help="skip value validation (status/date/email shape)")
    add_outreach_args(ap)
    ap.add_argument("pairs", nargs="*", help="FIELD=VALUE (keys = OUTREACH_COLUMNS keys)")
    args = ap.parse_args()

    if not (args.company or args.row):
        die("pass --company or --row", EXIT_USAGE)
    if args.sent and args.followup_sent:
        die("--sent and --followup-sent are different events; pass one", EXIT_USAGE)
    if not (args.pairs or args.sent or args.followup_sent):
        die("nothing to change: pass FIELD=VALUE pairs, --sent, or --followup-sent",
            EXIT_USAGE)

    updates: dict[str, str] = {}
    for p in args.pairs:
        if "=" not in p:
            die(f"bad pair {p!r}, expected FIELD=VALUE", EXIT_USAGE)
        k, v = p.split("=", 1)
        k = k.strip()
        if k not in OUTREACH_KEYS:
            die(f"unknown field {k!r}. Valid: {', '.join(OUTREACH_KEYS)}", EXIT_USAGE)
        if not args.force:
            err = validate_field(k, v)
            if err:
                die(f"{k}={v!r}: {err}", EXIT_REFUSED,
                    fix="correct the value, or pass --force if you truly mean it")
        updates[k] = v

    args.sheet_id = resolve_sheet_id(args.sheet_id)
    svc = get_sheets_service()
    rows = read_outreach_rows(svc, args.sheet_id, args.tab)
    row = find_outreach_row(rows, company=args.company, row=args.row)

    if args.sent or args.followup_sent:
        today, config = _today(args.as_of), load_config()
        if args.sent:
            auto = plan_send(today, config)
        else:
            done = int(str(row.get("followups") or "0").strip() or 0)
            if done >= int(cadence(config)["max_followups"]):
                die(f"{row.get('company')} has already had {done} follow-up(s); the "
                    f"cadence is spent", EXIT_REFUSED,
                    fix="set status=Cold and re-approach later with something new, "
                        "or pass the fields explicitly if this is a reply thread")
            auto = plan_followup(today, done, config)
        # Explicit pairs win: the caller who typed a date meant that date.
        updates = {**auto, **updates}

    data = [{"range": f"{args.tab}!{_col_letter(_COL[k])}{row['_row']}",
             "values": [[v]]} for k, v in updates.items()]
    print(f"  row {row['_row']} ({row.get('company')}): "
          + ", ".join(f"{k} -> {v!r}" for k, v in updates.items()))
    if args.dry_run:
        print("  dry-run: nothing written.")
        return EXIT_OK
    svc.spreadsheets().values().batchUpdate(
        spreadsheetId=args.sheet_id,
        body={"valueInputOption": "USER_ENTERED", "data": data}).execute()
    print(f"  wrote: {len(data)} cell(s).")
    return EXIT_OK


if __name__ == "__main__":
    run(main)
