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
from _sheets import (COLUMNS, DEFAULT_TAB, _col_letter,  # noqa: E402
                     get_sheets_service, read_existing_links)

_KEYS = {key for _, key in COLUMNS}
_COL = {key: i for i, (_, key) in enumerate(COLUMNS)}


def _find_row(svc, sid, tab, *, link, row, company, position) -> int:
    if row:
        return row
    if link:
        r = read_existing_links(svc, sid, tab).get(link.strip())
        if not r:
            raise SystemExit(f"  error: link not found in {tab}: {link}")
        return r
    rng = f"{tab}!A2:{_col_letter(_COL['link'])}"
    rows = svc.spreadsheets().values().get(spreadsheetId=sid, range=rng).execute().get("values", [])
    def norm(s): return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()
    hits = []
    for i, r in enumerate(rows, start=2):
        comp = r[_COL["company"]] if len(r) > _COL["company"] else ""
        pos = r[_COL["position"]] if len(r) > _COL["position"] else ""
        if company.lower() in comp.lower() and (not position or norm(position) in norm(pos)):
            hits.append(i)
    if not hits:
        raise SystemExit(f"  error: no row matches company={company!r}")
    if len(hits) > 1:
        raise SystemExit(f"  error: {len(hits)} rows match (rows {hits}); use --row or --link")
    return hits[0]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--link")
    ap.add_argument("--row", type=int)
    ap.add_argument("--company")
    ap.add_argument("--position")
    ap.add_argument("--sheet-id", default=os.environ.get("JOB_TRACKER_SHEET_ID"))
    ap.add_argument("--tab", default=DEFAULT_TAB)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("pairs", nargs="+", help="FIELD=VALUE (keys = COLUMNS keys)")
    args = ap.parse_args()

    if not (args.link or args.row or args.company):
        print("  error: pass --link, --row, or --company", file=sys.stderr)
        return 2
    if not args.sheet_id:
        print("  error: --sheet-id or $JOB_TRACKER_SHEET_ID required", file=sys.stderr)
        return 2

    updates = {}
    for p in args.pairs:
        if "=" not in p:
            print(f"  error: bad pair {p!r}, expected FIELD=VALUE", file=sys.stderr)
            return 2
        k, v = p.split("=", 1)
        k = k.strip()
        if k not in _KEYS:
            print(f"  error: unknown field {k!r}. Valid: {sorted(_KEYS)}", file=sys.stderr)
            return 2
        updates[k] = v

    svc = get_sheets_service()
    row = _find_row(svc, args.sheet_id, args.tab, link=args.link, row=args.row,
                    company=args.company, position=args.position)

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
    sys.exit(main())
