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
import re
import sys
from itertools import zip_longest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _cli import EXIT_ENV, EXIT_REFUSED, die, load_env  # noqa: E402

load_env()

_SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
_REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TAB = os.environ.get("JOB_TRACKER_TAB", "Tracker")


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
    ("Furthest Stage", "furthest_stage"),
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


STATUS_COL_INDEX = next(i for i, (_, k) in enumerate(COLUMNS) if k == "status")  # 3 (col D)

# The canonical shape of a cv_version / cover_letter cell: the repo-relative path
# of the artifact that was actually SENT. Live data drifted into three mutually
# incompatible formats because the only check was `.exists()`, which accepts a
# bare directory as readily as a file.
#
# The STATE segment is an anchored two-value enum rather than [^/]+, so a package
# written to the old flat location is un-writable rather than merely
# unconventional: `output/Foo/CV.pdf` now fails the regex and the tools refuse it.
CV_ARTIFACT_RE = re.compile(
    r"^output/(?P<state>1_pending|2_active|3_closed)/(?P<package>[^/]+)/[^/]+\.(pdf|docx)$")

# The three folders, in the order a person reads them: what to send, what is
# live, what is finished. 2026-11-25: `sent/` had grown to 174 packages, half of
# them dead (rejected, withdrawn, closed), so the live applications were buried.
# It was split into active and closed. The number prefix exists because a file
# browser sorts alphabetically, which put active/ first and the worklist last.
PENDING, ACTIVE, CLOSED = "1_pending", "2_active", "3_closed"
PACKAGE_STATES = (PENDING, ACTIVE, CLOSED)

# The shape every artifact cell must have, for error messages. One string, so
# the four tools that refuse a bad cell can never name different layouts.
ARTIFACT_SHAPE = "output/<1_pending|2_active|3_closed>/<Package>/<file>.pdf"

# Retired state folders. Only sync_packages.py reads these, to migrate packages
# OUT of them; nothing may write a cell that names one (CV_ARTIFACT_RE refuses).
LEGACY_PACKAGE_STATES = ("sent", "pending", "active", "closed")


def looks_like_package(d: Path) -> bool:
    """Does a directory sitting directly under output/ hold an application?

    output/ root also holds master material that is not a package (the LinkedIn
    copy folder, for one). Treating every root directory as a stray package made
    sync_packages refuse the whole migration over a folder of profile text. A
    package is recognised by what every package carries: a CV, a letter or a JD.
    """
    return any(d.glob("CV.*")) or any(d.glob("CoverLetter.*")) or (d / "JD.md").exists()


def artifact_package(value: Any) -> tuple[str, str] | None:
    """(state, package name) from an artifact cell, or None. State is one of
    PACKAGE_STATES.

    THE one parser. query.py used to carry a second, independent regex for this,
    and under the nested layout both it and the directory walk degraded to
    {"pending","sent"} in lockstep, so the orphan audit silently cancelled itself
    out and reported nothing while every package went unreconciled. One parser
    cannot disagree with itself.
    """
    m = CV_ARTIFACT_RE.match(str(value or "").strip())
    return (m.group("state"), m.group("package")) if m else None

# ONE status taxonomy. There were three, and they disagreed: the dropdown offered
# 8 values, the conditional-format rules coloured 9 (including Ghosted, which was
# therefore unselectable), and sheets_set_status knew 5 -- with a DIFFERENT yellow
# for Applied (blue 0.45 vs 0.6), so a row's colour depended on which tool set it.
CANONICAL_STATUSES = ["New", "Interested", "Applied", "Interview", "Offer",
                      "Rejected", "Ghosted", "Withdrawn", "Closed"]

# Which output/ state a package belongs in, decided by its tracker Status. The
# filesystem is a projection of the tracker, never a second source of truth.
#   1_pending/ New, Interested: roles not yet sent. The human's worklist.
#   2_active/  Applied, Interview, Offer: sent and still live.
#   3_closed/  every terminal status: finished, whether or not it was ever sent.
#
# 3_closed/ deliberately does NOT record whether an employer received the package.
# That question used to be answered by the folder (sent/), which forced the rule
# that a skipped package stayed in pending/ and cluttered the worklist. The
# furthest_stage column now answers it, so the folder only has to say live or not.
#
# CLOSED is DERIVED, not written out, so a tenth status cannot be added without
# being placed (asserted in tests/meta/test_tool_conventions.py).
PENDING_STATUSES = {"New", "Interested"}
ACTIVE_STATUSES = {"Applied", "Interview", "Offer"}
CLOSED_STATUSES = set(CANONICAL_STATUSES) - PENDING_STATUSES - ACTIVE_STATUSES


# ---------------------------------------------------------------- stage reached
# Status says where a row is NOW; it does NOT say how far it got. A role that
# interviewed and was then rejected reads as "Rejected", so counting Status
# scored the interview rate at 2/180 when ten roles had actually reached
# interview. `furthest_stage` is the HIGH-WATER MARK: the furthest point the
# application ever got, which is the only honest denominator for "what got me
# through".
#
# Only the PROGRESS statuses carry a rank. Rejected/Ghosted/Withdrawn/Closed are
# outcomes, not stages: they say the process ended, never how far it went.
STAGE_RANK: dict[str, int] = {"New": 0, "Interested": 1, "Applied": 2,
                              "Interview": 3, "Offer": 4}
STAGE_BY_RANK = {v: k for k, v in STAGE_RANK.items()}

# What an outcome status proves on its own. You cannot be rejected or ghosted by
# an employer you never applied to, so both imply Applied. Withdrawn and Closed
# imply nothing: the user pulled out, or the listing died, possibly before applying.
IMPLIED_MIN_STAGE: dict[str, str] = {"Rejected": "Applied", "Ghosted": "Applied"}


def advance_stage(furthest: Any, status: Any) -> str:
    """The high-water mark after observing `status`. Monotonic: never regresses.

    Pure. Unknown/blank inputs contribute nothing, so calling this on a row with
    no recorded stage and a terminal status still yields the implied minimum.
    """
    best = str(furthest or "").strip()
    best_rank = STAGE_RANK.get(best, -1)
    s = str(status or "").strip()
    for candidate in (s, IMPLIED_MIN_STAGE.get(s, "")):
        rank = STAGE_RANK.get(candidate, -1)
        if rank > best_rank:
            best, best_rank = candidate, rank
    return best


def reached(furthest: Any, stage: str) -> bool:
    """Did this row get at least as far as `stage`? Pure."""
    return STAGE_RANK.get(str(furthest or "").strip(), -1) >= STAGE_RANK[stage]


def state_for_status(status: Any) -> str:
    """The output/ state a row's package belongs in. Unknown/blank -> pending,
    because an unclassified role is unresolved work, not finished work."""
    s = str(status or "").strip()
    if s in CLOSED_STATUSES:
        return CLOSED
    if s in ACTIVE_STATUSES:
        return ACTIVE
    return PENDING

_GREY = {"red": 0.85, "green": 0.85, "blue": 0.85}
STATUS_FILLS: dict[str, dict] = {
    "New":        {"red": 1.0,  "green": 1.0,  "blue": 1.0},    # white, not applied
    "Interested": {"red": 0.95, "green": 0.95, "blue": 0.97},   # lavender
    "Applied":    {"red": 1.0,  "green": 0.9,  "blue": 0.6},    # yellow
    "Interview":  {"red": 0.84, "green": 0.92, "blue": 0.8},    # light green
    "Offer":      {"red": 0.65, "green": 0.84, "blue": 0.58},   # green
    "Rejected":   {"red": 0.96, "green": 0.8,  "blue": 0.8},    # red, they said no
    "Ghosted":    {"red": 0.9,  "green": 0.9,  "blue": 0.9},    # light grey
    "Withdrawn":  _GREY,                                        # grey, we pulled out
    "Closed":     _GREY,                                        # grey, role closed
}

# Tracker Sector codes. See memory: tracker-sector-taxonomy.
SECTOR_CODES = ["A", "D", "I", "A/D", "D/I", "A/C", "A/P", "Engineer", "Tech",
                "Contractor", "Civil Service", "Nursery School"]


def job_to_cells(job: dict, *, default_status: str | None = None) -> dict[int, Any]:
    """Project a job dict into {column index: cell} for the keys it ACTUALLY carries.

    The distinction that matters:
      key absent          -> not in the result, so the cell is left alone
      key present as ""   -> in the result as "", an explicit clear

    `default_status` fills Status when the job carries none. Pass it for APPENDS
    only. Passing it on an update is what silently reset an `Applied` row to
    `New` (and the conditional-format rules then repainted the row white,
    destroying the applied-yellow convention).
    """
    cells: dict[int, Any] = {}
    for i, (_, key) in enumerate(COLUMNS):
        if key in job:
            cells[i] = _cell(job[key])
    if default_status is not None and not str(cells.get(STATUS_COL_INDEX, "")).strip():
        cells[STATUS_COL_INDEX] = _cell(default_status)
    return cells


def job_to_row(job: dict, *, default_status: str = "New") -> list:
    """Project a job dict into a full row of cells in COLUMNS order, blanks and
    all. Correct for an APPEND, where there is no prior content to preserve."""
    cells = job_to_cells(job, default_status=default_status)
    return [cells.get(i, "") for i in range(len(COLUMNS))]


def job_dedup_value(job: dict) -> str | None:
    link = (job.get("link") or "").strip()
    return link or None


def _norm(s: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def identity_key(job: dict) -> tuple[str, str]:
    """Fallback identity for a job with no link: normalised (company, position)."""
    return (_norm(job.get("company")), _norm(job.get("position")))


def company_matches(query: str, value: Any) -> bool:
    """Anchored company match: the query must land on token boundaries.

    All three row matchers used a naked substring test, so `--company SOM`
    matched "Thomson" and `--company Foster` matched "Foster Wheeler". Each tool
    then refused only on MULTIPLE hits, so a single wrong hit was written
    silently, including by the delete tool.
    """
    q, v = _norm(query), _norm(value)
    if not q:
        return True
    return q == v or re.search(rf"(?:^| ){re.escape(q)}(?:$| )", v) is not None


def position_matches(query: str | None, value: Any) -> bool:
    """Containment in EITHER direction: tracker titles are often abbreviated
    ('Part 2 Assistant') relative to the advertised title, and vice versa."""
    q, v = _norm(query), _norm(value)
    return not q or q in v or v in q


def find_row(rows: list[dict], *, link: str | None = None, row: int | None = None,
             company: str | None = None, position: str | None = None,
             expect_company: str | None = None) -> dict:
    """The one row matcher, shared by set_fields / sheets_set_status / delete_row.

    They each had their own, with different semantics: one-directional title
    containment in two of them and bidirectional in the third, so the same
    --company/--position pair could resolve to DIFFERENT rows in different tools,
    the delete tool included. Pure: takes read_existing_rows() output.

    A ROW NUMBER IS NOT A STABLE KEY. sheets_upsert_job inserts new jobs at row 2
    to keep the tracker newest-first, so every row number below the insert shifts
    down. Read `query.py` output, upsert two scraped jobs, then patch "row 92" and
    you are writing to whatever used to be row 90 -- silently, because the write
    succeeds. That is not hypothetical: on 14/08/2026 an Atelier DB note was
    written onto the Amazon row this exact way, destroying its notes.

    So --row must be accompanied by expect_company, naming the row's Company as
    the sheet currently reads it. Same gate as delete_row's --confirm: the value
    is data, not a boolean, because naming the target requires having looked at it
    after the shift. --link and --company are content keys and need no guard.
    """
    if row:
        hits = [r for r in rows if r["_row"] == row]
        if not hits:
            die(f"row {row} is not in the tab", EXIT_REFUSED)
        target = hits[0]
        actual = (target.get("company") or "").strip()
        label = f"row {row} is {actual!r} | {target.get('position')!r}"
        if not (expect_company or "").strip():
            die(f"--row needs --expect-company. Right now {label}.",
                EXIT_REFUSED,
                fix=f"prefer the stable key (--link, or --company/--position); a row "
                    f"number goes stale the moment anything is inserted above it. "
                    f"If you really mean this row: --expect-company {actual!r}")
        if not company_matches(expect_company, actual):
            die(f"row {row} is NOT {expect_company!r} -- {label}.\n"
                f"  The tracker has almost certainly shifted under a row number you "
                f"read earlier (new jobs insert at the top).",
                EXIT_REFUSED,
                fix="re-read the row with query.py, then match by --company/--link "
                    "instead of --row")
        return target
    if link:
        lk = link.strip()
        hits = [r for r in rows if (r.get("link") or "").strip() == lk]
        if not hits:
            die(f"link not found: {lk}", EXIT_REFUSED)
    elif company:
        hits = [r for r in rows if company_matches(company, r.get("company"))
                and position_matches(position, r.get("position"))]
        if not hits:
            die(f"no row matches company={company!r}"
                + (f" position={position!r}" if position else ""), EXIT_REFUSED)
    else:
        die("pass --link, --row, or --company", EXIT_USAGE)
    if len(hits) > 1:
        listing = "\n".join(f"    row {r['_row']}: {r.get('company')} | {r.get('position')}"
                            for r in hits[:8])
        die(f"{len(hits)} rows match:\n{listing}", EXIT_REFUSED,
            fix="disambiguate with --row or --link")
    return hits[0]


def plan_sheet_writes(jobs: list[dict], existing, *,
                      default_status: str = "New", mode: str = "patch") -> dict:
    """Decide, per job, whether to update an existing row or append a new one.
    Pure, no network.

    `existing` is either the {link: row_number} map from read_existing_links or
    the list of row dicts from read_existing_rows. Prefer the rows: they also let
    a LINK-LESS job match an existing link-less row on (company, position).
    Without that, `job_dedup_value` returned None and the job fell through to
    `appends` unconditionally, inserting a fresh duplicate on every single run.

    `mode="patch"` (default) emits only the cells the job carries, so enriching
    one field cannot blank the other sixteen. `mode="replace"` rewrites the whole
    row, for a deliberate overwrite.
    """
    if isinstance(existing, dict):
        link_to_row, rows = dict(existing), []
    else:
        rows = list(existing or [])
        link_to_row = {}
        for r in rows:
            lk = (r.get("link") or "").strip()
            if lk:
                link_to_row.setdefault(lk, r["_row"])
    blank_to_row = {identity_key(r): r["_row"]
                    for r in rows if not (r.get("link") or "").strip()}

    updates: list[tuple[int, dict[int, Any]]] = []
    appends: list[list] = []
    at_link: dict[str, int] = {}      # link -> index within `appends`
    at_blank: dict[tuple, int] = {}

    def _update_cells(job: dict) -> dict[int, Any]:
        if mode == "replace":
            row = job_to_row(job, default_status=default_status)
            return dict(enumerate(row))
        return job_to_cells(job, default_status=None)   # never restate status

    for job in jobs:
        key = job_dedup_value(job)
        if key is not None:
            if key in link_to_row:
                updates.append((link_to_row[key], _update_cells(job)))
            elif key in at_link:
                appends[at_link[key]] = job_to_row(job, default_status=default_status)
            else:
                at_link[key] = len(appends)
                appends.append(job_to_row(job, default_status=default_status))
            continue
        bkey = identity_key(job)
        if bkey in blank_to_row:
            updates.append((blank_to_row[bkey], _update_cells(job)))
        elif bkey in at_blank:
            appends[at_blank[bkey]] = job_to_row(job, default_status=default_status)
        else:
            at_blank[bkey] = len(appends)
            appends.append(job_to_row(job, default_status=default_status))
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


def read_values(service, sheet_id: str, tab: str, a1: str) -> list[list]:
    """`values.get` on `<tab>!<a1>`, with a legible error when the tab is gone.

    Renaming the tracker tab in the Sheets UI used to surface as a raw
    googleapiclient `HttpError 400 ... Unable to parse range`, which reads like
    an auth or API fault rather than "the tab you configured no longer exists".
    Every tracker read goes through here, so a rename names itself and prints
    the tabs that DO exist alongside the setting to change.
    """
    from googleapiclient.errors import HttpError  # lazy, see module docstring
    try:
        resp = (service.spreadsheets().values()
                .get(spreadsheetId=sheet_id, range=f"{tab}!{a1}").execute())
    except HttpError as exc:
        if exc.resp.status != 400 or b"Unable to parse range" not in exc.content:
            raise
        meta = service.spreadsheets().get(spreadsheetId=sheet_id).execute()
        titles = [s["properties"]["title"] for s in meta.get("sheets", [])]
        die(f"tab {tab!r} is not in spreadsheet {sheet_id}. Tabs present: "
            f"{', '.join(repr(t) for t in titles)}.", EXIT_ENV,
            fix="set JOB_TRACKER_TAB in .env to the tab's current name (or pass "
                "--tab), or rename the tab back in Sheets")
    return resp.get("values", [])


def read_existing_links(service, sheet_id: str, tab: str = DEFAULT_TAB) -> dict[str, int]:
    """Map link -> 1-based row number for rows already in the sheet. Reads only
    the link column. Row 1 is the header; data starts at row 2."""
    col = _col_letter(LINK_COL_INDEX)
    rows = read_values(service, sheet_id, tab, f"{col}2:{col}")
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
    rows = read_values(service, sheet_id, tab, f"A2:{last_col}")
    keys = [k for _, k in COLUMNS]
    out: list[dict] = []
    for i, row in enumerate(rows, start=2):
        rec = {keys[j]: (row[j] if j < len(row) else "") for j in range(len(keys))}
        rec["_row"] = i
        out.append(rec)
    return out


def ensure_header(service, sheet_id: str, tab: str, header: list[str],
                  *, strict: bool = True) -> bool:
    """Write the header only when row 1 is EMPTY. Refuse when it differs.

    This used to relabel row 1 on any mismatch while leaving the data below
    untouched. Every other tool addresses cells positionally from COLUMNS, so a
    tab whose column order had drifted would be silently relabelled and then
    written into the wrong columns from then on. A mismatch means the code and
    the sheet disagree about the schema; that is a stop, not a repair.
    """
    resp = (service.spreadsheets().values()
            .get(spreadsheetId=sheet_id, range=f"{tab}!1:1").execute())
    current = resp.get("values", [])
    row1 = current[0] if current else []
    if row1 == header:
        return False
    # An APPENDED column is the one schema change that is safe to apply: every
    # existing cell keeps its position, so the sheet's row 1 is a strict prefix
    # of the code's header. Write only the new tail cells, never relabel a cell
    # that already exists. Anything else is still a stop.
    if row1 and header[:len(row1)] == row1 and len(header) > len(row1):
        start = _col_letter(len(row1))
        service.spreadsheets().values().update(
            spreadsheetId=sheet_id, range=f"{tab}!{start}1", valueInputOption="RAW",
            body={"values": [header[len(row1):]]}).execute()
        return True
    if row1 and strict:
        diff = [f"    col {_col_letter(i)}: sheet={a!r} code={b!r}"
                for i, (a, b) in enumerate(zip_longest(row1, header)) if a != b]
        die(f"header mismatch in {tab!r}: the sheet and COLUMNS disagree.\n"
            + "\n".join(diff), EXIT_REFUSED,
            fix="reconcile the tab with tools/_sheets.py COLUMNS before writing")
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
        # One A1 range per CHANGED cell, not one per row: writing the whole row
        # back is what blanked every column the caller did not supply.
        data = []
        for r, cells in updates:
            if isinstance(cells, list):          # legacy full-row shape
                data.append({"range": f"{tab}!A{r}", "values": [cells]})
                continue
            for ci, val in sorted(cells.items()):
                data.append({"range": f"{tab}!{_col_letter(ci)}{r}", "values": [[val]]})
        if data:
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
