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
    """Status -> bucket, for rows whose titles are descriptive enough to compare.
    Terse tracker titles are covered separately: they are now 'unknown' rather
    than 'same', so they no longer match every role at the company."""
    tracker = [
        {"company": "MATA Architects", "position": "Part 2 Architectural Assistant",
         "status": "Applied", "link": ""},
        {"company": "Rock Townsend", "position": "Part 2 Architectural Assistant",
         "status": "Interview", "link": ""},
        {"company": "Foster + Partners", "position": "Computational Designer",
         "status": "Rejected", "link": ""},
        {"company": "Some Studio", "position": "Design Technologist",
         "status": "Interested", "link": ""},
    ]
    jobs = [
        {"company": "MATA", "position": "Part 2 assistant", "link": "a"},           # applied
        {"company": "Rock Townsend", "position": "Part 2 Assistant", "link": "b"},  # interview
        {"company": "Foster Partners", "position": "Computational Designer", "link": "c"},
        {"company": "Some Studio Ltd", "position": "Design Technologist", "link": "d"},
        {"company": "Brand New Co", "position": "AI Engineer", "link": "e"},        # new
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


# --------------------------------------------------------------------------- #
# Precision. A false company or title match feeds straight into the bucketing,
# and a job bucketed applied/closed never reaches --output at all.
# --------------------------------------------------------------------------- #
def test_single_token_company_no_longer_subset_matches():
    """'Foster' matched 'Foster Wheeler', and 'Studio' matched every studio."""
    rows = [{"_row": 2, "company": "Foster Wheeler", "position": "Engineer",
             "status": "Rejected", "link": "https://x/1"}]
    b = cr.cross_reference([{"company": "Foster + Partners", "position": "Architect",
                            "link": "https://y/1"}], rows)
    assert len(b["new"]) == 1, "a different firm must not inherit another's history"


def test_multi_token_subset_still_matches():
    rows = [{"_row": 2, "company": "Smith & Newton Architects", "position": "Part 2",
             "status": "Applied", "link": "https://x/1"}]
    b = cr.cross_reference([{"company": "Smith & Newton", "position": "Part 2 Assistant",
                            "link": "https://y/1"}], rows)
    assert not b["new"]


def test_a_terse_tracker_title_is_unknown_not_same():
    """'Pt2' used to match ANY role at that company, so a live vacancy could be
    binned as closed on the strength of an unrelated rejection."""
    assert cr.title_relation("Pt2", "Senior AI Engineer") == "unknown"
    assert cr.title_relation("AI Engineer", "AI Engineer") == "same"
    assert cr.title_relation("AI Engineer", "Head of Marketing") == "different"


def test_unknown_titles_route_to_same_company_new_role_not_closed():
    rows = [{"_row": 2, "company": "Distyl AI", "position": "Pt2",
             "status": "Rejected", "link": "https://x/1"}]
    b = cr.cross_reference([{"company": "Distyl AI", "position": "AI Engineer",
                            "link": "https://y/1"}], rows)
    assert b["closed"] == []
    assert len(b["same_company_new_role"]) == 1, "it must still reach --output"
    assert b["same_company_new_role"][0]["_tracker"], "with its history attached"


def test_recruiter_posting_names_client_only_in_title():
    """A recruiter posted "Applied AI Engineer at Calder AI" under its OWN name,
    so company matching saw an unknown agency and bucketed as NEW the exact role
    the client had already rejected. It was caught by a person remembering the
    rejection (2026-08-10), which is the backstop this rule exists to replace."""
    tracker = [{"company": "Calder AI", "position": "Applied AI Engineer",
                "status": "Rejected", "applied": "31/07/2026",
                "link": "https://jobs.ashbyhq.com/calder/x"}]
    scraped = [{"company": "Halliwell Search",
                "position": "Applied AI Engineer at Calder AI",
                "link": "https://uk.linkedin.com/jobs/view/abc"}]
    b = cr.cross_reference(scraped, tracker)
    assert not b["new"], "a rejected role remarketed by a recruiter must not be NEW"
    assert b["closed"] and b["closed"][0]["_tracker"][0]["company"] == "Calder AI"


def test_short_tracker_names_do_not_false_match_inside_titles():
    """The client-in-title scan is restricted to names of 4+ chars: "Ki" or
    "Emma" appearing inside ordinary title words must not bury a live role."""
    tracker = [{"company": "Ki", "position": "Data Engineer", "status": "Rejected",
                "link": "https://x/ki"}]
    scraped = [{"company": "SomeCo", "position": "Kitchen Systems Engineer",
                "link": "https://x/kitchen"}]
    b = cr.cross_reference(scraped, tracker)
    assert b["new"], "short tracker names must not client-match inside titles"
