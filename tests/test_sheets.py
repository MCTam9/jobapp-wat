"""Unit tests for the pure helpers in tools/_sheets.py — no network."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import _sheets  # noqa: E402


def test_header_matches_columns():
    h = _sheets.build_header()
    assert h[0] == "Company"
    assert h[_sheets.LINK_COL_INDEX] == "Link"
    assert h[-1] == "Furthest Stage"     # appended 2026-08-19; Notes is now h[-2]
    assert h[-2] == "Notes"


def test_furthest_stage_never_regresses_on_an_outcome():
    """The bug this column exists for: Interview -> Rejected must keep Interview,
    or the Dashboard's interview rate counts only rows still live."""
    assert _sheets.advance_stage("Interview", "Rejected") == "Interview"
    assert _sheets.advance_stage("Offer", "Applied") == "Offer"
    assert _sheets.advance_stage("Applied", "Interview") == "Interview"


def test_an_outcome_implies_the_stage_it_presupposes():
    """You cannot be rejected by an employer you never applied to. Withdrawn and
    Closed imply nothing: either can happen before an application goes out."""
    assert _sheets.advance_stage("", "Rejected") == "Applied"
    assert _sheets.advance_stage("", "Ghosted") == "Applied"
    assert _sheets.advance_stage("", "Closed") == ""
    assert _sheets.advance_stage("", "Withdrawn") == ""


def test_reached_is_inclusive_of_later_stages():
    assert _sheets.reached("Offer", "Interview")
    assert _sheets.reached("Interview", "Interview")
    assert not _sheets.reached("Applied", "Interview")
    assert not _sheets.reached("", "Applied")


def test_job_to_row_defaults_status():
    job = {"company": "Arup", "position": "Computational Designer",
           "location": "London, UK", "link": "https://x/1", "source": "LinkedIn"}
    row = _sheets.job_to_row(job)
    assert row[0] == "Arup"
    assert row[3] == "New"                       # status default
    assert row[_sheets.LINK_COL_INDEX] == "https://x/1"


def test_no_city_column():
    # City was retired (London-only): Location holds the office address instead.
    assert "city" not in {k for _, k in _sheets.COLUMNS}
    assert _sheets.build_header()[5] == "Location"


def test_job_to_row_respects_explicit_status():
    row = _sheets.job_to_row({"link": "y", "status": "Applied"})
    assert row[3] == "Applied"


def test_plan_appends_new_and_updates_existing():
    jobs = [
        {"company": "A", "link": "https://x/1"},   # new
        {"company": "B", "link": "https://x/2"},   # existing -> update row 5
    ]
    existing = {"https://x/2": 5}
    plan = _sheets.plan_sheet_writes(jobs, existing)
    assert len(plan["appends"]) == 1
    assert plan["appends"][0][0] == "A"
    row, cells = plan["updates"][0]
    assert row == 5
    assert cells[0] == "B"                          # {column index: value}


def test_plan_folds_duplicate_links_in_one_batch():
    jobs = [{"company": "A", "link": "dup"}, {"company": "A2", "link": "dup"}]
    plan = _sheets.plan_sheet_writes(jobs, {})
    assert len(plan["appends"]) == 1
    assert plan["appends"][0][0] == "A2"          # last write wins


def test_col_letter():
    assert _sheets._col_letter(0) == "A"
    assert _sheets._col_letter(16) == "Q"
    assert _sheets._col_letter(26) == "AA"


def test_execute_inserts_new_rows_at_top():
    """New rows are inserted under the header (newest-first), not appended."""
    from unittest.mock import MagicMock
    service = MagicMock()
    service.spreadsheets().get().execute.return_value = {
        "sheets": [{"properties": {"title": "Tracker v2", "sheetId": 7}}]}
    plan = {"updates": [], "appends": [["A"] * 18, ["B"] * 18]}
    _sheets.execute_sheet_writes(service, "sid", "Tracker v2", plan)

    # Two batchUpdate calls: [0] insert rows, [1] paint them white.
    calls = service.spreadsheets().batchUpdate.call_args_list
    ins = calls[0].kwargs["body"]["requests"][0]["insertDimension"]
    assert ins["range"]["startIndex"] == 1            # under the header
    assert ins["range"]["endIndex"] == 3              # 1 + 2 new rows
    assert ins["inheritFromBefore"] is False          # stay uncoloured
    white = calls[1].kwargs["body"]["requests"][0]["repeatCell"]
    assert white["range"]["endRowIndex"] == 3         # whitens the 2 new rows
    assert white["cell"]["userEnteredFormat"]["backgroundColor"] == {"red": 1, "green": 1, "blue": 1}
    assert service.spreadsheets().values().update.call_args.kwargs["range"] == "Tracker v2!A2"
    assert not service.spreadsheets().values().append.called


def test_execute_append_mode_appends_at_bottom():
    from unittest.mock import MagicMock
    service = MagicMock()
    plan = {"updates": [], "appends": [["A"] * 18]}
    _sheets.execute_sheet_writes(service, "sid", "Tracker v2", plan, prepend=False)
    service.spreadsheets().values().append.assert_called()
    assert not service.spreadsheets().batchUpdate.called


# --------------------------------------------------------------------------- #
# Patch-on-update. workflows/track_application.md prescribes "build a small JSON
# with the same link plus the fields to update, and upsert again" — which, when
# an update rewrote all 17 cells, blanked Sector/Salary/Notes/Applied AND reset
# an Applied row to New, whereupon the conditional-format rules repainted it
# white. The prescribed workflow was destroying data.
# --------------------------------------------------------------------------- #
_STATUS = _sheets.STATUS_COL_INDEX


def _cells_for(job, existing_row=7):
    plan = _sheets.plan_sheet_writes([job], {job["link"]: existing_row})
    return plan["updates"][0][1]


def test_update_touches_only_the_supplied_fields():
    cells = _cells_for({"link": "https://x/9", "salary": "£90,000+"})
    salary_col = next(i for i, (_, k) in enumerate(_sheets.COLUMNS) if k == "salary")
    link_col = _sheets.LINK_COL_INDEX
    assert set(cells) == {salary_col, link_col}, (
        "an enrich-upsert must not emit cells the caller never supplied"
    )


def test_update_does_not_reset_an_applied_row_to_new():
    """The nastiest half of the bug: default_status was applied to UPDATES too."""
    cells = _cells_for({"link": "https://x/9", "salary": "£90,000+"})
    assert _STATUS not in cells, "status must be left alone unless explicitly carried"


def test_update_still_sets_status_when_explicitly_given():
    cells = _cells_for({"link": "https://x/9", "status": "Interview"})
    assert cells[_STATUS] == "Interview"


def test_explicit_empty_string_clears_a_cell():
    """Absent means 'leave alone'; present-but-empty means 'clear'. Without the
    distinction there would be no way to blank a stale note."""
    notes_col = next(i for i, (_, k) in enumerate(_sheets.COLUMNS) if k == "notes")
    cells = _cells_for({"link": "https://x/9", "notes": ""})
    assert notes_col in cells and cells[notes_col] == ""


def test_replace_mode_still_rewrites_the_whole_row():
    plan = _sheets.plan_sheet_writes([{"link": "https://x/9", "salary": "£1"}],
                                     {"https://x/9": 7}, mode="replace")
    assert len(plan["updates"][0][1]) == len(_sheets.COLUMNS)


def test_appends_still_get_the_default_status():
    plan = _sheets.plan_sheet_writes([{"company": "A", "link": "new"}], {})
    assert plan["appends"][0][_STATUS] == "New"


# --------------------------------------------------------------------------- #
# Blank-link jobs. job_dedup_value returns None for these, and the old planner
# sent every None straight to `appends` — so a hand-built enrichment JSON with no
# link inserted a brand-new duplicate row on every single run.
# --------------------------------------------------------------------------- #
def test_blank_link_job_matches_an_existing_blank_link_row():
    rows = [{"_row": 4, "company": "Smith & Newton", "position": "Part 2 Assistant", "link": ""}]
    plan = _sheets.plan_sheet_writes(
        [{"company": "smith & newton", "position": "part 2 assistant", "status": "Applied"}], rows)
    assert plan["appends"] == []
    assert plan["updates"][0][0] == 4


def test_blank_link_job_appended_only_once_within_a_batch():
    job = {"company": "Acme", "position": "Engineer"}
    plan = _sheets.plan_sheet_writes([dict(job), dict(job)], [])
    assert len(plan["appends"]) == 1


def test_blank_link_job_does_not_hijack_a_row_that_has_a_link():
    """Only link-less rows are candidates; otherwise a terse job could overwrite
    a properly-tracked row."""
    rows = [{"_row": 4, "company": "Acme", "position": "Engineer", "link": "https://x/1"}]
    plan = _sheets.plan_sheet_writes([{"company": "Acme", "position": "Engineer"}], rows)
    assert plan["updates"] == [] and len(plan["appends"]) == 1


# --------------------------------------------------------------------------- #
# ensure_header used to relabel row 1 on ANY mismatch while leaving the data
# below untouched. Every tool addresses cells positionally from COLUMNS, so a
# drifted tab would be silently relabelled and then written into the wrong
# columns from then on.
# --------------------------------------------------------------------------- #
def _svc_with_header(row1):
    from unittest.mock import MagicMock
    service = MagicMock()
    service.spreadsheets().values().get().execute.return_value = (
        {"values": [row1]} if row1 else {})
    return service


def test_ensure_header_refuses_a_mismatched_header():
    import _cli
    service = _svc_with_header(["Company", "WRONG", "Sector"])
    with pytest.raises(_cli.CliError) as e:
        _sheets.ensure_header(service, "sid", "Tracker v2", _sheets.build_header())
    assert e.value.code == _cli.EXIT_REFUSED
    assert "WRONG" in str(e.value), "the error must name the offending column"
    assert not service.spreadsheets().values().update.called, "it must write nothing"


def test_ensure_header_writes_when_row_one_is_empty():
    service = _svc_with_header(None)
    assert _sheets.ensure_header(service, "sid", "Tracker v2", _sheets.build_header()) is True


def test_ensure_header_extends_a_header_that_is_a_strict_prefix():
    """A column appended to COLUMNS moves no existing cell, so the sheet's row 1
    is a prefix of the code's header. That is the one drift that is safe to
    repair: write the new tail cells only, and leave every existing label alone."""
    header = _sheets.build_header()
    service = _svc_with_header(header[:-2])
    assert _sheets.ensure_header(service, "sid", "Tracker v2", header) is True
    call = service.spreadsheets().values().update.call_args.kwargs
    assert call["body"]["values"] == [header[-2:]]
    assert call["range"] == f"Tracker v2!{_sheets._col_letter(len(header) - 2)}1"


def test_ensure_header_still_refuses_a_prefix_with_a_relabelled_cell():
    header = _sheets.build_header()
    import _cli
    drifted = header[:-1]
    drifted[1] = "WRONG"
    service = _svc_with_header(drifted)
    with pytest.raises(_cli.CliError):
        _sheets.ensure_header(service, "sid", "Tracker v2", header)
    assert not service.spreadsheets().values().update.called


def test_ensure_header_is_a_noop_when_it_already_matches():
    service = _svc_with_header(_sheets.build_header())
    assert _sheets.ensure_header(service, "sid", "Tracker v2", _sheets.build_header()) is False
    assert not service.spreadsheets().values().update.called


def test_execute_writes_one_range_per_changed_cell():
    from unittest.mock import MagicMock
    service = MagicMock()
    plan = {"updates": [(7, {0: "Acme", 6: "£90k"})], "appends": []}
    _sheets.execute_sheet_writes(service, "sid", "Tracker v2", plan)
    body = service.spreadsheets().values().batchUpdate.call_args.kwargs["body"]
    ranges = sorted(d["range"] for d in body["data"])
    assert ranges == ["Tracker v2!A7", "Tracker v2!G7"], (
        "writing 'Tracker v2!A7' with a full row is what blanked the other columns"
    )


# --------------------------------------------------------------------------- #
# find_row: one matcher. There were three, with different semantics, so the same
# --company/--position could resolve to different rows in different tools --
# including the delete tool. Company matching was a naked substring test.
# --------------------------------------------------------------------------- #
ROWS = [
    {"_row": 2, "company": "Thomson Reuters", "position": "Data Engineer", "link": "https://x/1"},
    {"_row": 3, "company": "Skidmore, Owings & Merrill", "position": "Intermediate Designer",
     "link": "https://x/2"},
    {"_row": 4, "company": "Foster Wheeler", "position": "Engineer", "link": "https://x/3"},
    {"_row": 5, "company": "Smith & Newton Architects", "position": "Part 2 Architectural Assistant",
     "link": ""},
]


def test_company_match_is_anchored_not_substring():
    """A three-letter --company used to match any word containing those letters,
    and would have written to the wrong row silently. Here "ARC" sits inside
    "mARChmont" without being a token of it."""
    assert not _sheets.company_matches("ARC", "Marchmont Partners")
    assert _sheets.company_matches("Beacon", "Beacon Wheeler")      # a real token match
    assert _sheets.company_matches("Smith & Newton", "Smith & Newton Architects")


def test_find_row_by_link():
    assert _sheets.find_row(ROWS, link="https://x/2")["_row"] == 3


def test_find_row_position_containment_is_bidirectional():
    """Tracker titles are often abbreviated relative to the advert, and vice versa."""
    assert _sheets.find_row(ROWS, company="Smith & Newton", position="Part 2")["_row"] == 5
    assert _sheets.find_row(
        ROWS, company="Smith & Newton",
        position="Part 2 Architectural Assistant (Part III support)")["_row"] == 5


def test_find_row_no_match_is_refused_not_guessed():
    import _cli
    with pytest.raises(_cli.CliError) as e:
        _sheets.find_row(ROWS, company="Nonesuch")
    assert e.value.code == _cli.EXIT_REFUSED


def test_find_row_ambiguous_lists_the_candidates():
    import _cli
    rows = ROWS + [{"_row": 9, "company": "Thomson Reuters", "position": "Data Engineer II",
                    "link": "https://x/9"}]
    with pytest.raises(_cli.CliError) as e:
        _sheets.find_row(rows, company="Thomson Reuters", position="Data Engineer")
    assert e.value.code == _cli.EXIT_REFUSED
    assert "row 2" in str(e.value) and "row 9" in str(e.value)


# --------------------------------------------------------------------------- #
# A row number is not a stable key. sheets_upsert_job inserts at row 2 to keep
# the tracker newest-first, so every row below shifts DOWN. On 14/08/2026 a row
# number read before an upsert was used after it, and an Atelier DB note landed
# on the Amazon row, destroying its notes. The write succeeded, so nothing
# surfaced it. These tests make the tool refuse instead.
# --------------------------------------------------------------------------- #
def test_row_alone_is_refused_because_row_numbers_shift():
    import _cli
    with pytest.raises(_cli.CliError) as e:
        _sheets.find_row(ROWS, row=4)
    assert e.value.code == _cli.EXIT_REFUSED
    # Name the occupant, so the fix is visible without a second query.
    assert "Foster Wheeler" in str(e.value)


def test_row_with_wrong_expect_company_is_refused():
    """The shift case: caller believes row 4 is Thomson Reuters; it is not."""
    import _cli
    with pytest.raises(_cli.CliError) as e:
        _sheets.find_row(ROWS, row=4, expect_company="Thomson Reuters")
    assert e.value.code == _cli.EXIT_REFUSED
    assert "Foster Wheeler" in str(e.value)


def test_row_with_matching_expect_company_is_allowed():
    assert _sheets.find_row(ROWS, row=4, expect_company="Foster Wheeler")["_row"] == 4
    # Same anchored matcher as --company, so the tracker's fuller name still passes.
    assert _sheets.find_row(ROWS, row=5, expect_company="Smith & Newton")["_row"] == 5


def test_content_keys_need_no_expect_company():
    """--link and --company are content keys; nothing shifts them."""
    assert _sheets.find_row(ROWS, link="https://x/3")["_row"] == 4
    assert _sheets.find_row(ROWS, company="Foster")["_row"] == 4
