"""Read the Outreach tab: filter it, list what is due, or audit it.

Read-only. `--due` is the one that gets used daily: it answers "who am I owed a
follow-up to today?", which is the question the whole cadence exists to make
answerable. Without it, follow-ups happen when someone remembers, which in
practice means the promising ones get chased and the rest quietly expire.

    python tools/outreach/query.py --due
    python tools/outreach/query.py --status Sent,Replied
    python tools/outreach/query.py --company Crossworks --json
    python tools/outreach/query.py --audit

--audit reports rows that will silently stall: a Sent row with no follow-up date
(dropped, and it looks handled), a Drafted row with no email address (the draft
cannot have gone anywhere), a follow-up count past the cadence, two rows for one
firm, and any status outside the vocabulary. Exit 1 when it finds anything.

Env: GOOGLE_APPLICATION_CREDENTIALS, JOB_TRACKER_SHEET_ID (or --sheet-id).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _cli import EXIT_NO, EXIT_OK, EXIT_USAGE, die, run  # noqa: E402
from _sheets import company_matches, get_sheets_service, resolve_sheet_id  # noqa: E402
from _outreach import (CLOSED_STATUSES, OPEN_STATUSES, OUTREACH_KEYS,  # noqa: E402
                       OUTREACH_STATUSES, add_outreach_args, cadence,
                       load_config, outreach_key, read_outreach_rows)


def filter_rows(rows: list[dict], *, company: str | None = None,
                status: str | None = None, source: str | None = None,
                missing: list[str] | None = None) -> list[dict]:
    """Pure: narrow the row list. Every filter is AND-ed."""
    out = rows
    if company:
        out = [r for r in out if company_matches(company, r.get("company"))]
    if status:
        wanted = {s.strip().lower() for s in status.split(",")}
        out = [r for r in out if (r.get("status") or "").strip().lower() in wanted]
    if source:
        wanted = {s.strip().lower() for s in source.split(",")}
        out = [r for r in out if (r.get("source") or "").strip().lower() in wanted]
    for key in (missing or []):
        out = [r for r in out if not str(r.get(key, "")).strip()]
    return out


def due_rows(rows: list[dict], today: date) -> list[dict]:
    """Rows whose follow-up date has arrived, oldest first. Pure.

    Only OPEN statuses qualify. A Converted or Declined row with a stale date
    left on it is finished business, and surfacing it would train the reader to
    ignore the list, which is the only real failure mode a worklist has.
    """
    out = []
    for r in rows:
        if (r.get("status") or "").strip() not in OPEN_STATUSES:
            continue
        raw = str(r.get("next_followup") or "").strip()
        if not raw:
            continue
        try:
            when = date.fromisoformat(raw)
        except ValueError:
            continue                       # shape is the audit's job, not the worklist's
        if when <= today:
            out.append(r)
    return sorted(out, key=lambda r: str(r.get("next_followup")))


# A row at or past Drafted must have an address: the draft was built from it.
_NEEDS_EMAIL = {"Drafted"} | OPEN_STATUSES


def audit(rows: list[dict], config: dict | None = None) -> list[tuple[str, str]]:
    """[(category, message)] for every row that will stall silently. Pure."""
    found: list[tuple[str, str]] = []
    max_followups = int(cadence(config)["max_followups"])

    def who(r):
        return f"row {r.get('_row')}: {r.get('company') or '?'}"

    seen: dict[str, int] = {}
    for r in rows:
        status = (r.get("status") or "").strip()
        if status and status not in OUTREACH_STATUSES:
            found.append(("status", f"{who(r)}: status {status!r} is not one of "
                                    f"{', '.join(OUTREACH_STATUSES)}"))
        if status in _NEEDS_EMAIL and not str(r.get("email") or "").strip():
            found.append(("no-email", f"{who(r)}: status {status!r} but no email address"))
        if status == "Sent":
            if not str(r.get("last_contact") or "").strip():
                found.append(("no-date", f"{who(r)}: Sent with no Last Contact date"))
            if not str(r.get("next_followup") or "").strip():
                found.append(("dropped",
                              f"{who(r)}: Sent with no Next Follow-up. This row looks "
                              f"handled and is not on any worklist."))
        n = str(r.get("followups") or "").strip()
        if n and n.isdigit() and int(n) > max_followups:
            found.append(("cadence", f"{who(r)}: {n} follow-ups, cadence allows "
                                     f"{max_followups}"))
        if status in CLOSED_STATUSES and str(r.get("next_followup") or "").strip():
            found.append(("stale-date", f"{who(r)}: {status} but still carries a "
                                        f"Next Follow-up date"))
        key = outreach_key(r.get("company"))
        if key and key in seen:
            found.append(("duplicate",
                          f"{who(r)} duplicates row {seen[key]} ({r.get('company')})"))
        elif key:
            seen[key] = r["_row"]
    return found


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--company")
    ap.add_argument("--status", help="comma-separated, e.g. Sent,Replied")
    ap.add_argument("--source")
    ap.add_argument("--missing", help="comma-separated keys that must be blank")
    ap.add_argument("--due", action="store_true",
                    help="only rows whose follow-up is due (the daily worklist)")
    ap.add_argument("--as-of", help="treat this YYYY-MM-DD as today")
    ap.add_argument("--audit", action="store_true")
    ap.add_argument("--columns", help="comma-separated keys to print")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--output", type=Path)
    add_outreach_args(ap)
    args = ap.parse_args()

    args.sheet_id = resolve_sheet_id(args.sheet_id)
    rows = read_outreach_rows(get_sheets_service(), args.sheet_id, args.tab)

    if args.audit:
        config = load_config()
        found = audit(rows, config)
        if args.json:
            print(json.dumps([{"category": c, "message": m} for c, m in found], indent=2))
        else:
            print(f"outreach audit — {len(rows)} row(s)")
            print("=" * 62)
            for c, m in found:
                print(f"  ! [{c}] {m}")
            print(f"\n  {'FAIL: ' + str(len(found)) + ' violation(s).' if found else 'clean.'}")
        return EXIT_NO if found else EXIT_OK

    if args.as_of:
        try:
            today = date.fromisoformat(args.as_of)
        except ValueError:
            die(f"--as-of must be YYYY-MM-DD, got {args.as_of!r}", EXIT_USAGE)
    else:
        today = date.today()

    out = filter_rows(rows, company=args.company, status=args.status,
                      source=args.source,
                      missing=[k.strip() for k in (args.missing or "").split(",") if k.strip()])
    if args.due:
        out = due_rows(out, today)

    keys = ([k.strip() for k in args.columns.split(",")] if args.columns
            else ["company", "status", "email", "last_contact", "next_followup", "notes"])
    unknown = [k for k in keys if k not in OUTREACH_KEYS]
    if unknown:
        die(f"unknown column(s): {', '.join(unknown)}. Valid: {', '.join(OUTREACH_KEYS)}",
            EXIT_USAGE)

    payload = [{**{k: r.get(k, "") for k in keys}, "_row": r["_row"]} for r in out]
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"  wrote {len(payload)} row(s) -> {args.output}")
    if args.json:
        print(json.dumps(payload, indent=2))
        return EXIT_OK

    label = "due for follow-up" if args.due else "row(s)"
    print(f"  {len(out)} {label}" + (f" as of {today}" if args.due else ""))
    for r in out:
        print("    " + " | ".join(f"{k}={r.get(k) or '-'}" for k in keys))
    if args.due and out:
        cap = (load_config().get("email") or {}).get("daily_send_cap")
        if cap:
            print(f"\n  daily send cap is {cap} (config/outreach.yaml). Drafts are "
                  f"free; sending in bulk from a personal address is not.")
    return EXIT_OK


if __name__ == "__main__":
    run(main)
