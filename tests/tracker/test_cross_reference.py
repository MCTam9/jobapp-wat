"""Unit tests for the pure logic in tools/tracker/cross_reference.py — no network."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from tracker import cross_reference as cr  # noqa: E402


def test_normalise_company_strips_boilerplate():
    assert cr.normalise_company("Foster + Partners") == "foster"
    assert cr.normalise_company("Foster and Partners") == "foster"
    assert cr.normalise_company("MATA Architects") == "mata"
    assert cr.normalise_company("Studio Egret West") == "egret west"


def test_bucketing_by_company_and_status():
    tracker = [
        {"company": "MATA Architects", "position": "Pt2", "status": "Applied", "link": ""},
        {"company": "Rock Townsend", "position": "Pt2", "status": "Interview", "link": ""},
        {"company": "Foster + Partners", "position": "Comp", "status": "Rejected", "link": ""},
        {"company": "Some Studio", "position": "x", "status": "Interested", "link": ""},
    ]
    jobs = [
        {"company": "MATA", "position": "Part 2 assistant", "link": "a"},      # applied
        {"company": "Rock Townsend", "position": "Part 2", "link": "b"},        # applied (interview)
        {"company": "Foster Partners", "position": "Designer", "link": "c"},    # closed
        {"company": "Some Studio Ltd", "position": "y", "link": "d"},           # in_tracker
        {"company": "Brand New Co", "position": "z", "link": "e"},              # new
    ]
    out = cr.cross_reference(jobs, tracker)
    assert {j["company"] for j in out["applied"]} == {"MATA", "Rock Townsend"}
    assert [j["company"] for j in out["closed"]] == ["Foster Partners"]
    assert [j["company"] for j in out["in_tracker"]] == ["Some Studio Ltd"]
    assert [j["company"] for j in out["new"]] == ["Brand New Co"]


def test_link_match_takes_precedence():
    tracker = [{"company": "Whatever", "position": "p", "status": "Applied",
                "link": "https://x/1"}]
    jobs = [{"company": "Different Name", "position": "p", "link": "https://x/1"}]
    out = cr.cross_reference(jobs, tracker)
    assert len(out["applied"]) == 1
