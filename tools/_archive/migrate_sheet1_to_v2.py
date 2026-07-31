"""ARCHIVED RUN-ONCE MIGRATION (executed 2026-06-12). Kept for provenance, not re-use.

It DELETES and recreates the 'Tracker v2' and 'Dashboard' tabs, discarding every
manual edit made since. It lives in tools/_archive/ rather than tools/tracker/ so
it cannot be reached by browsing or tab-completing the live toolset, and it now
refuses to do anything without `--confirm MIGRATE`.

Until 2026-07-31 this file had no main() and no __name__ guard: the credential
build and all four batchUpdate calls ran at IMPORT time, so `--help` (or any
import, or a grep-then-run) rebuilt the tracker. That is what this rewrite fixes;
the migration logic itself is unchanged. New scraped jobs go through
tools/tracker/sheets_upsert_job.py instead.

Regenerate 'Tracker v2' from the untouched Sheet1, PARSING the old free-text
Status column (col J) into a real Status + Last Contact date, folding contacts
(col K) and reasons into Notes, dropping the Connection column, and applying the
agreed sector normalization. Then make Tracker v2 the first tab.

Sheet1 is the source of record and is never modified.

Usage:
    python tools/_archive/migrate_sheet1_to_v2.py --dry-run
    python tools/_archive/migrate_sheet1_to_v2.py --confirm MIGRATE
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from urllib.parse import urlparse

from google.oauth2 import service_account
from googleapiclient.discovery import build

SRC_TAB, NEW_TAB, DASH_TAB = "Sheet1", "Tracker v2", "Dashboard"

SECTOR_MAP = {"A-D": "A", "D/A": "A/D", "C": "Contractor"}
DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")

HEADER = ["Company", "Position", "Sector", "Status", "Source", "Location", "City",
          "Salary", "Applied", "Last Contact", "Next Follow-up", "Posted", "Deadline",
          "Match Score", "CV Version", "Cover Letter", "Link", "Notes"]

STATUSES = ["Applied", "Rejected", "Interview", "Offer", "Ghosted", "Withdrawn", "Interested"]
CANON = ["A", "D", "I", "A/D", "D/I", "A/C", "A/P", "Engineer", "Tech",
         "Contractor", "Civil Service", "Nursery School"]


def rgb(r, g, b):
    return {"red": r, "green": g, "blue": b}


status_colors = {"Applied": rgb(1.0, 0.90, 0.60), "Rejected": rgb(0.96, 0.80, 0.80),
    "Interview": rgb(0.84, 0.92, 0.80), "Offer": rgb(0.65, 0.84, 0.58),
    "Ghosted": rgb(0.90, 0.90, 0.90), "Withdrawn": rgb(0.85, 0.85, 0.85),
    "Interested": rgb(0.95, 0.95, 0.97)}


def color_status(bg):
    if not bg:
        return ""
    r, g, b = bg.get("red", 1), bg.get("green", 1), bg.get("blue", 1)
    if r > 0.9 and g > 0.9 and b > 0.9:
        return "Interested"
    if r > 0.9 and 0.65 < g < 0.85 and b < 0.2:
        return "Applied"
    if r > 0.85 and g < 0.65 and b < 0.65:
        return "Rejected"
    if b > 0.85 and r < 0.9:
        return "Interested"
    return ""


def parse_old_status(text, color):
    """Return (status, last_contact_date, reason_note) from the free-text col J.
    Granular keywords override the colour-derived status."""
    t = (text or "").strip()
    low = t.lower()
    date = ""
    m = DATE_RE.search(t)
    if m:
        date = m.group(1)
    reason = DATE_RE.sub("", t).strip(" -\t")  # text minus the date
    if "offer" in low:
        status = "Offer"
    elif "interview" in low:
        status = "Interview"
    elif "assessment" in low or "assesment" in low:
        status = "Interview"
    elif "rejected" in low:
        status = "Rejected"
    elif any(k in low for k in ("no opening", "not in london", "in oxford")):
        status = "Interested"
    else:
        status = color  # follow up / shoot video / blank -> keep colour status
    return status, date, reason


def source_from_link(url):
    if not url:
        return ""
    host = (urlparse(url).netloc or "").lower().lstrip("www.")
    for needle, label in [
        ("linkedin.", "LinkedIn"), ("indeed.", "Indeed"), ("dezeenjobs.", "Dezeen Jobs"),
        ("myworkdayjobs", "Workday"), ("greenhouse.io", "Greenhouse"), ("lever.co", "Lever"),
        ("oraclecloud", "Oracle Cloud"), ("heyplumm", "Plumm"), ("glassdoor.", "Glassdoor"),
        ("wellfound.", "Wellfound"), ("otta.", "Otta"), ("totaljobs.", "Totaljobs"),
        ("reed.", "Reed")]:
        if needle in host:
            return label
    return "Company site" if host else ""


def flatten_loc(loc):
    return re.sub(r"\s*\n\s*", ", ", loc).strip(", ").strip()


def build_rows(rows):
    """Project Sheet1's grid rows into Tracker v2 rows. Pure, no network."""
    out, counts = [], {}
    for i, rd in enumerate(rows, 1):
        if i == 1:
            continue
        vals = rd.get("values", [])

        def g(idx, vals=vals):
            return vals[idx].get("formattedValue", "").strip() if idx < len(vals) else ""

        company = g(0)
        if not company:
            continue
        link, sector, position, salary, location = g(1), g(2), g(3), g(4), g(5)
        posted, deadline, applied, old_status, connection = g(6), g(7), g(8), g(9), g(10)

        bg = vals[0].get("effectiveFormat", {}).get("backgroundColor") if vals else None
        color = color_status(bg) or ("Applied" if applied else "")
        status, last_contact, reason = parse_old_status(old_status, color)
        counts[status] = counts.get(status, 0) + 1

        notes = []
        if reason:
            notes.append(reason)
        if connection:
            notes.append(f"contact: {connection.strip()}")
        sector_n = SECTOR_MAP.get(sector, sector)
        city = "London" if "london" in location.lower() else ""

        out.append([company, position, sector_n, status, source_from_link(link),
                    flatten_loc(location), city, salary, applied, last_contact, "",
                    posted, deadline, "", "", "", link, "; ".join(notes)])
    return out, counts


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--confirm", metavar="MIGRATE", default="",
                    help="must be the literal string MIGRATE; without it nothing is written")
    ap.add_argument("--dry-run", action="store_true",
                    help="read Sheet1 and report row/status counts, write nothing")
    ap.add_argument("--sheet-id", default=None)
    args = ap.parse_args()

    sheet_id = args.sheet_id or os.environ.get("JOB_TRACKER_SHEET_ID", "")
    if not sheet_id:
        print("  error: --sheet-id or $JOB_TRACKER_SHEET_ID required", file=sys.stderr)
        return 4
    if not args.dry_run and args.confirm != "MIGRATE":
        print("  refused: this DELETES and recreates 'Tracker v2' and 'Dashboard',\n"
              "  discarding every manual edit since. It already ran on 2026-06-12.\n"
              "  Run --dry-run first, then --confirm MIGRATE if you truly mean it.",
              file=sys.stderr)
        return 3

    creds = service_account.Credentials.from_service_account_file(
        "credentials.json", scopes=["https://www.googleapis.com/auth/spreadsheets"])
    svc = build("sheets", "v4", credentials=creds, cache_discovery=False)
    SS = svc.spreadsheets()

    grid = SS.get(spreadsheetId=sheet_id, includeGridData=True,
        ranges=[f"{SRC_TAB}!A1:N210"],
        fields="sheets(data(rowData(values(formattedValue,effectiveFormat(backgroundColor)))))"
        ).execute()
    rows = grid["sheets"][0]["data"][0].get("rowData", [])

    out, counts = build_rows(rows)
    print("rows:", len(out), "status counts:", counts)
    if args.dry_run:
        print("  dry-run: nothing written.")
        return 0

    # (re)create tabs
    meta = SS.get(spreadsheetId=sheet_id, fields="sheets(properties(sheetId,title,index))").execute()
    existing = {s["properties"]["title"]: s["properties"] for s in meta["sheets"]}
    del_reqs = [{"deleteSheet": {"sheetId": existing[t]["sheetId"]}}
                for t in (NEW_TAB, DASH_TAB) if t in existing]
    if del_reqs:
        SS.batchUpdate(spreadsheetId=sheet_id, body={"requests": del_reqs}).execute()

    add = SS.batchUpdate(spreadsheetId=sheet_id, body={"requests": [
        {"addSheet": {"properties": {"title": NEW_TAB, "index": 0,
            "gridProperties": {"frozenRowCount": 1}}}},
        {"addSheet": {"properties": {"title": DASH_TAB, "index": 1}}},
    ]}).execute()
    new_gid = add["replies"][0]["addSheet"]["properties"]["sheetId"]
    dash_gid = add["replies"][1]["addSheet"]["properties"]["sheetId"]

    SS.values().update(spreadsheetId=sheet_id, range=f"{NEW_TAB}!A1",
        valueInputOption="USER_ENTERED", body={"values": [HEADER] + out}).execute()

    ncols, nrows = len(HEADER), len(out) + 1

    reqs = [
     {"repeatCell": {"range": {"sheetId": new_gid, "startRowIndex": 0, "endRowIndex": 1},
       "cell": {"userEnteredFormat": {"backgroundColor": rgb(0.2, 0.2, 0.2),
         "textFormat": {"bold": True, "foregroundColor": rgb(1, 1, 1)}}},
       "fields": "userEnteredFormat(textFormat,backgroundColor)"}},
     {"setDataValidation": {"range": {"sheetId": new_gid, "startRowIndex": 1, "endRowIndex": nrows,
       "startColumnIndex": 3, "endColumnIndex": 4},
       "rule": {"condition": {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": s} for s in STATUSES]},
         "showCustomUi": True, "strict": False}}},
     {"setDataValidation": {"range": {"sheetId": new_gid, "startRowIndex": 1, "endRowIndex": nrows,
       "startColumnIndex": 2, "endColumnIndex": 3},
       "rule": {"condition": {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": s} for s in CANON]},
         "showCustomUi": True, "strict": False}}},
    ]
    data_range = {"sheetId": new_gid, "startRowIndex": 1, "endRowIndex": nrows,
                  "startColumnIndex": 0, "endColumnIndex": ncols}
    for st, col in status_colors.items():
        reqs.append({"addConditionalFormatRule": {"rule": {"ranges": [data_range],
            "booleanRule": {"condition": {"type": "CUSTOM_FORMULA",
                "values": [{"userEnteredValue": f'=$D2="{st}"'}]},
                "format": {"backgroundColor": col}}}, "index": 0}})
    reqs.append({"autoResizeDimensions": {"dimensions": {"sheetId": new_gid,
        "dimension": "COLUMNS", "startIndex": 0, "endIndex": ncols}}})
    SS.batchUpdate(spreadsheetId=sheet_id, body={"requests": reqs}).execute()

    # dashboard (Status=col D, Source=E, Sector=C are unchanged by dropping Connection)
    T = f"'{NEW_TAB}'"
    dash = [
     ["JOB SEARCH FUNNEL", ""], ["", ""],
     ["Total tracked", f"=COUNTA({T}!A2:A)"],
     ["Applied", f'=COUNTIF({T}!D2:D,"Applied")'],
     ["Interview", f'=COUNTIF({T}!D2:D,"Interview")'],
     ["Offer", f'=COUNTIF({T}!D2:D,"Offer")'],
     ["Rejected", f'=COUNTIF({T}!D2:D,"Rejected")'],
     ["Ghosted", f'=COUNTIF({T}!D2:D,"Ghosted")'],
     ["Withdrawn", f'=COUNTIF({T}!D2:D,"Withdrawn")'],
     ["Interested (not applied)", f'=COUNTIF({T}!D2:D,"Interested")'],
     ["", ""], ["RATES (of Applied)", ""],
     ["Response rate", "=IFERROR((B5+B6+B7)/B4,0)"],
     ["Interview rate", "=IFERROR(B5/B4,0)"],
     ["Offer rate", "=IFERROR(B6/B4,0)"],
     ["", ""], ["BY SOURCE", ""],
    ]
    SS.values().update(spreadsheetId=sheet_id, range=f"{DASH_TAB}!A1",
        valueInputOption="USER_ENTERED", body={"values": dash}).execute()
    SS.values().update(spreadsheetId=sheet_id, range=f"{DASH_TAB}!A18", valueInputOption="USER_ENTERED",
        body={"values": [[f'=QUERY({T}!E2:E,"select E, count(E) where E is not null group by E order by count(E) desc label E \'Source\', count(E) \'Count\'",0)']]}).execute()
    SS.values().update(spreadsheetId=sheet_id, range=f"{DASH_TAB}!D1", valueInputOption="USER_ENTERED",
        body={"values": [["BY SECTOR"]]}).execute()
    SS.values().update(spreadsheetId=sheet_id, range=f"{DASH_TAB}!D2", valueInputOption="USER_ENTERED",
        body={"values": [[f'=QUERY({T}!C2:C,"select C, count(C) where C is not null group by C order by count(C) desc label C \'Sector\', count(C) \'Count\'",0)']]}).execute()
    legend = [["SECTOR LEGEND", ""], ["A", "Architecture"], ["D", "Developer"],
     ["I", "Investment company"], ["A/D", "Architecture & Development (does both)"],
     ["D/I", "Developer & Investment"], ["A/C", "Architecture & Contractor"],
     ["A/P", "Architecture & Planning?  (uncertain, confirm)"], ["Engineer", "Engineering"],
     ["Tech", "Technology"], ["Contractor", "Main contractor / construction"],
     ["Civil Service", "Public sector"], ["Nursery School", "End client (one-off)"]]
    SS.values().update(spreadsheetId=sheet_id, range=f"{DASH_TAB}!A35",
        valueInputOption="RAW", body={"values": legend}).execute()
    SS.batchUpdate(spreadsheetId=sheet_id, body={"requests": [
     {"repeatCell": {"range": {"sheetId": dash_gid, "startRowIndex": 0, "endRowIndex": 1,
       "startColumnIndex": 0, "endColumnIndex": 5},
       "cell": {"userEnteredFormat": {"textFormat": {"bold": True, "fontSize": 13}}},
       "fields": "userEnteredFormat(textFormat)"}},
     {"repeatCell": {"range": {"sheetId": dash_gid, "startRowIndex": 12, "endRowIndex": 15,
       "startColumnIndex": 1, "endColumnIndex": 2},
       "cell": {"userEnteredFormat": {"numberFormat": {"type": "PERCENT", "pattern": "0.0%"}}},
       "fields": "userEnteredFormat(numberFormat)"}},
     {"repeatCell": {"range": {"sheetId": dash_gid, "startRowIndex": 34, "endRowIndex": 35,
       "startColumnIndex": 0, "endColumnIndex": 2},
       "cell": {"userEnteredFormat": {"textFormat": {"bold": True, "fontSize": 13}}},
       "fields": "userEnteredFormat(textFormat)"}},
     {"repeatCell": {"range": {"sheetId": dash_gid, "startRowIndex": 35, "endRowIndex": 47,
       "startColumnIndex": 0, "endColumnIndex": 1},
       "cell": {"userEnteredFormat": {"textFormat": {"bold": True}}},
       "fields": "userEnteredFormat(textFormat)"}},
     {"autoResizeDimensions": {"dimensions": {"sheetId": dash_gid, "dimension": "COLUMNS",
       "startIndex": 0, "endIndex": 5}}},
    ]}).execute()

    print("DONE, Tracker v2 is now the first tab.")
    print(f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit#gid={new_gid}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
