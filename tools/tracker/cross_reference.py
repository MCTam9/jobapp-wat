"""Cross-reference scraped jobs against the tracker BEFORE presenting/upserting.

Standing rule: never surface a scraped batch without first checking what the
user has already applied to / already has in the tracker. A firm
applied to via LinkedIn won't share a link with the same firm found on Dezeen, so
link-dedup (sheets_upsert_job.py) is not enough — this tool also matches by
normalised COMPANY name and reports the existing Status (Applied / Interview /
Rejected / Interested / New).

Output buckets each scraped job as:
  - applied   : company already has an active/applied row (Applied/Interview/Offer)
  - closed    : company present but Rejected
  - in_tracker: company present as Interested/New (logged, not yet applied)
  - new       : not in the tracker at all
Writes the `new` (and optionally `in_tracker`) jobs to --output for downstream
match/score/upsert. Multi-role firms: company match is a heads-up, not proof the
*same role* was applied to — verify per-role before discarding.

    python tools/tracker/cross_reference.py --input .tmp/dezeen_filtered.json \
        --output .tmp/dezeen_new.json
    python tools/tracker/cross_reference.py --input f.json --json   # machine-readable

Env: GOOGLE_APPLICATION_CREDENTIALS, JOB_TRACKER_SHEET_ID (or --sheet-id).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _sheets import (DEFAULT_TAB, get_sheets_service,  # noqa: E402
                     read_existing_rows)

# Status → bucket. Anything not listed (incl. blank/New) falls to "in_tracker".
_APPLIED = {"applied", "interview", "interviewing", "offer", "phone screen",
            "screening", "assessment", "final"}
_CLOSED = {"rejected", "declined", "withdrawn", "closed", "unsuccessful", "no"}

# Noise stripped before comparing company names.
_SUFFIXES = {"ltd", "limited", "llp", "plc", "inc", "uk", "group", "studio",
             "studios", "architects", "architecture", "architectural", "design",
             "designs", "associates", "partners", "partnership", "consulting",
             "consultants", "international", "and", "the", "co"}


def normalise_company(name: str) -> str:
    """Lowercase, drop punctuation + boilerplate words, collapse spaces. So
    'Rogers Stirk Harbour + Partners' and 'RSHP' won't match (acronyms are hard),
    but 'Foster + Partners' == 'Foster Partners' == 'Foster and Partners'."""
    s = (name or "").lower()
    s = s.replace("&", " and ").replace("+", " and ")
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    tokens = [t for t in s.split() if t and t not in _SUFFIXES]
    return " ".join(tokens)


def _company_match(scraped: str, index: dict[str, list[dict]]) -> list[dict]:
    key = normalise_company(scraped)
    if not key:
        return []
    if key in index:
        return index[key]
    # token-subset match for short distinctive names (e.g. 'benoy' in 'benoy')
    hits = []
    kset = set(key.split())
    for ekey, rows in index.items():
        eset = set(ekey.split())
        if kset and eset and (kset <= eset or eset <= kset):
            hits.extend(rows)
    return hits


def cross_reference(jobs: list[dict], tracker_rows: list[dict]) -> dict:
    by_link = {(r.get("link") or "").strip(): r for r in tracker_rows if r.get("link")}
    by_company: dict[str, list[dict]] = {}
    for r in tracker_rows:
        by_company.setdefault(normalise_company(r.get("company", "")), []).append(r)

    buckets = {"applied": [], "closed": [], "in_tracker": [], "new": []}
    for j in jobs:
        link = (j.get("link") or "").strip()
        matches = []
        if link and link in by_link:
            matches = [by_link[link]]
        if not matches:
            matches = _company_match(j.get("company", ""), by_company)

        if not matches:
            buckets["new"].append(j)
            continue
        statuses = {(m.get("status") or "").strip().lower() for m in matches}
        annotated = dict(j)
        annotated["_tracker"] = [
            {"company": m.get("company"), "position": m.get("position"),
             "status": m.get("status") or "(blank)",
             "applied": m.get("applied") or "", "link": m.get("link") or ""}
            for m in matches]
        if statuses & _APPLIED:
            buckets["applied"].append(annotated)
        elif statuses and statuses <= _CLOSED:
            buckets["closed"].append(annotated)
        else:
            buckets["in_tracker"].append(annotated)
    return buckets


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--input", type=Path, required=True, help="scraped jobs JSON")
    ap.add_argument("--output", type=Path,
                    help="write the 'new' jobs here (for match/score/upsert)")
    ap.add_argument("--include-in-tracker", action="store_true",
                    help="also include 'in_tracker' (Interested/New) jobs in --output")
    ap.add_argument("--sheet-id", default=os.environ.get("JOB_TRACKER_SHEET_ID"))
    ap.add_argument("--tab", default=DEFAULT_TAB)
    ap.add_argument("--json", action="store_true", help="print buckets as JSON")
    args = ap.parse_args()

    if not args.sheet_id:
        print("  error: --sheet-id or $JOB_TRACKER_SHEET_ID is required", file=sys.stderr)
        return 2

    data = json.loads(args.input.read_text(encoding="utf-8"))
    jobs = data.get("jobs", data) if isinstance(data, dict) else data

    service = get_sheets_service()
    tracker_rows = read_existing_rows(service, args.sheet_id, args.tab)
    buckets = cross_reference(jobs, tracker_rows)

    if args.json:
        print(json.dumps(buckets, indent=2))
    else:
        print("cross_reference — vs tracker")
        print("=" * 44)
        print(f"  scraped: {len(jobs)} | tracker rows: {len(tracker_rows)}")
        for name, label in [("applied", "ALREADY APPLIED / active"),
                            ("closed", "CLOSED (rejected)"),
                            ("in_tracker", "in tracker (interested/new)"),
                            ("new", "NEW — not in tracker")]:
            b = buckets[name]
            print(f"\n  {label}: {len(b)}")
            for j in b:
                tag = ""
                if j.get("_tracker"):
                    tag = "  <- " + "; ".join(
                        f"{m['company']} [{m['status']}]" for m in j["_tracker"][:2])
                print(f"    - {j.get('position')} — {j.get('company')}{tag}")

    if args.output:
        out = list(buckets["new"])
        if args.include_in_tracker:
            out += buckets["in_tracker"]
        for j in out:
            j.pop("_tracker", None)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps({"jobs": out}, indent=2), encoding="utf-8")
        print(f"\n  wrote {len(out)} job(s) to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
