"""Repo-wide conventions, asserted rather than hoped for.

Each of these encodes a specific thing that went wrong once and would otherwise
be free to come back.
"""
from __future__ import annotations

import re
import sys

from conftest import REPO_ROOT, TOOLS, tool_scripts

sys.path.insert(0, str(TOOLS))

DOCS = sorted(REPO_ROOT.glob("workflows/*.md"))

# Tools an SOP need not name: shared libraries have no CLI, doctor/preflight are
# onboarding, and the archive is deliberately out of the routing table.
UNDOCUMENTED_OK = {
    "tools/doctor.py",                       # onboarding, named in SETUP.md
    "tools/_archive/migrate_sheet1_to_v2.py",  # archived on purpose
    "tools/scraping/preflight_check.py",     # named in SETUP.md
    "tools/scraping/create_profile.py",      # one-off AdsPower setup
    "tools/apply/probe_combobox.py",         # debugging aid for adapter authors
    "tools/apply/select_yesno.py",           # internal helper of the apply flow
}


def test_every_tool_is_named_by_some_workflow():
    """A tool no SOP mentions is one the agent will not find, and will
    reimplement inline. consider_search.py, render_cv_docx.py and merge_pdfs.py
    were all invisible to the workflow layer."""
    text = "\n".join(p.read_text(encoding="utf-8") for p in DOCS)
    missing = []
    for p in tool_scripts():
        rel = str(p.relative_to(REPO_ROOT))
        if rel in UNDOCUMENTED_OK:
            continue
        if rel not in text and p.name not in text:
            missing.append(rel)
    assert not missing, (
        "no workflow mentions these tools; add them to an SOP or to "
        "UNDOCUMENTED_OK with a reason:\n  " + "\n  ".join(missing))


def test_destructive_tools_expose_confirm_and_dry_run():
    """README invariant #3, machine-checked."""
    for rel in ("tools/tracker/delete_row.py", "tools/tracker/delete_column.py",
                "tools/_archive/migrate_sheet1_to_v2.py"):
        src = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert '"--confirm"' in src, f"{rel} deletes data with no --confirm gate"
        assert '"--dry-run"' in src, f"{rel} has no --dry-run"


def test_the_silent_drop_pattern_never_returns():
    """`data.get("jobs", []) if isinstance(data, dict) else data` is the unwrap
    that made a bare single-job dict evaporate to [] with no error. _jobio.load_jobs
    exists precisely so nobody hand-rolls it again."""
    offenders = []
    for p in tool_scripts() + [TOOLS / "_jobio.py"]:
        src = p.read_text(encoding="utf-8")
        if p.name == "_jobio.py":
            continue
        if re.search(r'\.get\(\s*["\']jobs["\']\s*,\s*\[\]\s*\)\s*if\s+isinstance', src):
            offenders.append(str(p.relative_to(REPO_ROOT)))
    assert not offenders, (
        "use _jobio.load_jobs instead of hand-rolling the envelope unwrap:\n  "
        + "\n  ".join(offenders))


def test_no_bare_load_dotenv_under_tools():
    """A bare load_dotenv() resolves .env against the CWD when __main__ has no
    __file__, i.e. whenever a tool is driven via `python - <<EOF`."""
    import ast
    offenders = []
    for p in TOOLS.rglob("*.py"):
        if "__pycache__" in p.parts or p.name == "_cli.py":
            continue
        # AST, not grep: this file's own docstring names the bug it prevents, and
        # a regex cannot tell a mention from a call.
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "load_dotenv"
                    and not node.args):
                offenders.append(f"{p.relative_to(REPO_ROOT)}:{node.lineno}")
    assert not offenders, "use _cli.load_env():\n  " + "\n  ".join(offenders)


def test_the_status_taxonomies_agree():
    """There were three, and they disagreed: 8 selectable statuses, 9 coloured
    ones, and 5 known to the status setter, with a different yellow for Applied
    depending on which tool painted the row."""
    import _sheets as S
    sys.path.insert(0, str(TOOLS / "tracker"))
    import set_status_formatting as F
    import set_status_validation as V
    import sheets_set_status as SS

    assert list(V.CANONICAL_STATUSES) == list(S.CANONICAL_STATUSES)
    assert [s for s, _ in F.STATUS_FILLS] == list(S.CANONICAL_STATUSES)
    assert {k.lower() for k in S.CANONICAL_STATUSES} == set(SS.STATUS_COLORS)
    assert SS.STATUS_COLORS["applied"] == S.STATUS_FILLS["Applied"], (
        "the same status must get the same colour whichever tool sets it")


def test_the_artifact_path_shape_is_defined_in_one_place():
    import _sheets as S
    for state in ("1_pending", "2_active", "3_closed"):
        assert S.CV_ARTIFACT_RE.match(f"output/{state}/Northgate_PartII/CV.pdf"), state
    # sent/ was retired on 2026-11-25: readable by the migration, never writable
    assert not S.CV_ARTIFACT_RE.match("output/sent/Northgate_PartII/CV.pdf")
    # the pre-2026-07-31 flat form must now be REFUSED, not merely unconventional
    assert not S.CV_ARTIFACT_RE.match("output/Northgate_PartII/CV.pdf")
    assert not S.CV_ARTIFACT_RE.match("output/archive/Northgate_PartII/CV.pdf")
    assert not S.CV_ARTIFACT_RE.match("output/2_active/Northgate_PartII")
    assert not S.CV_ARTIFACT_RE.match("Northgate_PartII (Part II)")


def test_row_selecting_tools_offer_the_same_selectors():
    """set_fields, sheets_set_status and delete_row all resolve a row through the
    same find_row, so they must accept the same ways of naming one. They did not:
    sheets_set_status had no --row, though find_row supports it and query.py
    prints row numbers, so the obvious follow-up to a query failed on the tool."""
    selectors = ("--link", "--row", "--company", "--position")
    missing = []
    for rel in ("tools/tracker/set_fields.py", "tools/tracker/sheets_set_status.py",
                "tools/tracker/delete_row.py"):
        src = (REPO_ROOT / rel).read_text(encoding="utf-8")
        missing += [f"{rel} has no {s}" for s in selectors if f'"{s}"' not in src]
    assert not missing, "\n  " + "\n  ".join(missing)


# Gmail send endpoints, and the stdlib route an inline workaround would reach for.
# `drafts().send` is listed separately from `messages().send` because it is the
# easy one to add by accident: it sits one method away from the draft creation
# this repo DOES do, reads as a natural completion of it, and would turn the
# outreach tools from "prepares mail" into "sends mail on their behalf".
_SEND_CALLS = re.compile(
    r"messages\(\)\s*\.\s*send|drafts\(\)\s*\.\s*send|\.send\(\s*userId"
    r"|import\s+smtplib|smtplib\.|SMTP_SSL\(|\.sendmail\(")


def test_no_tool_ever_sends_email():
    """README invariant #1, machine-checked for the mail half.

    "The agent drafts, the human sends" is the same promise as "the agent fills
    the form, the human submits", and prose is what it was before Phase 6 made it
    a tool boundary. The scope the token carries (gmail.compose) permits sending,
    because Google publishes no drafts-only scope, so the ONLY thing standing
    between this repo and an agent that mails strangers on the user's behalf is
    that no code does it. That is worth an assertion rather than a convention.
    """
    offenders = []
    for p in tool_scripts() + sorted(TOOLS.glob("_*.py")):
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue          # a comment saying "never send" is the point
            if _SEND_CALLS.search(line):
                offenders.append(f"{p.relative_to(REPO_ROOT)}:{n}: {line.strip()[:100]}")
    assert not offenders, (
        "a tool sends email. Outreach tools create a DRAFT and stop; the human "
        "sends. See workflows/README.md invariant #1:\n  " + "\n  ".join(offenders))


def test_the_outreach_statuses_are_defined_once_and_disjoint_from_the_tracker():
    """The two vocabularies must not overlap.

    A shared word would be read as a shared meaning by whoever next looks at a
    row: an "Applied" on the Outreach tab implies a package and an application
    that do not exist, and the reconciliation between the tabs would then be
    ambiguous in exactly the cases that matter.
    """
    import _sheets as S
    sys.path.insert(0, str(TOOLS / "outreach"))
    import _outreach as O

    assert not (set(O.OUTREACH_STATUSES) & set(S.CANONICAL_STATUSES)), (
        "outreach and tracker statuses overlap: "
        f"{sorted(set(O.OUTREACH_STATUSES) & set(S.CANONICAL_STATUSES))}")
    assert O.OPEN_STATUSES <= set(O.OUTREACH_STATUSES)
    assert O.CLOSED_STATUSES <= set(O.OUTREACH_STATUSES)
    assert not (O.OPEN_STATUSES & O.CLOSED_STATUSES)
    # The tabs must not share a schema either: same-named columns in a different
    # order is the shape that survives ensure_header and then writes into the
    # wrong cells.
    assert O.build_header() != S.build_header()


def test_the_status_to_state_partition_is_total():
    """Adding a tenth status must fail here until it is placed in pending, active
    or closed, rather than silently defaulting and stranding packages."""
    import _sheets as S
    parts = (S.PENDING_STATUSES, S.ACTIVE_STATUSES, S.CLOSED_STATUSES)
    assert set().union(*parts) == set(S.CANONICAL_STATUSES)
    assert sum(len(p) for p in parts) == len(S.CANONICAL_STATUSES), "overlap"
    assert set(S.PACKAGE_STATES) == {"1_pending", "2_active", "3_closed"}


def test_each_status_lands_in_the_folder_a_person_expects():
    """pending/ is the worklist, active/ is what is still live, closed/ is the
    archive. A withdrawn-before-sending package used to stay in pending/ because
    the old sent/ folder meant 'an employer received this'; that is now the
    furthest_stage column's job, so every finished role leaves the worklist."""
    import _sheets as S
    for status in ("New", "Interested", "", None, "Shortlisted"):
        assert S.state_for_status(status) == "1_pending", status
    for status in ("Applied", "Interview", "Offer"):
        assert S.state_for_status(status) == "2_active", status
    for status in ("Rejected", "Ghosted", "Withdrawn", "Closed"):
        assert S.state_for_status(status) == "3_closed", status
