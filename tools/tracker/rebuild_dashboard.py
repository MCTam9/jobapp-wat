#!/usr/bin/env python3
"""Rebuild the Dashboard tab's content + formatting canonically (idempotent).

Supersedes the dashboard block of migrate_sheet1_to_v2.py. Every count on the
Dashboard is an explicit, self-contained formula (COUNTIF / COUNTA) sitting in
its OWN cell — so clicking any cell shows a live formula, and it recalculates
automatically whenever Tracker v2 changes. (Earlier versions used spilling QUERY
pivots; those were live too, but only the top-left cell held the formula and the
count cells looked like static numbers, which was confusing.)

Structure written:
  A/B : FUNNEL (all statuses) -> REACHED -> RATES -> BY SOURCE (one COUNTIF each)

FUNNEL counts Status, which is where each row is NOW. That is the wrong basis for
a conversion rate: a role that interviewed and was then rejected reads "Rejected",
so the interview rate scored 2/180 while ten roles had actually reached interview.
REACHED counts the `Furthest Stage` column (the high-water mark, column R), and
the RATES are computed from it. The denominator is now "ever applied", not "still
sitting at Applied" — rows that progressed used to be missing from the bottom of
the fraction as well as the top.
  D/E : BY SECTOR (one COUNTIF per code) ... SECTOR LEGEND

Reconciliation: each breakdown ends with a '(uncategorised)' row computed as
Total - SUM(listed) — so BY SECTOR and BY SOURCE always sum to the true row
count, and any blank OR newly-seen value is caught rather than silently dropped.
Category rows are (re)generated from the current data on each run, ordered by
count; a brand-new sector/source gets its own row the next time this is run and
falls into '(uncategorised)' until then.

Safe to re-run any time. Only writes the Dashboard tab; never touches Tracker v2.

Usage:
    python tools/tracker/rebuild_dashboard.py [--dry-run] [--tab Dashboard]
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from _cli import run  # noqa: E402
from _sheets import (DEFAULT_TAB, resolve_sheet_id, get_sheets_service,  # noqa: E402
                     _sheet_gid)

# One source of truth for the data tab's name (JOB_TRACKER_TAB), so renaming the
# tab in Sheets doesn't leave the Dashboard formulas pointing at a dead title.
DATA_TAB = DEFAULT_TAB
T = f"'{DATA_TAB}'"

# Funnel: (label, status). Ordered as a pipeline: pre-application -> outcomes -> dead.
FUNNEL = [
    ("New", "New"), ("Interested (not applied)", "Interested"),
    ("Applied", "Applied"), ("Interview", "Interview"), ("Offer", "Offer"),
    ("Rejected", "Rejected"), ("Ghosted", "Ghosted"),
    ("Withdrawn", "Withdrawn"), ("Closed", "Closed"),
]

LEGEND = [
    ["SECTOR LEGEND", ""],
    ["A", "Architecture"], ["D", "Developer"], ["I", "Investment company"],
    ["A/D", "Architecture & Development (does both)"],
    ["D/I", "Developer & Investment"], ["A/C", "Architecture & Contractor"],
    ["A/P", "Architecture & Planning?  (uncertain — confirm)"],
    ["Engineer", "Engineering"], ["Tech", "Technology"],
    ["Contractor", "Main contractor / construction"],
    ["Civil Service", "Public sector"], ["Nursery School", "End client (one-off)"],
]


def _countif(col: str, value: str) -> str:
    # COUNTIF criteria is a literal exact match here (codes/sources contain no
    # * ? ~ wildcards); embed as a quoted string.
    return f'=COUNTIF({T}!{col}2:{col},"{value}")'


def _distinct_by_count(values: list[str]) -> list[str]:
    """Non-blank distinct values, ordered by frequency desc then name."""
    c = Counter(v for v in values if v)
    return [k for k, _ in sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))]


def read_categories(svc, sheet_id: str):
    """Return (sectors, sources) present in Tracker v2, ordered by count desc."""
    def colvals(letter: str) -> list[str]:
        rows = (svc.spreadsheets().values()
                .get(spreadsheetId=sheet_id, range=f"{T}!{letter}2:{letter}")
                .execute().get("values", []))
        return [(r[0].strip() if r and r[0] is not None else "") for r in rows]
    return _distinct_by_count(colvals("C")), _distinct_by_count(colvals("E"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tab", default="Dashboard")
    ap.add_argument("--sheet-id", default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    args.sheet_id = resolve_sheet_id(args.sheet_id)

    svc = get_sheets_service()
    sectors, sources = read_categories(svc, args.sheet_id)

    # ---- Column A/B: funnel + rates + BY SOURCE ---------------------------
    colA = [["JOB SEARCH FUNNEL", ""], ["", ""],
            ["Total tracked", f"=COUNTA({T}!A2:A)"]]
    for label, status in FUNNEL:
        colA.append([label, _countif("D", status)])
    # ---- REACHED: the high-water mark (column R), not the current status ----
    # A row's Furthest Stage holds ONE value, the furthest point it ever got, so
    # "ever applied" is the count of rows whose mark is Applied or beyond and
    # each bucket below is a strict superset of the one under it.
    reached_hdr = len(colA) + 2                     # 1-indexed, after a blank
    colA += [["", ""], ["REACHED (furthest stage)", ""],
             ["Ever applied", f'={_countif("R", "Applied")[1:]}+{_countif("R", "Interview")[1:]}'
                              f'+{_countif("R", "Offer")[1:]}'],
             ["Reached interview", f'={_countif("R", "Interview")[1:]}+{_countif("R", "Offer")[1:]}'],
             ["Reached offer", _countif("R", "Offer")]]
    ever_applied = f"B{reached_hdr + 1}"
    reached_iv = f"B{reached_hdr + 2}"
    reached_offer = f"B{reached_hdr + 3}"
    # A rejection IS a response, but a row rejected AFTER interviewing is already
    # counted in reached_interview; COUNTIFS on both columns avoids double-count.
    rejected_pre_iv = f'COUNTIFS({T}!D2:D,"Rejected",{T}!R2:R,"Applied")'
    rates_hdr = len(colA) + 2
    colA += [["", ""], ["RATES (of ever applied)", ""],
             ["Response rate", f"=IFERROR(({reached_iv}+{rejected_pre_iv})/{ever_applied},0)"],
             ["Interview rate", f"=IFERROR({reached_iv}/{ever_applied},0)"],
             ["Offer rate", f"=IFERROR({reached_offer}/{ever_applied},0)"],
             ["", ""], ["BY SOURCE", ""], ["Source", "Count"]]
    src_first = len(colA) + 1                       # 1-indexed first source row
    for s in sources:
        colA.append([s, _countif("E", s)])
    src_last = len(colA)                            # last explicit source row
    colA.append(["(uncategorised)",
                 f"=COUNTA({T}!A2:A)-SUM(B{src_first}:B{src_last})"])

    # ---- Column D/E: BY SECTOR + legend -----------------------------------
    dcol = [["BY SECTOR", ""], ["Sector", "Count"]]
    sec_first = 3                                   # D3 is first sector code row
    for code in sectors:
        dcol.append([code, _countif("C", code)])
    sec_last = len(dcol)                            # 1-indexed (block starts at D1)
    dcol.append(["(uncategorised)",
                 f"=COUNTA({T}!A2:A)-SUM(E{sec_first}:E{sec_last})"])
    legend_row = len(dcol) + 2                      # blank gap, then legend

    print(f"Funnel: Total + {', '.join(s for _, s in FUNNEL)}")
    print(f"REACHED block at A{reached_hdr} (reads Furthest Stage, col R); "
          f"RATES at A{rates_hdr}, now denominated on ever-applied")
    print(f"BY SOURCE: {len(sources)} sources (COUNTIF each) + (uncategorised), "
          f"rows {src_first}-{src_last + 1}")
    print(f"BY SECTOR: {len(sectors)} codes (COUNTIF each) + (uncategorised), "
          f"rows {sec_first}-{sec_last + 1}")
    print(f"SECTOR LEGEND at D{legend_row}")
    if args.dry_run:
        print("\ndry-run: nothing written.")
        return 0

    tab = args.tab
    svc.spreadsheets().values().clear(
        spreadsheetId=args.sheet_id, range=f"'{tab}'!A1:F80").execute()
    svc.spreadsheets().values().batchUpdate(
        spreadsheetId=args.sheet_id,
        body={"valueInputOption": "USER_ENTERED", "data": [
            {"range": f"'{tab}'!A1", "values": colA},
            {"range": f"'{tab}'!D1", "values": dcol},
            {"range": f"'{tab}'!D{legend_row}", "values": LEGEND},
        ]}).execute()

    # ---- Formatting -------------------------------------------------------
    # Consistent, tidy hierarchy:
    #   TITLE_SIZE bold  -> the 4 section titles (FUNNEL / BY SECTOR / BY SOURCE / LEGEND)
    #   size 10 bold     -> sub-headers (RATES, column headers, legend keys)
    #   size 10 plain    -> everything else
    # Start by RESETTING text + number format across the whole region so stray
    # sizes/bolds left over from older layouts (clearing values doesn't clear
    # formatting) can't linger.
    gid = _sheet_gid(svc, args.sheet_id, tab)
    TITLE_SIZE = 12
    BODY_SIZE = 10

    def fmt(r0, r1, c0, c1, *, size=BODY_SIZE, bold=False):
        return {"repeatCell": {
            "range": {"sheetId": gid, "startRowIndex": r0, "endRowIndex": r1,
                      "startColumnIndex": c0, "endColumnIndex": c1},
            "cell": {"userEnteredFormat": {"textFormat": {"fontSize": size,
                                                          "bold": bold}}},
            "fields": "userEnteredFormat.textFormat"}}

    # 1-indexed anchors, derived from colA itself. They were hardcoded (14/15/19/20)
    # until the REACHED block was inserted above RATES and shifted every one of them.
    def anchor(label: str) -> int:
        return next(i for i, r in enumerate(colA, start=1) if r[0] == label)

    response_row = rates_hdr + 1        # first of 3 rate rows
    by_source_row = anchor("BY SOURCE")
    src_hdr_row = by_source_row + 1
    reqs = [
        # reset entire region to plain body text
        fmt(0, 80, 0, 6, size=BODY_SIZE, bold=False),
        {"repeatCell": {  # clear any stray number formats (e.g. old % cells)
            "range": {"sheetId": gid, "startRowIndex": 0, "endRowIndex": 80,
                      "startColumnIndex": 0, "endColumnIndex": 6},
            "cell": {"userEnteredFormat": {"numberFormat": {"type": "NUMBER",
                                                            "pattern": "0"}}},
            "fields": "userEnteredFormat.numberFormat"}},
        # section titles — all four the same size
        fmt(0, 1, 0, 1, size=TITLE_SIZE, bold=True),                 # JOB SEARCH FUNNEL
        fmt(0, 1, 3, 4, size=TITLE_SIZE, bold=True),                 # BY SECTOR
        fmt(by_source_row - 1, by_source_row, 0, 1, size=TITLE_SIZE, bold=True),  # BY SOURCE
        fmt(legend_row - 1, legend_row, 3, 4, size=TITLE_SIZE, bold=True),        # SECTOR LEGEND
        # sub-headers (bold, body size)
        fmt(rates_hdr - 1, rates_hdr, 0, 1, bold=True),              # RATES
        fmt(reached_hdr - 1, reached_hdr, 0, 1, bold=True),          # REACHED
        fmt(1, 2, 3, 5, bold=True),                                  # Sector/Count
        fmt(src_hdr_row - 1, src_hdr_row, 0, 2, bold=True),          # Source/Count
        fmt(legend_row, legend_row + len(LEGEND) - 1, 3, 4, bold=True),  # legend keys
        {"repeatCell": {  # percent on the three rate cells only
            "range": {"sheetId": gid, "startRowIndex": response_row - 1,
                      "endRowIndex": response_row + 2,
                      "startColumnIndex": 1, "endColumnIndex": 2},
            "cell": {"userEnteredFormat": {"numberFormat": {
                "type": "PERCENT", "pattern": "0.0%"}}},
            "fields": "userEnteredFormat.numberFormat"}},
        {"autoResizeDimensions": {"dimensions": {"sheetId": gid,
            "dimension": "COLUMNS", "startIndex": 0, "endIndex": 5}}},
    ]
    svc.spreadsheets().batchUpdate(
        spreadsheetId=args.sheet_id, body={"requests": reqs}).execute()
    print("\nwrote: Dashboard rebuilt — every count is its own live COUNTIF/COUNTA.")
    return 0


if __name__ == "__main__":
    run(main)
