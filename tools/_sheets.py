"""Shared Google Sheets helper for the job tracker — service-account client +
link-deduped upserts onto the Tracker v2 schema.

Scoped to JobApp's tracker: the column layout is the `Tracker v2` tab, and the
dedup key is the job's link (column Q).

Pure functions (build_header, job_to_row, plan_sheet_writes) take data and
return data — no network — so they're unit-tested. I/O functions
(get_sheets_service, read_existing_links, ensure_header, execute_sheet_writes)
wrap the Sheets API and are tested with a mocked service. google-api-python-client
is imported lazily so the pure helpers stay importable without it.

Auth: service-account JSON key, path from GOOGLE_APPLICATION_CREDENTIALS
(relative paths resolve against the repo root). Share the tracker sheet with the
key's client_email (Editor).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _cli import EXIT_ENV, die, load_env  # noqa: E402

load_env()

_SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
_REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TAB = os.environ.get("JOB_TRACKER_TAB", "Tracker v2")


def resolve_sheet_id(arg: str | None = None) -> str:
    """The one place a tracker tool learns which spreadsheet to talk to.

    Twelve tools used to spell this as `default=os.environ.get(...)` on the
    argparse flag, which duplicated the lookup, guarded the missing case three
    different ways (one tool not at all, producing a raw googleapiclient
    traceback), and printed the live sheet id into `--help` output.
    """
    sheet_id = (arg or os.environ.get("JOB_TRACKER_SHEET_ID") or "").strip()
    if not sheet_id:
        die("no tracker spreadsheet id", EXIT_ENV,
            fix="pass --sheet-id, or set JOB_TRACKER_SHEET_ID in .env")
    return sheet_id


def add_sheet_args(parser) -> None:
    """Attach --sheet-id/--tab. The default is None, never the live id: argparse
    defaults land in --help output, and the sheet id is not for publishing."""
    parser.add_argument("--sheet-id", default=None,
                        help="tracker spreadsheet id (default: $JOB_TRACKER_SHEET_ID)")
    parser.add_argument("--tab", default=DEFAULT_TAB)

# The Tracker v2 columns, in order. `link` (column Q) is the dedup key.
# Keys map onto a job dict (see tools/_schemas/job.json) plus pipeline fields.
COLUMNS: list[tuple[str, str]] = [
    ("Company", "company"),
    ("Position", "position"),
    ("Sector", "sector"),
    ("Status", "status"),
    ("Source", "source"),
    ("Location", "location"),
    ("Salary", "salary"),
    ("Applied", "applied"),
    ("Last Contact", "last_contact"),
    ("Next Follow-up", "next_followup"),
    ("Posted", "posted"),
    ("Deadline", "deadline"),
    ("Match Score", "match_score"),
    ("CV Version", "cv_version"),
    ("Cover Letter", "cover_letter"),
    ("Link", "link"),
    ("Notes", "notes"),
]
LINK_COL_INDEX = next(i for i, (_, k) in enumerate(COLUMNS) if k == "link")  # 16 (col Q)


def build_header() -> list[str]:
    return [h for h, _ in COLUMNS]


def _cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return "; ".join(str(v) for v in value)
    return value


def job_to_row(job: dict, *, default_status: str = "New") -> list:
    """Project a job dict into a row of cells in COLUMNS order. A scraped job
    fills company/position/source/location/link/posted; pipeline-only columns
    (status, match_score, cv_version, ...) default empty. `status` defaults to
    `default_status` when the job doesn't carry one."""
    row = []
    for _, key in COLUMNS:
        if key == "status":
            row.append(_cell(job.get("status") or default_status))
        else:
            row.append(_cell(job.get(key)))
    return row


def job_dedup_value(job: dict) -> str | None:
    link = (job.get("link") or "").strip()
    return link or None


def plan_sheet_writes(jobs: list[dict], existing_link_to_row: dict[str, int],
                      *, default_status: str = "New") -> dict:
    """Decide, per job, whether to update an existing row (link already present)
    or append a new one. Pure — no network. A link seen twice within one batch
    folds onto a single append (last write wins)."""
    updates: list[tuple[int, list]] = []
    appends: list[list] = []
    appended: dict[str, int] = {}
    for job in jobs:
        row = job_to_row(job, default_status=default_status)
        key = job_dedup_value(job)
        if key is not None and key in existing_link_to_row:
            updates.append((existing_link_to_row[key], row))
        elif key is not None and key in appended:
            appends[appended[key]] = row
        else:
            if key is not None:
                appended[key] = len(appends)
            appends.append(row)
    return {"updates": updates, "appends": appends}


# --------------------------------------------------------------------- I/O
def _credentials_path() -> str:
    raw = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    if not raw:
        raise RuntimeError(
            "GOOGLE_APPLICATION_CREDENTIALS is not set. Point it at the "
            "service-account JSON key (relative paths resolve against the repo "
            "root). See .env.example.")
    p = Path(raw)
    if not p.is_absolute():
        p = _REPO_ROOT / p
    if not p.exists():
        raise RuntimeError(f"Service-account key not found at {p}.")
    return str(p)


def get_sheets_service():
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    creds = service_account.Credentials.from_service_account_file(
        _credentials_path(), scopes=_SCOPES)
    return build("sheets", "v4", credentials=creds, cache_discovery=False)


def _col_letter(idx: int) -> str:
    """0-based column index → A1 letter (handles A..Z, AA..)."""
    s = ""
    idx += 1
    while idx:
        idx, rem = divmod(idx - 1, 26)
        s = chr(65 + rem) + s
    return s


def read_existing_links(service, sheet_id: str, tab: str = DEFAULT_TAB) -> dict[str, int]:
    """Map link -> 1-based row number for rows already in the sheet. Reads only
    the link column. Row 1 is the header; data starts at row 2."""
    col = _col_letter(LINK_COL_INDEX)
    resp = (service.spreadsheets().values()
            .get(spreadsheetId=sheet_id, range=f"{tab}!{col}2:{col}").execute())
    rows = resp.get("values", [])
    out: dict[str, int] = {}
    for i, row in enumerate(rows, start=2):
        cell = row[0].strip() if row and row[0] else ""
        if cell:
            out[cell] = i
    return out


def read_existing_rows(service, sheet_id: str, tab: str = DEFAULT_TAB) -> list[dict]:
    """Read every data row as a dict keyed by COLUMNS keys (company, position,
    status, link, ...), plus `_row` (1-based sheet row). Row 1 is the header.
    Used by cross_reference.py to dedup scraped jobs against the tracker by
    COMPANY, not just by link (a firm applied to via LinkedIn won't share a link
    with the same firm found on Dezeen)."""
    last_col = _col_letter(len(COLUMNS) - 1)
    resp = (service.spreadsheets().values()
            .get(spreadsheetId=sheet_id, range=f"{tab}!A2:{last_col}").execute())
    rows = resp.get("values", [])
    keys = [k for _, k in COLUMNS]
    out: list[dict] = []
    for i, row in enumerate(rows, start=2):
        rec = {keys[j]: (row[j] if j < len(row) else "") for j in range(len(keys))}
        rec["_row"] = i
        out.append(rec)
    return out


def ensure_header(service, sheet_id: str, tab: str, header: list[str]) -> bool:
    resp = (service.spreadsheets().values()
            .get(spreadsheetId=sheet_id, range=f"{tab}!1:1").execute())
    current = resp.get("values", [])
    if current and current[0] == header:
        return False
    service.spreadsheets().values().update(
        spreadsheetId=sheet_id, range=f"{tab}!A1", valueInputOption="RAW",
        body={"values": [header]}).execute()
    return True


def _sheet_gid(service, sheet_id: str, tab: str) -> int:
    """Resolve a tab title to its numeric sheetId (needed for dimension ops)."""
    meta = service.spreadsheets().get(spreadsheetId=sheet_id).execute()
    for s in meta.get("sheets", []):
        if s.get("properties", {}).get("title") == tab:
            return s["properties"]["sheetId"]
    raise RuntimeError(f"Tab {tab!r} not found in spreadsheet {sheet_id}.")


def execute_sheet_writes(service, sheet_id: str, tab: str, plan: dict,
                         *, prepend: bool = True) -> dict:
    """Apply a plan. Existing rows are updated in place. New rows are INSERTED at
    the top (row 2, under the header) when ``prepend`` is True, so the tracker
    stays newest-first; pass ``prepend=False`` to append at the bottom instead.

    Updates run before the insert, so their pre-insert row numbers stay valid.
    Inserted rows use ``inheritFromBefore=False`` to take the plain formatting of
    the data row below (not the styled header), so new jobs come in uncoloured."""
    updates, appends = plan.get("updates", []), plan.get("appends", [])
    if updates:
        data = [{"range": f"{tab}!A{r}", "values": [row]} for r, row in updates]
        service.spreadsheets().values().batchUpdate(
            spreadsheetId=sheet_id,
            body={"valueInputOption": "USER_ENTERED", "data": data}).execute()
    if appends:
        if prepend:
            gid = _sheet_gid(service, sheet_id, tab)
            service.spreadsheets().batchUpdate(
                spreadsheetId=sheet_id,
                body={"requests": [{"insertDimension": {
                    "range": {"sheetId": gid, "dimension": "ROWS",
                              "startIndex": 1, "endIndex": 1 + len(appends)},
                    "inheritFromBefore": False}}]}).execute()
            service.spreadsheets().values().update(
                spreadsheetId=sheet_id, range=f"{tab}!A2",
                valueInputOption="USER_ENTERED", body={"values": appends}).execute()
            # New jobs are not-yet-applied, so force them WHITE. insertDimension
            # with inheritFromBefore=False copies the formatting of the row below,
            # which is often a yellow (applied) row — without this the new rows
            # would render yellow and read as "applied". (tracker-color-convention)
            service.spreadsheets().batchUpdate(
                spreadsheetId=sheet_id,
                body={"requests": [{"repeatCell": {
                    "range": {"sheetId": gid, "startRowIndex": 1,
                              "endRowIndex": 1 + len(appends),
                              "startColumnIndex": 0, "endColumnIndex": len(COLUMNS)},
                    "cell": {"userEnteredFormat":
                             {"backgroundColor": {"red": 1, "green": 1, "blue": 1}}},
                    "fields": "userEnteredFormat.backgroundColor"}}]}).execute()
        else:
            service.spreadsheets().values().append(
                spreadsheetId=sheet_id, range=f"{tab}!A1",
                valueInputOption="USER_ENTERED", insertDataOption="INSERT_ROWS",
                body={"values": appends}).execute()
    return {"updated": len(updates), "appended": len(appends)}
