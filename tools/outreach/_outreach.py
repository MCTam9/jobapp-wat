"""The Outreach tab: schema, statuses, and company-deduped writes.

WHY A SEPARATE TAB RATHER THAN A TENTH TRACKER STATUS. A cold-outreach target is
not a job application, and the tracker's invariants all assume it is. Tracker v2
keys on the job's link (a firm you have merely emailed has none), audits every
row for a non-blank Sector and Salary (a firm has no salary until it has a role),
requires every status to be placed in `output/pending/` or `output/sent/` (there
is no package to place), and keeps a dropdown, a colour rule and a dashboard
funnel in lockstep with the status list. Bending five invariants to represent
something that is not an application is how a schema stops meaning anything.

So: same spreadsheet, different tab, different status vocabulary. The two are
deliberately disjoint, and the crossing point is explicit — when a target replies
with a real role, the normal pipeline creates a Tracker v2 row (source
"Outreach") and the Outreach row is set to Converted. Artifacts, packages and
audits attach only to the tracker row. Nothing is tracked twice.

This module owns the schema and the pure write-planning; the I/O it needs is
already generic in `tools/_sheets.py` (`read_values`, `ensure_header`,
`execute_sheet_writes`), which is what makes the second tab cheap. `ensure_header`
refuses on a mismatch rather than relabelling, so a tracker tool pointed at this
tab by mistake stops instead of writing into the wrong columns.
"""
from __future__ import annotations

import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

_TOOLS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_TOOLS))
sys.path.insert(0, str(_TOOLS / "tracker"))
from _cli import EXIT_REFUSED, die  # noqa: E402
from _sheets import _col_letter, company_matches, read_values  # noqa: E402
from cross_reference import normalise_company  # noqa: E402

DEFAULT_OUTREACH_TAB = os.environ.get("JOB_OUTREACH_TAB", "Outreach")

# The Outreach tab's columns, in order. `company` (normalised) is the dedup key:
# outreach is addressed to a FIRM, not to a posting, and the same firm reached
# twice is one relationship, not two rows.
#
# `tracker_link` is the exception to "outreach has no link" in the module
# docstring above: it is not this row's own identity, it is a pointer AT a
# Tracker v2 row, written once a cold conversation becomes a real application
# (the warm path, workflows/tailor_application.md). It holds the tracker row's
# `link` cell verbatim, so the two tabs join on a value neither of them treats
# as its own key.
OUTREACH_COLUMNS: list[tuple[str, str]] = [
    ("Company", "company"),
    ("Sector", "sector"),
    ("Website", "website"),
    ("Email", "email"),
    ("Contact", "contact"),
    ("Status", "status"),
    ("Last Contact", "last_contact"),
    ("Next Follow-up", "next_followup"),
    ("Follow-ups", "followups"),
    ("Draft", "draft_id"),
    ("Source", "source"),
    ("Notes", "notes"),
    # Appended, not inserted: OUTREACH_COLUMNS is read positionally (A2:lastcol
    # in read_outreach_rows), so a column added in the middle would require
    # shifting every existing row's cells. Appending it means an existing sheet
    # needs one new header cell, ever, and no data moves. See workflows/outreach.md
    # for the one-time step; ensure_header refuses (exit 3, "header mismatch")
    # rather than relabelling a tab whose header has not been updated yet.
    ("Tracker Link", "tracker_link"),
]
OUTREACH_KEYS = [k for _, k in OUTREACH_COLUMNS]
STATUS_COL_INDEX = next(i for i, (_, k) in enumerate(OUTREACH_COLUMNS) if k == "status")
COMPANY_COL_INDEX = next(i for i, (_, k) in enumerate(OUTREACH_COLUMNS) if k == "company")

# The outreach lifecycle, which is a CONVERSATION rather than an application:
#   Identified  on the list, not yet written to
#   Drafted     a Gmail draft exists and is waiting for the user to read it
#   Sent        they sent it; the follow-up clock starts here
#   Replied     they answered (anything at all)
#   Meeting     a call or coffee is booked
#   Converted   became a real role; a Tracker v2 row now owns it
#   Declined    they said no, or said not now
#   Cold        the cadence ran out (two nudges, no answer). Not a failure: a
#               re-approach candidate for when there is something new to show.
OUTREACH_STATUSES = ["Identified", "Drafted", "Sent", "Replied", "Meeting",
                     "Converted", "Declined", "Cold"]

# Statuses where the conversation is live and a follow-up may be owed.
OPEN_STATUSES = {"Sent", "Replied", "Meeting"}
# Statuses that end the cadence. No tool should ever schedule a follow-up here.
CLOSED_STATUSES = {"Converted", "Declined", "Cold"}

DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def build_header() -> list[str]:
    return [h for h, _ in OUTREACH_COLUMNS]


def add_outreach_args(parser) -> None:
    """--sheet-id/--tab for the Outreach tab. Never defaults to the live id:
    argparse defaults print into --help (README invariant #4)."""
    parser.add_argument("--sheet-id", default=None,
                        help="tracker spreadsheet id (default: $JOB_TRACKER_SHEET_ID)")
    parser.add_argument("--tab", default=DEFAULT_OUTREACH_TAB,
                        help=f"outreach tab name (default: {DEFAULT_OUTREACH_TAB})")


def outreach_key(name: Any) -> str:
    """The dedup key for a firm name.

    Two deliberate differences from the tracker's `normalise_company`, which this
    builds on:

    Spaces are removed, so "Cross Works" and "Crossworks" are one firm. The
    tracker cannot afford that (it dedups jobs, and merging two firms would merge
    two different roles), but this tab holds one row per RELATIONSHIP, where the
    costly error runs the other way: two rows for one studio means emailing it
    twice, and studio names are written inconsistently everywhere they appear.

    And a name made ENTIRELY of boilerplate ("Design Studio") survives.
    normalise_company strips "studio", "design", "architects", which would leave
    such a firm keyed to the empty string, colliding with every other one.
    """
    key = normalise_company(str(name or ""))
    if not key:
        key = re.sub(r"[^a-z0-9]+", " ", str(name or "").lower()).strip()
    return key.replace(" ", "")


def _cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return "; ".join(str(v) for v in value)
    if isinstance(value, bool):
        return "yes" if value else ""
    return value


def target_to_cells(target: dict, *, default_status: str | None = None) -> dict[int, Any]:
    """{column index: cell} for the keys the target ACTUALLY carries.

    Same contract as _sheets.job_to_cells, and for the same reason: a key that is
    absent leaves its cell alone, a key present as "" clears it. Enriching one
    field must not blank the other eleven.
    """
    cells: dict[int, Any] = {}
    for i, (_, key) in enumerate(OUTREACH_COLUMNS):
        if key in target:
            cells[i] = _cell(target[key])
    if default_status is not None and not str(cells.get(STATUS_COL_INDEX, "")).strip():
        cells[STATUS_COL_INDEX] = _cell(default_status)
    return cells


def target_to_row(target: dict, *, default_status: str = "Identified") -> list:
    cells = target_to_cells(target, default_status=default_status)
    return [cells.get(i, "") for i in range(len(OUTREACH_COLUMNS))]


def plan_outreach_writes(targets: list[dict], existing: list[dict], *,
                         default_status: str = "Identified",
                         mode: str = "patch") -> dict:
    """Decide per target: patch an existing row, or append a new one. Pure.

    `mode="patch"` never restates Status, so re-running the target build cannot
    walk a `Sent` row back to `Identified` — the outreach equivalent of the bug
    that reset applied rows to New and repainted them white.
    """
    by_key: dict[str, int] = {}
    for r in existing or []:
        k = outreach_key(r.get("company"))
        if k:
            by_key.setdefault(k, r["_row"])

    updates: list[tuple[int, dict[int, Any]]] = []
    appends: list[list] = []
    at_new: dict[str, int] = {}

    for t in targets:
        key = outreach_key(t.get("company"))
        if key in by_key:
            if mode == "replace":
                cells = dict(enumerate(target_to_row(t, default_status=default_status)))
            else:
                cells = target_to_cells(t, default_status=None)
                # The Company cell is the identity that was just MATCHED, so
                # rewriting it can only ever change its spelling. Re-running the
                # build with a source that says "Cross Works" would otherwise
                # rename a row that says "Crossworks", and the name the user
                # recognises would churn with whichever source ran last.
                # Correcting a name is a deliberate act: set_fields.py.
                cells.pop(COMPANY_COL_INDEX, None)
            updates.append((by_key[key], cells))
        elif key in at_new:
            # A duplicate WITHIN one batch: last write wins, one row, not two.
            appends[at_new[key]] = target_to_row(t, default_status=default_status)
        else:
            at_new[key] = len(appends)
            appends.append(target_to_row(t, default_status=default_status))
    return {"updates": updates, "appends": appends}


def validate_field(key: str, value: str) -> str | None:
    """An error string, or None. Shared by set_fields and upsert so the tab cannot
    be populated with a status the query tool will not recognise."""
    v = str(value or "").strip()
    if not v:
        return None                                  # clearing a cell is legitimate
    if key == "status" and v not in OUTREACH_STATUSES:
        return f"not an outreach status. One of: {', '.join(OUTREACH_STATUSES)}"
    if key in ("last_contact", "next_followup") and not DATE_RE.fullmatch(v):
        return "must be a date (YYYY-MM-DD)"
    if key == "email" and not EMAIL_RE.match(v):
        return "must be an email address"
    if key == "followups":
        if not v.isdigit() or int(v) > 9:
            return "must be a small non-negative integer"
    if key in ("website", "tracker_link") and not v.startswith(("http://", "https://")):
        return "must be a URL (http:// or https://)"
    return None


CONFIG_PATH = _TOOLS.parent / "config" / "outreach.yaml"

_CADENCE_DEFAULTS = {"first_followup_days": 7, "second_followup_days": 14,
                     "max_followups": 2}


def load_config(path=None) -> dict:
    """config/outreach.yaml, or {} if it is absent. Never raises on absence: the
    cadence has working defaults, and a missing config should not stop a query."""
    p = Path(path) if path else CONFIG_PATH
    if not p.exists():
        return {}
    from _cli import read_yaml

    return read_yaml(p, "--config") or {}


def cadence(config: dict | None = None) -> dict:
    cfg = (config if config is not None else load_config()).get("cadence") or {}
    return {**_CADENCE_DEFAULTS,
            **{k: v for k, v in cfg.items() if k in _CADENCE_DEFAULTS}}


def next_followup_date(sent_on: "date", followups_done: int,
                       config: dict | None = None) -> "str | None":
    """The date the next nudge is due, or None when the cadence is spent.

    Two nudges then stop. Returning None rather than a far-future date is
    deliberate: "no date" is what the query tool reads as "this one is finished",
    so the cadence ends by construction instead of by anyone remembering.
    """
    c = cadence(config)
    if followups_done >= int(c["max_followups"]):
        return None
    gap = int(c["first_followup_days"] if followups_done == 0
              else c["second_followup_days"])
    return (sent_on + timedelta(days=gap)).isoformat()


def load_targets(path, what: str = "--input") -> list[dict]:
    """Read a targets file, accepting either a bare list or a {"targets": [...]}
    envelope, and REFUSING anything else.

    The refusal is the point. The same unwrap written inline as
    `data.get(...) if isinstance(data, dict) else data` is what made a single-item
    dict evaporate to an empty list with no error anywhere in the jobs pipeline
    (see _jobio.load_jobs, which exists for exactly this reason). A shape this
    function does not recognise is a bug worth stopping for, not an empty run.
    """
    from _cli import EXIT_USAGE, read_json

    data = read_json(path, what)
    if isinstance(data, dict):
        if "targets" not in data:
            die(f"{what} is a JSON object with no 'targets' key: {path}", EXIT_USAGE,
                fix="pass a list of targets, or an object shaped {\"targets\": [...]}")
        data = data["targets"]
    if not isinstance(data, list):
        die(f"{what} must be a list of targets (got {type(data).__name__}): {path}",
            EXIT_USAGE)
    bad = [i for i, t in enumerate(data) if not isinstance(t, dict)]
    if bad:
        die(f"{what}: entries {bad[:5]} are not objects", EXIT_USAGE)
    nameless = [i for i, t in enumerate(data) if not str(t.get("company") or "").strip()]
    if nameless:
        die(f"{what}: entries {nameless[:5]} have no 'company'", EXIT_USAGE,
            fix="every target needs a company name; it is the dedup key")
    return data


# -------------------------------------------------------------------- I/O
def read_outreach_rows(service, sheet_id: str, tab: str) -> list[dict]:
    """Every data row as a dict keyed by OUTREACH_KEYS, plus `_row`.

    A tab that does not exist yet reads as empty rather than raising: the first
    `build_targets` run happens before any tab exists, and "no targets yet" is a
    true answer to the question, not an error.
    """
    if not tab_exists(service, sheet_id, tab):
        return []
    last_col = _col_letter(len(OUTREACH_COLUMNS) - 1)
    rows = read_values(service, sheet_id, tab, f"A2:{last_col}")
    out: list[dict] = []
    for i, row in enumerate(rows, start=2):
        rec = {OUTREACH_KEYS[j]: (row[j] if j < len(row) else "")
               for j in range(len(OUTREACH_KEYS))}
        rec["_row"] = i
        if any(str(v).strip() for k, v in rec.items() if k != "_row"):
            out.append(rec)
    return out


def tab_exists(service, sheet_id: str, tab: str) -> bool:
    meta = service.spreadsheets().get(spreadsheetId=sheet_id).execute()
    return any(s.get("properties", {}).get("title") == tab
               for s in meta.get("sheets", []))


def ensure_outreach_tab(service, sheet_id: str, tab: str) -> bool:
    """Create the tab and its header if absent. Idempotent. True if it created one.

    Header writing goes through _sheets.ensure_header in STRICT mode, so a tab
    whose columns have drifted from OUTREACH_COLUMNS refuses the write instead of
    being relabelled and then addressed positionally from then on.
    """
    from _sheets import ensure_header

    created = False
    if not tab_exists(service, sheet_id, tab):
        service.spreadsheets().batchUpdate(
            spreadsheetId=sheet_id,
            body={"requests": [{"addSheet": {"properties": {"title": tab}}}]}).execute()
        created = True
    ensure_header(service, sheet_id, tab, build_header(), strict=True)
    return created


def find_outreach_row(rows: list[dict], *, company: str | None = None,
                      row: int | None = None) -> dict:
    """The one row matcher for this tab. Anchored company match (shared with the
    tracker), so --company SOM cannot land on "Thomson"."""
    if row:
        hits = [r for r in rows if r["_row"] == row]
        if not hits:
            die(f"row {row} is not on the {DEFAULT_OUTREACH_TAB} tab", EXIT_REFUSED)
        return hits[0]
    if not company:
        die("pass --company or --row", EXIT_REFUSED)
    hits = [r for r in rows if company_matches(company, r.get("company"))]
    if not hits:
        # Fall back to the dedup key: "Cross Works" should find "Crossworks".
        key = outreach_key(company)
        hits = [r for r in rows if outreach_key(r.get("company")) == key]
    if not hits:
        die(f"no outreach row for company={company!r}", EXIT_REFUSED,
            fix="add it first: python tools/outreach/upsert_target.py --company "
                f"{company!r} --website https://example.com")
    if len(hits) > 1:
        listing = "\n".join(f"    row {r['_row']}: {r.get('company')}" for r in hits[:8])
        die(f"{len(hits)} rows match:\n{listing}", EXIT_REFUSED,
            fix="disambiguate with --row")
    return hits[0]
