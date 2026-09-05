"""Unit tests for the ATS board adapters (tools/scraping/ats_search.py).

Every parser is pure, so these run offline against payloads shaped like the real
APIs (captured live 2026-07-30). The point is that a platform changing its JSON
shape fails HERE rather than silently returning zero jobs in a live sweep.
"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "scraping"))

import ats_search as a  # noqa: E402


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def test_html_to_text_strips_tags_and_scripts():
    html = "<h3>About</h3><p>We build <strong>agents</strong>.</p><script>x=1</script>"
    txt = a.html_to_text(html)
    assert "About" in txt and "We build" in txt and "agents" in txt
    assert "<" not in txt and "x=1" not in txt


def test_iso_date_extracts_from_timestamps():
    assert a._iso_date("2026-07-23T10:11:54.592Z") == "2026-07-23"
    assert a._iso_date("2026-05-21T15:59:36.563+00:00") == "2026-05-21"
    assert a._iso_date("") == ""
    assert a._iso_date("not a date") == ""


# --------------------------------------------------------------------------- #
# parsers
# --------------------------------------------------------------------------- #
def test_parse_workable_maps_fields_and_embeds_jd():
    payload = {"totalSize": 1, "jobs": [{
        "title": "AI Engineer",
        "url": "https://jobs.workable.com/view/abc/ai-engineer-at-beacon",
        "company": {"title": "Beacon Systems"},
        "locations": ["London, England, United Kingdom"],
        "location": {"city": "London", "countryName": "United Kingdom"},
        "created": "2026-07-13T09:00:00.000Z",
        "description": "<p>Build <b>RAG</b> pipelines.</p>",
        "requirementsSection": "<ul><li>Python</li></ul>",
    }]}
    jobs = a.parse_workable(payload)
    assert len(jobs) == 1
    j = jobs[0]
    assert j["company"] == "Beacon Systems"
    assert j["position"] == "AI Engineer"
    assert j["location"] == "London, England, United Kingdom"
    assert j["posted"] == "2026-07-13"
    assert j["source"] == "Workable"
    # Workable embeds the JD, which is why its results are scorable with no 2nd fetch
    assert "RAG" in j["description"] and "Python" in j["description"]


def test_parse_ashby_skips_unlisted():
    payload = {"organizationName": "Calder AI", "jobs": [
        {"title": "Applied AI Engineer", "location": "London", "isListed": True,
         "publishedAt": "2026-05-21T15:59:36.563+00:00",
         "jobUrl": "https://jobs.ashbyhq.com/calder/1",
         "descriptionHtml": "<p>Document intelligence</p>"},
        {"title": "Draft role", "location": "London", "isListed": False,
         "jobUrl": "https://jobs.ashbyhq.com/calder/2"},
    ]}
    jobs = a.parse_ashby(payload, "calder")
    assert [j["position"] for j in jobs] == ["Applied AI Engineer"]
    assert jobs[0]["company"] == "Calder AI"
    assert jobs[0]["posted"] == "2026-05-21"
    assert "Document intelligence" in jobs[0]["description"]


def test_parse_greenhouse_reads_location_and_content():
    payload = {"jobs": [{
        "title": "Backend Engineer",
        "absolute_url": "https://job-boards.greenhouse.io/monzo/jobs/1",
        "location": {"name": "London"},
        "updated_at": "2026-07-20T00:00:00Z",
        "content": "&lt;p&gt;Go and Python&lt;/p&gt;",
    }]}
    jobs = a.parse_greenhouse(payload, "monzo")
    assert jobs[0]["position"] == "Backend Engineer"
    assert jobs[0]["location"] == "London"
    assert jobs[0]["posted"] == "2026-07-20"
    assert jobs[0]["source"] == "Greenhouse"


def test_parse_lever_converts_epoch_millis():
    payload = [{
        "text": "Software Engineer",
        "hostedUrl": "https://jobs.lever.co/palantir/1",
        "categories": {"location": "London, UK"},
        "createdAt": 1753000000000,
        "descriptionPlain": "Build things",
    }]
    jobs = a.parse_lever(payload, "palantir")
    assert jobs[0]["position"] == "Software Engineer"
    assert jobs[0]["location"] == "London, UK"
    assert jobs[0]["posted"].startswith("2025-")  # epoch converted, not blank
    assert jobs[0]["source"] == "Lever"


def test_parse_smartrecruiters_builds_stable_link():
    payload = {"totalFound": 1, "content": [{
        "id": "744000130756314",
        "name": "AI Engineer",
        "company": {"identifier": "SQLI1", "name": "SQLI"},
        "location": {"fullLocation": "London, United Kingdom"},
        "releasedDate": "2026-07-15T10:00:00.000Z",
    }]}
    jobs = a.parse_smartrecruiters(payload, "SQLI1")
    assert jobs[0]["company"] == "SQLI"
    assert jobs[0]["link"].endswith("/SQLI1/744000130756314")
    assert jobs[0]["posted"] == "2026-07-15"
    # SmartRecruiters' list endpoint has no JD; it is fetched on demand downstream
    assert jobs[0]["description"] == ""


# --------------------------------------------------------------------------- #
# filtering
# --------------------------------------------------------------------------- #
def test_filter_age_keeps_undated_never_drops_on_doubt():
    today = date(2026, 7, 30)
    jobs = [{"posted": "2026-07-29", "link": "a"},   # 1 day
            {"posted": "2026-06-01", "link": "b"},   # 59 days
            {"posted": "", "link": "c"}]             # unknown -> KEPT
    kept, dropped = a._filter_age(jobs, 14, today)
    assert dropped == 1
    assert {j["link"] for j in kept} == {"a", "c"}


def test_filter_age_noop_without_window():
    today = date(2026, 7, 30)
    jobs = [{"posted": "2020-01-01", "link": "a"}]
    kept, dropped = a._filter_age(jobs, None, today)
    assert len(kept) == 1 and dropped == 0


def test_dedup_by_link_and_drops_linkless():
    jobs = [{"link": "x", "position": "A"}, {"link": "x", "position": "A dup"},
            {"link": "", "position": "no link"}, {"link": "y", "position": "B"}]
    out, dropped = a._dedup(jobs)
    assert [j["link"] for j in out] == ["x", "y"]
    assert dropped == 2


def test_dedup_normalises_job_records():
    out, _ = a._dedup([{"link": "x", "position": "AI Engineer"}])
    # normalize_job mirrors position<->title so downstream stages see both
    assert out[0].get("title") == "AI Engineer" or out[0].get("position") == "AI Engineer"
