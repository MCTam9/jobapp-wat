"""Unit tests for the pure helpers in tools/_sheets.py — no network."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import _sheets  # noqa: E402


def test_header_matches_columns():
    h = _sheets.build_header()
    assert h[0] == "Company"
    assert h[_sheets.LINK_COL_INDEX] == "Link"
    assert h[-1] == "Notes"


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
    assert plan["updates"] == [(5, plan["updates"][0][1])]
    assert plan["updates"][0][1][0] == "B"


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
