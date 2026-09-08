"""Unit + CLI tests for tools/tracker/worklist.py -- no network, no sheet writes."""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from tracker import worklist as wl  # noqa: E402

TODAY = date(2026, 9, 8)


# ------------------------------------------------------------------ date parsing
def test_parse_date_strict_accepts_iso():
    assert wl.parse_date_strict("2026-09-08") == date(2026, 9, 8)


def test_parse_date_strict_accepts_uk_slash_format():
    """The tracker writes Applied/Last Contact as DD/MM/YYYY."""
    assert wl.parse_date_strict("08/09/2026") == date(2026, 9, 8)


def test_parse_date_strict_rejects_blank_and_malformed():
    assert wl.parse_date_strict("") is None
    assert wl.parse_date_strict(None) is None
    assert wl.parse_date_strict("2026/09/08") is None
    assert wl.parse_date_strict("TBC") is None
    assert wl.parse_date_strict("Sept 8 2026") is None


# ------------------------------------------------------------------------ groups
def test_due_group_is_next_followup_on_or_before_today():
    rows = [
        {"_row": 2, "company": "Acme", "position": "Engineer",
         "status": "Interview", "next_followup": "2026-09-08"},
        {"_row": 3, "company": "Northgate", "position": "Designer",
         "status": "Interview", "next_followup": "2026-09-09"},
        {"_row": 4, "company": "Beacon", "position": "Analyst",
         "status": "Interview", "next_followup": "2026-08-01"},
    ]
    out = wl.build_worklist(rows, today=TODAY)
    companies = {r["company"] for r in out["due"]}
    assert companies == {"Acme", "Beacon"}
    assert "Northgate" not in companies


def test_stale_contact_group_needs_blank_last_contact_and_age():
    rows = [
        {"_row": 2, "company": "Acme", "position": "Engineer", "status": "Applied",
         "applied": "2026-08-01", "last_contact": ""},          # 38d, blank -> stale
        {"_row": 3, "company": "Northgate", "position": "Designer", "status": "Applied",
         "applied": "2026-09-05", "last_contact": ""},          # 3d -> not yet
        {"_row": 4, "company": "Beacon", "position": "Analyst", "status": "Applied",
         "applied": "2026-08-01", "last_contact": "2026-08-20"},  # has contact
    ]
    out = wl.build_worklist(rows, today=TODAY, followup_days=14)
    companies = {r["company"] for r in out["stale_contact"]}
    assert companies == {"Acme"}


def test_suggest_closed_needs_status_applied_and_close_threshold():
    rows = [
        {"_row": 2, "company": "Acme", "position": "Engineer", "status": "Applied",
         "applied": "2026-06-01", "last_contact": "", "link": "https://example.com/a"},
        {"_row": 3, "company": "Northgate", "position": "Designer", "status": "Interview",
         "applied": "2026-06-01", "last_contact": ""},           # not Applied any more
        {"_row": 4, "company": "Beacon", "position": "Analyst", "status": "Applied",
         "applied": "2026-08-25", "last_contact": ""},           # too recent
    ]
    out = wl.build_worklist(rows, today=TODAY, close_days=45)
    companies = {r["company"] for r in out["suggest_closed"]}
    assert companies == {"Acme"}
    acme = out["suggest_closed"][0]
    assert acme["_plan"] == (
        "python tools/tracker/sheets_set_status.py "
        "--link 'https://example.com/a' --status Closed")


def test_row_can_land_in_multiple_groups():
    """A silence that has crossed BOTH thresholds belongs in both lists, not
    silently collapsed into one."""
    rows = [{"_row": 2, "company": "Acme", "position": "Engineer", "status": "Applied",
             "applied": "2026-06-01", "last_contact": ""}]
    out = wl.build_worklist(rows, today=TODAY, followup_days=14, close_days=45)
    assert len(out["stale_contact"]) == 1
    assert len(out["suggest_closed"]) == 1


def test_priority_notes_sort_first_within_each_group():
    rows = [
        {"_row": 2, "company": "Acme", "position": "Engineer",
         "status": "Interview", "next_followup": "2026-09-01",
         "notes": "keen but nothing marked"},
        {"_row": 3, "company": "Northgate", "position": "Designer",
         "status": "Interview", "next_followup": "2026-09-02",
         "notes": "PRIORITY: dream role"},
    ]
    out = wl.build_worklist(rows, today=TODAY)
    assert out["due"][0]["company"] == "Northgate"


def test_unparseable_dates_are_skipped_and_counted_not_crashed():
    rows = [
        {"_row": 2, "company": "Acme", "position": "Engineer", "status": "Applied",
         "applied": "not-a-date", "last_contact": ""},
        {"_row": 3, "company": "Northgate", "position": "Designer", "status": "Interview",
         "next_followup": "whenever"},
    ]
    out = wl.build_worklist(rows, today=TODAY)
    assert out["due"] == []
    assert out["stale_contact"] == []
    assert out["suggest_closed"] == []
    assert out["skipped_dates"] == 2


def test_blank_dates_are_not_counted_as_skipped():
    rows = [{"_row": 2, "company": "Acme", "position": "Engineer", "status": "New"}]
    out = wl.build_worklist(rows, today=TODAY)
    assert out["skipped_dates"] == 0


def test_empty_rows_produce_empty_groups():
    out = wl.build_worklist([], today=TODAY)
    assert out["due"] == out["stale_contact"] == out["suggest_closed"] == []
    assert out["skipped_dates"] == 0


# -------------------------------------------------------------------------- CLI
def _run(args, tmp_path=None):
    return subprocess.run([sys.executable, str(ROOT / "tools/tracker/worklist.py"), *args],
                          cwd=ROOT, capture_output=True, text=True, timeout=60)


def test_cli_help_needs_no_credentials():
    p = _run(["--help"])
    assert p.returncode == 0
    assert "worklist" in p.stdout.lower() or "follow-up" in p.stdout.lower()


def test_cli_input_json_and_today_are_deterministic(tmp_path):
    rows = [
        {"_row": 2, "company": "Calder", "position": "Engineer", "status": "Applied",
         "applied": "2026-06-01", "last_contact": "", "link": "https://example.com/c",
         "notes": ""},
    ]
    fixture = tmp_path / "rows.json"
    fixture.write_text(json.dumps(rows), encoding="utf-8")
    p = _run(["--input", str(fixture), "--today", "2026-09-08", "--json"])
    assert p.returncode == 0
    payload = json.loads(p.stdout)
    assert [r["company"] for r in payload["stale_contact"]] == ["Calder"]
    assert [r["company"] for r in payload["suggest_closed"]] == ["Calder"]
    assert payload["suggest_closed"][0]["_plan"] == (
        "python tools/tracker/sheets_set_status.py "
        "--link 'https://example.com/c' --status Closed")


def test_cli_exits_zero_on_empty_lists(tmp_path):
    fixture = tmp_path / "rows.json"
    fixture.write_text("[]", encoding="utf-8")
    p = _run(["--input", str(fixture), "--today", "2026-09-08"])
    assert p.returncode == 0
    assert "0 item(s)" in p.stdout


def test_cli_rejects_bad_today():
    p = _run(["--today", "not-a-date"])
    assert p.returncode != 0
    assert "YYYY-MM-DD" in p.stderr
