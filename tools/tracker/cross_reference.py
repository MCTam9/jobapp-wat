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
from _cli import run  # noqa: E402
from _jobio import load_jobs  # noqa: E402
from _sheets import (resolve_sheet_id,  # noqa: E402
                     DEFAULT_TAB, get_sheets_service,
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


# Seniority/filler tokens that shouldn't decide whether two titles are "the same
# role" ("Part II Architectural Assistant" == "Architectural Assistant (Part 2)").
_TITLE_NOISE = {"senior", "junior", "lead", "principal", "staff", "graduate",
                "i", "ii", "iii", "1", "2", "3", "the", "of", "and", "a", "an", "at"}


def normalise_title(title: str) -> set[str]:
    s = re.sub(r"[^a-z0-9\s]", " ", (title or "").lower())
    return {t for t in s.split() if t and t not in _TITLE_NOISE}


def title_relation(a: str, b: str, *, threshold: float = 0.6) -> str:
    """"same" | "different" | "unknown". Jaccard overlap on normalised tokens.

    Tri-state rather than boolean, because the two failure modes are not
    symmetric and neither boolean answer is safe for a terse title:
      - a false "different" resurfaces a role already applied to, risking a
        duplicate application;
      - a false "same" BINS a live vacancy, which is how Distyl's AI Engineer
        opening was dropped because an AI Strategist application there had been
        rejected.

    Terse tracker shorthand ("Pt2", "Comp") cannot be compared token-wise, and
    used to return True, meaning it matched ANY role at that company. It is now
    "unknown", which routes to the same_company_new_role bucket: the job still
    reaches the output WITH its tracker history attached, so nothing is dropped
    and nothing is silently merged.
    """
    A, B = normalise_title(a), normalise_title(b)
    if len(A) < 2 or len(B) < 2:
        return "unknown"
    union = len(A | B)
    if not union:
        return "unknown"
    return "same" if (len(A & B) / union) >= threshold else "different"


def titles_match(a: str, b: str, *, threshold: float = 0.6) -> bool:
    """Back-compat boolean: "unknown" counts as a match, as it used to."""
    return title_relation(a, b, threshold=threshold) in ("same", "unknown")


def _company_match(scraped: str, index: dict[str, list[dict]]) -> list[dict]:
    key = normalise_company(scraped)
    if not key:
        return []
    if key in index:
        return index[key]
    # Token-subset match for multi-word names. It requires 2+ tokens on the
    # SHORTER side: a single-token subset made "Foster" match "Foster Wheeler"
    # and "Studio" match every studio in the tracker, and a false company match
    # feeds straight into the bucketing above.
    hits = []
    kset = set(key.split())
    for ekey, rows in index.items():
        eset = set(ekey.split())
        if not (kset and eset):
            continue
        shorter = min(len(kset), len(eset))
        if shorter >= 2 and (kset <= eset or eset <= kset):
            hits.extend(rows)
    return hits


def _client_in_title(title: str, by_company: dict[str, list[dict]]) -> list[dict]:
    """Tracker rows whose COMPANY name appears inside the scraped TITLE.

    Recruiter postings hide the end client in the company field and name it only
    in the title: a recruitment agency posted a role under its own name with
    company="Jack & Jill", so company matching saw a recruiter it had never heard
    of and bucketed as NEW the exact role the client had ALREADY REJECTED (row 27,
    31/07). The user caught it by memory (2026-08-10), which is the failure mode
    the standing cross-reference rule exists to prevent.

    Conservative on purpose: whole-name boundary match, and only for tracker
    names of 4+ characters — short names ("Ki", "&Dine", "Emma") appear inside
    ordinary title words, and one false client match would bury a live role."""
    tl = " " + re.sub(r"[^a-z0-9&+]+", " ", (title or "").lower()) + " "
    hits = []
    for key, rows in by_company.items():
        if len(key) < 4:
            continue
        if f" {key} " in tl:
            hits.extend(rows)
    return hits


def cross_reference(jobs: list[dict], tracker_rows: list[dict]) -> dict:
    by_link = {(r.get("link") or "").strip(): r for r in tracker_rows if r.get("link")}
    by_company: dict[str, list[dict]] = {}
    for r in tracker_rows:
        by_company.setdefault(normalise_company(r.get("company", "")), []).append(r)

    buckets = {"applied": [], "closed": [], "in_tracker": [], "new": [],
               "same_company_new_role": []}
    for j in jobs:
        link = (j.get("link") or "").strip()
        matches = []
        by_link_hit = False
        if link and link in by_link:
            matches = [by_link[link]]
            by_link_hit = True
        if not matches:
            matches = _company_match(j.get("company", ""), by_company)
        if not matches:
            matches = _client_in_title(j.get("position", ""), by_company)

        if not matches:
            buckets["new"].append(j)
            continue

        # A COMPANY-only match says nothing about the ROLE. Dropping a genuinely
        # different vacancy because the firm rejected a different application is a
        # real miss: Distyl's "AI Engineer" was binned as closed purely because an
        # "AI Strategist" application there had been rejected (2026-07-30). The
        # workflow always warned to "verify per-role before discarding" — this makes
        # the tool do it instead of relying on discipline. Such jobs get their own
        # bucket, are INCLUDED in --output, and carry the prior history for context.
        # "unknown" (a title too terse to compare) routes here too, rather than
        # counting as a match against every role at that company.
        relations = {title_relation(j.get("position", ""), m.get("position", ""))
                     for m in matches}
        if not by_link_hit and "same" not in relations:
            annotated = dict(j)
            annotated["_tracker"] = [
                {"company": m.get("company"), "position": m.get("position"),
                 "status": m.get("status") or "(blank)",
                 "applied": m.get("applied") or "", "link": m.get("link") or ""}
                for m in matches]
            buckets["same_company_new_role"].append(annotated)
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
    ap.add_argument("--sheet-id", default=None)
    ap.add_argument("--tab", default=DEFAULT_TAB)
    ap.add_argument("--json", action="store_true", help="print buckets as JSON")
    args = ap.parse_args()

    args.sheet_id = resolve_sheet_id(args.sheet_id)

    jobs = load_jobs(args.input)   # loud loader: raises on a bad shape, mirrors aliases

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
                            ("same_company_new_role",
                             "SAME COMPANY, DIFFERENT ROLE — kept, check the history"),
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
        # same_company_new_role is a genuinely NEW vacancy, so it ships by default.
        out = list(buckets["new"]) + list(buckets["same_company_new_role"])
        if args.include_in_tracker:
            out += buckets["in_tracker"]
        # The annotation SHIPS. It used to be popped here, on the reasoning that
        # --output should match the job schema, and that deleted the single most
        # decision-relevant fact on a same_company_new_role row at exactly the
        # moment it flowed downstream. A 2026-09-12 sweep put four roles in front
        # of the user with no hint that three of those companies had already
        # rejected him and he had applied to the fourth; the history was sitting
        # in the buckets file nobody reads. The schema has no additionalProperties
        # constraint, and an underscore-prefixed key is the established way to
        # carry pipeline metadata alongside a job.
        out = [dict(j) for j in out]
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps({"jobs": out}, indent=2), encoding="utf-8")
        print(f"\n  wrote {len(out)} job(s) to {args.output}")

        # ALWAYS write the full bucket breakdown alongside it. `applied` and
        # `closed` are dropped from --output with no record, so a wrong bucketing
        # was invisible: the only evidence a live vacancy had been binned was its
        # absence. combine_jobs --dropped-output established this pattern, and
        # auditing that file is how the London location bug surfaced.
        side = args.output.with_suffix(".buckets.json")
        side.write_text(json.dumps(
            {k: v for k, v in buckets.items()}, indent=2), encoding="utf-8")
        dropped = len(buckets["applied"]) + len(buckets["closed"]) + (
            0 if args.include_in_tracker else len(buckets["in_tracker"]))
        print(f"  {dropped} job(s) NOT in --output; full breakdown in {side}")
    return 0


if __name__ == "__main__":
    run(main)
