"""Pure logic of the Outreach tab: schema, dedup, cadence, validation.

No network. Every function here decides something that would otherwise be decided
by whoever last edited a spreadsheet by hand.
"""
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from outreach import _outreach as O  # noqa: E402


def test_header_matches_the_column_keys():
    assert O.build_header() == [h for h, _ in O.OUTREACH_COLUMNS]
    assert O.OUTREACH_KEYS == [k for _, k in O.OUTREACH_COLUMNS]
    assert len(set(O.OUTREACH_KEYS)) == len(O.OUTREACH_KEYS), "duplicate column key"


def test_company_is_the_dedup_key_and_survives_spelling_drift():
    assert O.outreach_key("Cross Works") == O.outreach_key("Crossworks")
    assert O.outreach_key("Fairhaven Studio Ltd") == O.outreach_key("Fairhaven Studio")


def test_a_name_made_only_of_boilerplate_does_not_collapse_to_empty():
    """normalise_company strips 'studio', 'design', 'architects'. Two firms whose
    names are ONLY those words would both key to "" and the second would silently
    patch the first's row."""
    a, b = O.outreach_key("Design Studio"), O.outreach_key("The Architects")
    assert a and b, "a stripped-to-nothing name must still produce a key"
    assert a != b


def test_patch_never_restates_status():
    """Re-running the target build must not walk a live conversation backwards."""
    existing = [{"company": "Crossworks", "status": "Sent", "_row": 4}]
    plan = O.plan_outreach_writes(
        [{"company": "Cross Works", "email": "hi@crossworks.example.com"}], existing)
    assert plan["appends"] == []
    assert len(plan["updates"]) == 1
    row, cells = plan["updates"][0]
    assert row == 4
    assert O.STATUS_COL_INDEX not in cells, "patch restated Status"


def test_patch_touches_only_the_keys_supplied():
    existing = [{"company": "Crossworks", "status": "Sent", "_row": 4}]
    _, cells = O.plan_outreach_writes(
        [{"company": "Crossworks", "email": "a@b.com"}], existing)["updates"][0]
    email_col = O.OUTREACH_KEYS.index("email")
    assert set(cells) == {email_col}


def test_a_new_firm_appends_with_the_default_status():
    plan = O.plan_outreach_writes([{"company": "New Studio"}], [])
    assert not plan["updates"] and len(plan["appends"]) == 1
    assert plan["appends"][0][O.STATUS_COL_INDEX] == "Identified"


def test_a_duplicate_inside_one_batch_becomes_one_row():
    plan = O.plan_outreach_writes(
        [{"company": "Aitch"}, {"company": "Aitch", "email": "x@aitch.example.com"}], [])
    assert len(plan["appends"]) == 1
    assert "x@aitch.example.com" in plan["appends"][0]


def test_replace_mode_rewrites_the_whole_row():
    existing = [{"company": "Crossworks", "status": "Sent", "_row": 4}]
    _, cells = O.plan_outreach_writes(
        [{"company": "Crossworks", "status": "Cold"}], existing,
        mode="replace")["updates"][0]
    assert len(cells) == len(O.OUTREACH_COLUMNS)
    assert cells[O.STATUS_COL_INDEX] == "Cold"


@pytest.mark.parametrize("key,value,ok", [
    ("status", "Sent", True),
    ("status", "Applied", False),          # a TRACKER status, not an outreach one
    ("status", "sent", False),             # case matters; the dropdown is exact
    ("last_contact", "2026-08-14", True),
    ("last_contact", "14/08/2026", False),
    ("email", "studio@fairhaven.co.uk", True),
    ("email", "studio at fairhaven", False),
    ("website", "fairhaven.co.uk", False),    # needs a scheme, so urljoin behaves
    ("website", "https://fairhaven.co.uk", True),
    ("followups", "2", True),
    ("followups", "-1", False),
    ("notes", "anything at all", True),
])
def test_field_validation(key, value, ok):
    assert (O.validate_field(key, value) is None) is ok


def test_blanking_a_cell_is_always_allowed():
    for key in O.OUTREACH_KEYS:
        assert O.validate_field(key, "") is None


# ------------------------------------------------------------------ cadence
def test_the_cadence_schedules_two_nudges_then_stops():
    cfg = {"cadence": {"first_followup_days": 7, "second_followup_days": 14,
                       "max_followups": 2}}
    sent = date(2026, 8, 14)
    assert O.next_followup_date(sent, 0, cfg) == "2026-08-21"
    assert O.next_followup_date(sent, 1, cfg) == "2026-08-28"
    assert O.next_followup_date(sent, 2, cfg) is None, (
        "a spent cadence must return no date; that is what removes the row from "
        "the worklist by construction rather than by anyone deciding to stop")


def test_cadence_falls_back_to_defaults_when_config_is_absent_or_partial():
    assert O.cadence({}) == {"first_followup_days": 7, "second_followup_days": 14,
                             "max_followups": 2}
    assert O.cadence({"cadence": {"max_followups": 1}})["first_followup_days"] == 7
    assert O.cadence({"cadence": {"nonsense": 3}}).get("nonsense") is None


# ------------------------------------------------------------ target loading
def test_load_targets_accepts_a_list_or_an_envelope(tmp_path):
    import json
    flat = tmp_path / "a.json"
    flat.write_text(json.dumps([{"company": "X"}]))
    wrapped = tmp_path / "b.json"
    wrapped.write_text(json.dumps({"targets": [{"company": "X"}]}))
    assert O.load_targets(flat) == O.load_targets(wrapped)


def test_load_targets_refuses_shapes_it_does_not_recognise(tmp_path):
    """The silent-drop pattern, refused. A dict with no `targets` key used to be
    the shape that evaporated to [] and reported a successful run of nothing."""
    import json
    from _cli import CliError

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"firms": [{"company": "X"}]}))
    with pytest.raises(CliError):
        O.load_targets(bad)

    nameless = tmp_path / "nameless.json"
    nameless.write_text(json.dumps([{"website": "https://x.com"}]))
    with pytest.raises(CliError):
        O.load_targets(nameless)


# ------------------------------------------------------------- tracker_link
def test_tracker_link_is_a_column_appended_at_the_end():
    """Appended, not inserted: read_outreach_rows maps cells POSITIONALLY, so a
    column added in the middle would shift every existing row. Appending it
    means the one-time fix for an old sheet is one new header cell, not a
    reshuffle."""
    assert O.OUTREACH_KEYS[-1] == "tracker_link"
    assert O.OUTREACH_COLUMNS[-1] == ("Tracker Link", "tracker_link")


def test_tracker_link_joins_the_two_tabs_by_value_not_by_row():
    """The field holds the TRACKER row's link cell verbatim; it is not this
    row's own identity (that is still `company`), so writing it must not touch
    Status or any other cell already on the row."""
    existing = [{"company": "Crossworks", "status": "Sent", "_row": 4}]
    _, cells = O.plan_outreach_writes(
        [{"company": "Crossworks",
          "tracker_link": "https://example.com/jobs/crossworks-1"}],
        existing)["updates"][0]
    link_col = O.OUTREACH_KEYS.index("tracker_link")
    assert set(cells) == {link_col}
    assert cells[link_col] == "https://example.com/jobs/crossworks-1"


@pytest.mark.parametrize("value,ok", [
    ("https://example.com/jobs/1", True),
    ("http://fixture.co.uk/jobs/1", True),
    ("example.com/jobs/1", False),         # needs a scheme, same rule as website
    ("", True),                            # blanking is always allowed
])
def test_tracker_link_validation(value, ok):
    assert (O.validate_field("tracker_link", value) is None) is ok


def test_upsert_target_fields_include_tracker_link():
    """The CLI's field allowlist has to grow with the schema, or --tracker-link
    on the command line would parse and then silently never reach the sheet."""
    from outreach import upsert_target as U

    assert "tracker_link" in U._FIELDS
