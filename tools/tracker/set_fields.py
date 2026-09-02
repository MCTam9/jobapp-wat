"""Set arbitrary Tracker v2 column values on an existing row, non-destructively.

The generic "patch a few cells" operation (location, salary, sector, deadline,
notes corrections) without rewriting the whole row or disturbing colour/status.
Match the row by --link (preferred), --company [+ --position], or --row (1-based,
and then --expect-company is REQUIRED: row numbers shift when new jobs insert at
the top, and a stale one writes to the wrong company silently).
Pass one or more FIELD=VALUE pairs using the COLUMNS keys (company, position,
sector, status, source, location, city, salary, applied, last_contact,
next_followup, posted, deadline, match_score, cv_version, cover_letter, link,
notes). Only the named cells are written.

    python tools/tracker/set_fields.py --row 12 --expect-company Amazon location="Aldgate Tower, 2 Leman Street, London E1 8FA"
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
from _cli import EXIT_REFUSED, EXIT_USAGE, die, run  # noqa: E402
from _sheets import (resolve_sheet_id,  # noqa: E402
                     COLUMNS, CV_ARTIFACT_RE, DEFAULT_TAB, _col_letter, find_row,
                     get_sheets_service, read_existing_rows)

_KEYS = {key for _, key in COLUMNS}
_COL = {key: i for i, (_, key) in enumerate(COLUMNS)}
_REPO = Path(__file__).resolve().parents[2]

CANONICAL_STATUSES = {"New", "Interested", "Applied", "Interview", "Offer",
                      "Rejected", "Withdrawn", "Closed", "Ghosted"}
SECTOR_CODES = {"A", "D", "I", "A/D", "D/I", "A/C", "A/P", "Engineer", "Tech",
                "Contractor", "Civil Service", "Nursery School"}


def _artifact(v: str) -> str | None:
    if not CV_ARTIFACT_RE.match(v):
        return ("must be output/pending/<Package>/<file>.pdf or "
                "output/sent/<Package>/<file>.pdf")
    if not (_REPO / v).is_file():
        return f"no such file: {v}"
    return None


def _validate(key: str, v: str) -> str | None:
    """Return an error string, or None if the value is acceptable.

    This tool patches one cell with no checks at all beyond the column NAME
    being real, which made it the path of least resistance for an agent and the
    route by which every malformed cv_version reached the live tracker.
    """
    v = v.strip()
    if not v:
        return None                                   # blanking a cell is legitimate
    if key == "status" and v not in CANONICAL_STATUSES:
        return f"not a canonical status. One of: {', '.join(sorted(CANONICAL_STATUSES))}"
    if key == "sector" and v not in SECTOR_CODES:
        return f"not a sector code. One of: {', '.join(sorted(SECTOR_CODES))}"
    if key in ("cv_version", "cover_letter"):
        return _artifact(v)
    if key == "match_score":
        if not v.isdigit() or not 0 <= int(v) <= 100:
            return "must be an integer 0-100"
    if key in ("applied", "last_contact", "next_followup", "posted", "deadline"):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4}", v):
            return "must be a date (YYYY-MM-DD or DD/MM/YYYY)"
    if key == "link" and not v.startswith(("http://", "https://")):
        return "must be a URL"
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--link")
    ap.add_argument("--row", type=int)
    ap.add_argument("--expect-company", default=None,
                    help="required with --row: the row's Company as the sheet reads "
                         "it NOW. Row numbers shift when jobs insert at the top")
    ap.add_argument("--company")
    ap.add_argument("--position")
    ap.add_argument("--sheet-id", default=None)
    ap.add_argument("--tab", default=DEFAULT_TAB)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true",
                    help="skip value validation (status/sector/date/score/artifact "
                         "path shape). Use when the tracker legitimately needs a "
                         "value outside the canonical set")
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
        if not args.force:
            err = _validate(k, v)
            if err:
                die(f"{k}={v!r}: {err}", EXIT_REFUSED,
                    fix="correct the value, or pass --force if you truly mean it")
        updates[k] = v

    svc = get_sheets_service()
    target = find_row(read_existing_rows(svc, args.sheet_id, args.tab),
                      link=args.link, row=args.row, expect_company=args.expect_company,
                      company=args.company, position=args.position)
    row = target["_row"]

    data = [{"range": f"{args.tab}!{_col_letter(_COL[k])}{row}", "values": [[v]]}
            for k, v in updates.items()]
    # Echo WHO is being written to, not just where. The row number alone reads as
    # correct even when the sheet has shifted underneath it.
    print(f"  row {row} ({target.get('company')} | {target.get('position')}): "
          + ", ".join(f"{k} -> {v!r}" for k, v in updates.items()))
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
