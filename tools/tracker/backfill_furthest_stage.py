#!/usr/bin/env python3
"""Populate the Furthest Stage column: how far each application actually got.

Status says where a row is NOW. It does not say how far it got, so a role that
interviewed and was then rejected reads as "Rejected" and the Dashboard scored
the interview rate at 2/180 while ten roles had in fact reached interview. That
made the one number the user actually wants to steer on ("what gets me through
the sift?") useless.

`Furthest Stage` is the high-water mark, derived here from three sources:

  1. STATUS           deterministic. Interview/Offer are themselves stages;
                      Rejected/Ghosted imply at least Applied (see
                      _sheets.IMPLIED_MIN_STAGE). Withdrawn/Closed imply nothing.
  2. NOTES EVIDENCE   a curated phrase list, each hit reported with the phrase
                      that matched so the inference is auditable, never silent.
  3. PACKAGE ARTIFACT an InterviewPrep / CallPrep / InterviewPresentation file
                      in the row's package is hard evidence an interview happened
                      (it is why Arcadis and Encore are recoverable at all: both
                      interviewed, neither says so in a way a status can see).

Dry-run by default; every proposed change prints with its reason. --apply also
extends the header (adds R1) the first time, since tools/_sheets.py now carries
the column and ensure_header refuses a mismatch until the sheet catches up.

    python tools/tracker/backfill_furthest_stage.py
    python tools/tracker/backfill_furthest_stage.py --apply

Env: GOOGLE_APPLICATION_CREDENTIALS, JOB_TRACKER_SHEET_ID (or --sheet-id).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _cli import EXIT_OK, run  # noqa: E402
from _sheets import (COLUMNS, DEFAULT_TAB, _col_letter, advance_stage,  # noqa: E402
                     artifact_package, build_header, get_sheets_service,
                     resolve_sheet_id)

_REPO = Path(__file__).resolve().parents[2]
_KEYS = [k for _, k in COLUMNS]
_STAGE_COL = _col_letter(_KEYS.index("furthest_stage"))

# Phrases that evidence a real conversation with the employer. Deliberately
# conservative: each must be unambiguous on its own, because a false positive
# inflates the exact number this whole change exists to make trustworthy.
INTERVIEW_EVIDENCE = [
    r"\binterview\b", r"phone screen", r"screening call", r"technical panel",
    r"\bcall w/", r"call with ", r"\bfirst stage\b", r"\bsecond stage\b",
    r"\bfinal stage\b",
]
# Unambiguously PAST. Checked before the vetoes below, because a note can both
# describe the employer's published process and record a round that happened.
STRONG_EVIDENCE = [
    r"interviewed", r"interview passed", r"phone interview", r"interview stage",
    r"post[- ]?(technical )?(panel|interview)", r"technical panel",
    r"\bcall w/", r"interview \d{1,2}[/ ]", r"phone screen \d",
]
# Checked next. Four traps live here now:
#   1. notes that mention an interview only to say one never happened;
#   2. notes that describe the employer's ADVERTISED process ("Interview process
#      3-4 rounds", "Process: screening call, then competency interview", "next
#      step is a call with...") — a future plan, not a stage reached. That one
#      inflated the count by three before these patterns were added.
#   3. the scorer's own "Trad-SWE interview risk: none" / "NO trad-SWE interview
#      signals" phrase (score_match.py), which is on nearly every scored row and
#      is a scoring dimension label, not an event.
#   4. a note calibrating THIS row's score against ANOTHER company's outcome
#      ("Salesforce interview came at 42") — evidence about a different row,
#      copied in for context, not about this one. Caught 6 false positives
#      (Validus, Prevail, Partly, AnywhereNow, Mace, Smartstream) on 2026-09-10;
#      Prevail and Partly were not even submitted yet.
NOT_INTERVIEW = [
    r"no interview", r"pre-interview rejection", r"without an interview",
    r"cv[- ]sift", r"no screener", r"before interview",
    r"interview process", r"process:", r"next step is", r"stage process",
    r"interview risk", r"interview signals?", r"interview came at",
    r"interview availability",
]
ARTIFACT_NAMES = ("interviewprep", "callprep", "interviewpresentation",
                  "interview_prep", "interviewnotes")


def notes_evidence(notes: str) -> str | None:
    """The phrase proving an interview happened, or None. Pure."""
    low = (notes or "").lower()
    for pat in STRONG_EVIDENCE:
        m = re.search(pat, low)
        if m:
            return m.group(0).strip()
    for neg in NOT_INTERVIEW:
        if re.search(neg, low):
            return None
    for pat in INTERVIEW_EVIDENCE:
        m = re.search(pat, low)
        if m:
            return m.group(0).strip()
    return None


def artifact_evidence(row: dict) -> str | None:
    """An interview-prep file in the row's package, or None."""
    for key in ("cv_version", "cover_letter"):
        parsed = artifact_package(row.get(key))
        if not parsed:
            continue
        state, name = parsed
        pkg = _REPO / "output" / state / name
        if not pkg.is_dir():
            continue
        for f in pkg.iterdir():
            if any(a in f.name.lower() for a in ARTIFACT_NAMES):
                return f.name
    return None


def propose(row: dict) -> tuple[str, str]:
    """(furthest_stage, reason) for one row. Pure apart from the disk read."""
    status = (row.get("status") or "").strip()
    stage = advance_stage(row.get("furthest_stage"), status)
    reason = f"status={status or 'blank'}"
    phrase = notes_evidence(row.get("notes") or "")
    if phrase:
        bumped = advance_stage(stage, "Interview")
        if bumped != stage:
            stage, reason = bumped, f"notes: {phrase!r}"
    if not phrase:
        art = artifact_evidence(row)
        if art:
            bumped = advance_stage(stage, "Interview")
            if bumped != stage:
                stage, reason = bumped, f"package file: {art}"
    return stage, reason


def read_raw(svc, sheet_id: str, tab: str) -> tuple[list[str], list[dict]]:
    """Rows as dicts WITHOUT ensure_header, so this runs while the sheet still
    lacks the new column (which is exactly when it is needed)."""
    last = _col_letter(len(COLUMNS) - 1)
    resp = (svc.spreadsheets().values()
            .get(spreadsheetId=sheet_id, range=f"{tab}!A1:{last}").execute())
    values = resp.get("values", [])
    header = values[0] if values else []
    rows = []
    for i, raw in enumerate(values[1:], start=2):
        padded = list(raw) + [""] * (len(_KEYS) - len(raw))
        row = dict(zip(_KEYS, padded))
        row["_row"] = i
        rows.append(row)
    return header, rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sheet-id")
    ap.add_argument("--tab", default=DEFAULT_TAB)
    ap.add_argument("--apply", action="store_true",
                    help="write the column (default: dry-run)")
    args = ap.parse_args()
    args.sheet_id = resolve_sheet_id(args.sheet_id)

    svc = get_sheets_service()
    header, rows = read_raw(svc, args.sheet_id, args.tab)
    print(f"backfill_furthest_stage — {len(rows)} rows, header has {len(header)} cols")

    proposals, changed, inferred = [], 0, []
    for row in rows:
        stage, reason = propose(row)
        proposals.append(stage)
        if stage != (row.get("furthest_stage") or "").strip():
            changed += 1
        if not reason.startswith("status="):
            inferred.append((row, stage, reason))

    from collections import Counter
    print(f"\n  proposed high-water marks: "
          f"{dict(Counter(p or '(none)' for p in proposals))}")
    print(f"\n  INFERRED beyond status ({len(inferred)}) — check each:")
    for row, stage, reason in inferred:
        print(f"    row {row['_row']:>4}  {row['company'][:30]:30} "
              f"{row['status']:10} -> {stage:9}  ({reason})")

    if not args.apply:
        print(f"\n  dry-run: {changed} cell(s) would change. Re-run with --apply.")
        return EXIT_OK

    if len(header) < len(COLUMNS):
        svc.spreadsheets().values().update(
            spreadsheetId=args.sheet_id,
            range=f"{args.tab}!{_STAGE_COL}1", valueInputOption="RAW",
            body={"values": [[build_header()[-1]]]}).execute()
        print(f"  header: added {_STAGE_COL}1 = {build_header()[-1]!r}")

    svc.spreadsheets().values().update(
        spreadsheetId=args.sheet_id,
        range=f"{args.tab}!{_STAGE_COL}2:{_STAGE_COL}{len(rows) + 1}",
        valueInputOption="RAW", body={"values": [[p] for p in proposals]}).execute()
    print(f"  wrote: {len(proposals)} cell(s) in column {_STAGE_COL}.")
    return EXIT_OK


if __name__ == "__main__":
    run(main)
