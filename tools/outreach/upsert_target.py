"""Write outreach targets onto the Outreach tab, deduped by firm.

Creates the tab and its header on first run, so there is no manual setup step to
forget. Dedup is by NORMALISED COMPANY, not by row order or by email address: a
firm reached twice is one relationship. Re-running is therefore safe and is the
normal way to enrich (add an email you found later, correct a website) without
disturbing the status of a conversation already in flight.

    python tools/outreach/upsert_target.py --input .tmp/outreach_enriched.json
    python tools/outreach/upsert_target.py --company "Fairhaven Studio" --website https://fairhaven.example.com --sector A
    python tools/outreach/upsert_target.py --input .tmp/outreach_targets.json --dry-run

Patch semantics: only the fields a target carries are written, and Status is
never restated on an existing row. Enriching a `Sent` row with a phone number
must not walk it back to `Identified`.

Env: GOOGLE_APPLICATION_CREDENTIALS, JOB_TRACKER_SHEET_ID (or --sheet-id).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _cli import EXIT_OK, EXIT_REFUSED, die, run  # noqa: E402
from _sheets import (execute_sheet_writes, get_sheets_service,  # noqa: E402
                     resolve_sheet_id)
from _outreach import (add_outreach_args, build_header,  # noqa: E402
                       ensure_outreach_tab, load_targets, outreach_key,
                       plan_outreach_writes, read_outreach_rows, validate_field)

_FIELDS = ("company", "sector", "website", "email", "contact", "status",
           "last_contact", "next_followup", "followups", "draft_id", "source",
           "notes", "tracker_link")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--input", help="JSON list of targets (or {\"targets\": [...]})")
    ap.add_argument("--company", help="add a single target inline instead of --input")
    ap.add_argument("--website")
    ap.add_argument("--email")
    ap.add_argument("--contact")
    ap.add_argument("--sector")
    ap.add_argument("--tracker-link",
                    help="the Tracker v2 row's job link, once this firm has a real "
                         "application (the warm path); joins the two tabs")
    ap.add_argument("--source", default="manual",
                    help="where this target came from (config / letters / tracker / manual)")
    ap.add_argument("--notes")
    ap.add_argument("--status", default="Identified")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--migrate-header", action="store_true",
                    help="create the tab if absent and extend its header to match "
                         "OUTREACH_COLUMNS; writes no target rows")
    add_outreach_args(ap)
    args = ap.parse_args()

    if args.migrate_header:
        # The tab and its header only: no target is read or written. This is
        # how an existing tab picks up a column appended to OUTREACH_COLUMNS
        # (ensure_header extends a strict-prefix header in place and still
        # refuses any other drift).
        args.sheet_id = resolve_sheet_id(args.sheet_id)
        svc = get_sheets_service()
        created = ensure_outreach_tab(svc, args.sheet_id, args.tab)
        print(f"  {'created' if created else 'reconciled'} tab {args.tab!r}: "
              f"header is {build_header()}")
        return EXIT_OK

    if bool(args.input) == bool(args.company):
        die("pass either --input <file> or --company <name>", EXIT_REFUSED)

    if args.input:
        targets = load_targets(args.input)
    else:
        targets = [{k: v for k, v in (
            ("company", args.company), ("website", args.website),
            ("email", args.email), ("contact", args.contact),
            ("sector", args.sector), ("source", args.source),
            ("notes", args.notes), ("status", args.status),
            ("tracker_link", args.tracker_link)) if v}]

    # Validate BEFORE touching the network: a bad status in target 40 of 50
    # should not leave 39 rows written and the batch half-applied.
    problems = []
    for t in targets:
        for key in _FIELDS:
            if key in t:
                err = validate_field(key, t[key])
                if err:
                    problems.append(f"{t.get('company')}: {key}={t[key]!r}: {err}")
    if problems:
        die("invalid target fields:\n    " + "\n    ".join(problems[:10]), EXIT_REFUSED)

    args.sheet_id = resolve_sheet_id(args.sheet_id)
    svc = get_sheets_service()

    if args.dry_run:
        existing = read_outreach_rows(svc, args.sheet_id, args.tab)
    else:
        if ensure_outreach_tab(svc, args.sheet_id, args.tab):
            print(f"  created tab {args.tab!r} with its header.")
        existing = read_outreach_rows(svc, args.sheet_id, args.tab)

    plan = plan_outreach_writes(targets, existing, default_status=args.status)
    known = {outreach_key(r.get("company")) for r in existing}
    fresh = [t for t in targets if outreach_key(t.get("company")) not in known]

    print(f"  {len(targets)} target(s): {len(plan['appends'])} new, "
          f"{len(plan['updates'])} existing to patch.")
    for t in fresh[:20]:
        print(f"    + {t.get('company')}  {t.get('email') or '(no email yet)'}")
    if len(fresh) > 20:
        print(f"    ... and {len(fresh) - 20} more")

    if args.dry_run:
        print("  dry-run: nothing written.")
        return EXIT_OK

    result = execute_sheet_writes(svc, args.sheet_id, args.tab, plan, prepend=False)
    print(f"  wrote: {result['appended']} appended, {result['updated']} updated.")
    return EXIT_OK


if __name__ == "__main__":
    run(main)
