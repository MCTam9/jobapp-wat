"""Check whether tracker listings are still live, and close the dead ones.

The recurring "has this role gone?" sweep, made deterministic. Fetches each
row's Link through the shared browser (residential proxy — LinkedIn/Indeed block
datacenter IPs) and classifies the page:

    live     the JD is still on the page and no closed-marker is present
    closed   the board says the posting is gone ("no longer accepting
             applications", "this job is no longer available", 404/410, an
             expired-job redirect)
    blocked  a Cloudflare managed challenge never cleared — UNKNOWN, not dead
    error    navigation failed — UNKNOWN, not dead

Read-only by default: it prints the verdicts and writes JSON. `--apply` then
sets Status=Closed (grey fill, per the row-colour convention) and stamps the
Notes cell with the check date, for `closed` rows ONLY. `blocked` and `error`
are never written — an anti-bot wall is not evidence a role is dead, and the one
thing this tool must never do is bury a live application under a proxy failure.

    python tools/tracker/check_listings.py                       # New,Interested
    python tools/tracker/check_listings.py --status Applied --output .tmp/live.json
    python tools/tracker/check_listings.py --row 40,42,44
    python tools/tracker/check_listings.py --apply

Env: GOOGLE_APPLICATION_CREDENTIALS, JOB_TRACKER_SHEET_ID (or --sheet-id),
JOBAPP_BROWSER_DRIVER=proxy + JOBAPP_PROXY.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _browser import goto_resilient, open_browser, polite_delay, settle  # noqa: E402
from _cli import EXIT_USAGE, die, run  # noqa: E402
from _sheets import (COLUMNS, DEFAULT_TAB, STATUS_FILLS, _col_letter,  # noqa: E402
                     _sheet_gid, get_sheets_service, read_existing_rows,
                     resolve_sheet_id)

_COL = {key: i for i, (_, key) in enumerate(COLUMNS)}

# Phrases a board shows once a posting is gone. Matched against the page's
# VISIBLE TEXT, lower-cased. Kept deliberately literal: a loose pattern like
# "closed" would fire on "closing date", and "no longer" alone appears in plenty
# of live JD bodies ("we no longer use ...").
CLOSED_MARKERS = (
    "no longer accepting applications",
    "this job is no longer available",
    "no longer available",
    "this job has expired",
    "job has expired",
    "this position has been filled",
    "position has been filled",
    "vacancy has closed",
    "applications are closed",
    "this listing has closed",
    "we are no longer accepting applications",
    "job posting has been removed",
    "sorry, this job is not available",
    "the job you are looking for is no longer",
    "this job ad has been removed",
    "no longer posted",
)

# A "gone" page often has no JD at all. Some boards keep the JD visible and only
# swap the apply button, so text markers win; this is the secondary signal.
_NOT_FOUND_TITLE = re.compile(
    r"page not found|404|not found|expired|no longer", re.I)

# LinkedIn redirects a dead job view to the search page; Indeed to its home/404.
_DEAD_REDIRECTS = (
    "linkedin.com/jobs/search",
    "linkedin.com/jobs/collections",
    "indeed.com/jobs?",
    "/job-not-found",
    "/jobs/expired",
)

# The JD containers job_scrape_listing.py knows about — a live listing has one
# with real text in it. Kept in sync with that tool's ladder, deliberately by
# import so the two cannot drift.
try:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scraping"))
    from job_scrape_listing import extract_description  # noqa: E402
except Exception:  # pragma: no cover - the scraper is always present in-repo
    extract_description = None


def classify(html: str, url: str, final_url: str, title: str) -> tuple[str, str]:
    """Return (verdict, evidence) for one fetched listing page.

    Text markers are checked FIRST and win outright: a board that leaves the JD
    up but prints "no longer accepting applications" is closed, and a JD-length
    check alone would call it live."""
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).lower()

    for marker in CLOSED_MARKERS:
        if marker in text:
            return "closed", f"page says {marker!r}"

    low_final = (final_url or "").lower()
    if low_final and low_final.rstrip("/") != (url or "").lower().rstrip("/"):
        for dead in _DEAD_REDIRECTS:
            if dead in low_final:
                return "closed", f"redirected to {final_url[:70]}"

    if title and _NOT_FOUND_TITLE.search(title):
        return "closed", f"page title {title[:60]!r}"

    desc = ""
    if extract_description is not None:
        try:
            desc = (extract_description(html) or {}).get("description", "")
        except Exception:
            desc = ""
    if len(desc) >= 400:
        return "live", f"{len(desc)} chars of JD"
    # Short-or-absent JD with no closed marker: real, but we cannot prove it
    # either way (a login wall looks identical). UNKNOWN, never closed.
    return "unknown", f"only {len(desc)} chars of JD, no closed marker"


def check_rows(rows: list[dict]) -> list[dict]:
    """Fetch every row's link in ONE shared session and classify it."""
    out: list[dict] = []
    with open_browser() as page:
        for i, r in enumerate(rows, 1):
            url = (r.get("link") or "").strip()
            label = (f"[{i}/{len(rows)}] row {r['_row']:>3} "
                     f"{(r.get('company') or '?')[:22]:<22} "
                     f"{(r.get('position') or '?')[:30]:<30}")
            res = dict(r)
            try:
                cleared = goto_resilient(page, url, wait_until="domcontentloaded",
                                         timeout=60_000)
                settle(page, min_s=1.0, max_s=2.0)
                if not cleared:
                    res["verdict"], res["evidence"] = "blocked", "cloudflare challenge"
                else:
                    try:
                        title = page.title() or ""
                    except Exception:
                        title = ""
                    res["verdict"], res["evidence"] = classify(
                        page.content(), url, page.url, title)
            except Exception as e:
                res["verdict"] = "error"
                res["evidence"] = str(e).splitlines()[0][:120]
            print(f"  {label} -> {res['verdict']:<7} ({res['evidence']})", flush=True)
            out.append(res)
            if i < len(rows):
                polite_delay()
    return out


def apply_closed(svc, sheet_id: str, tab: str, closed: list[dict],
                 checked_on: str, dry_run: bool) -> int:
    """Set Status=Closed + grey fill + a dated Notes stamp on each closed row."""
    grey = STATUS_FILLS.get("Closed")
    data, fmt = [], []
    gid = _sheet_gid(svc, sheet_id, tab) if grey else None
    stamp = f"Posting expired / no longer accepting applications (checked {checked_on})."
    for r in closed:
        row = r["_row"]
        notes = (r.get("notes") or "").strip()
        merged = stamp if not notes else f"{stamp} {notes}"
        data.append({"range": f"{tab}!{_col_letter(_COL['status'])}{row}",
                     "values": [["Closed"]]})
        data.append({"range": f"{tab}!{_col_letter(_COL['notes'])}{row}",
                     "values": [[merged]]})
        if grey:
            fmt.append({"repeatCell": {
                "range": {"sheetId": gid, "startRowIndex": row - 1, "endRowIndex": row,
                          "startColumnIndex": 0, "endColumnIndex": len(COLUMNS)},
                "cell": {"userEnteredFormat": {"backgroundColor": grey}},
                "fields": "userEnteredFormat.backgroundColor"}})
        print(f"  row {row}: Status -> 'Closed', grey, notes stamped")
    if dry_run:
        print(f"  dry-run: {len(closed)} row(s) would be written, nothing sent.")
        return 0
    if data:
        svc.spreadsheets().values().batchUpdate(
            spreadsheetId=sheet_id,
            body={"valueInputOption": "USER_ENTERED", "data": data}).execute()
    if fmt:
        svc.spreadsheets().batchUpdate(spreadsheetId=sheet_id,
                                       body={"requests": fmt}).execute()
    print(f"  wrote: {len(closed)} row(s) closed.")
    return len(closed)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--status", default="New,Interested",
                    help="comma-separated statuses to check (default: New,Interested)")
    ap.add_argument("--row", help="comma-separated 1-based tracker rows, instead of --status")
    ap.add_argument("--limit", type=int, help="check at most N rows")
    ap.add_argument("--output", type=Path, help="write the verdicts JSON here")
    ap.add_argument("--apply", action="store_true",
                    help="write Status=Closed for rows verdict'd closed")
    ap.add_argument("--dry-run", action="store_true",
                    help="with --apply, print the writes without sending them")
    ap.add_argument("--checked-on", default=date.today().isoformat(),
                    help="date stamped into Notes (default: today)")
    ap.add_argument("--sheet-id", default=None)
    ap.add_argument("--tab", default=DEFAULT_TAB)
    args = ap.parse_args()

    args.sheet_id = resolve_sheet_id(args.sheet_id)
    svc = get_sheets_service()
    rows = read_existing_rows(svc, args.sheet_id, args.tab)

    if args.row:
        try:
            want = {int(x) for x in args.row.split(",") if x.strip()}
        except ValueError:
            die("--row takes comma-separated integers", EXIT_USAGE)
        sel = [r for r in rows if r["_row"] in want]
    else:
        statuses = {s.strip().lower() for s in args.status.split(",") if s.strip()}
        sel = [r for r in rows if (r.get("status") or "").strip().lower() in statuses]

    # A row with no link cannot be checked; a prospect row with no position is a
    # research lead, not a posting, so neither belongs in a liveness sweep.
    skipped = [r for r in sel if not (r.get("link") or "").strip()
               or not (r.get("position") or "").strip()]
    sel = [r for r in sel if r not in skipped]
    if skipped:
        print(f"  skipping {len(skipped)} row(s) with no link or no position "
              f"(prospect leads, not postings)")
    if args.limit:
        sel = sel[:args.limit]
    if not sel:
        print("  no checkable rows matched.")
        return 0

    print(f"  checking {len(sel)} listing(s)…", flush=True)
    results = check_rows(sel)

    tally: dict[str, int] = {}
    for r in results:
        tally[r["verdict"]] = tally.get(r["verdict"], 0) + 1
    print("\n  " + ", ".join(f"{v}: {n}" for v, n in sorted(tally.items())))

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(results, indent=2), encoding="utf-8")
        print(f"  wrote {args.output}")

    if args.apply:
        closed = [r for r in results if r["verdict"] == "closed"]
        if not closed:
            print("  nothing to close.")
            return 0
        apply_closed(svc, args.sheet_id, args.tab, closed,
                     args.checked_on, args.dry_run)
    return 0


if __name__ == "__main__":
    run(main)
