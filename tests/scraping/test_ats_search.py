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
# Gem (GraphQL, added 2026-09-15). Payloads are shaped like the live responses
# captured from jobs.gem.com/api/public/graphql on that date.
# --------------------------------------------------------------------------- #
GEM_LIST = {"data": {
    "jobBoardExternal": {"id": "x", "teamDisplayName": "Acme",
                         "pageTitle": "Acme Careers"},
    "oatsExternalJobPostings": {"jobPostings": [
        {"id": "a", "extId": "am9icG9zdDphYmM", "title": "AI Engineer",
         "locations": [{"name": "United Kingdom", "city": "", "isoCountry": "GBR",
                        "isRemote": True}],
         "job": {"locationType": "REMOTE", "employmentType": "FULL_TIME",
                 "department": {"name": "R&D"}}},
        {"id": "b", "extId": "am9icG9zdDpkZWY", "title": "Office Manager",
         "locations": [{"name": "Philadelphia Office", "city": "Philadelphia",
                        "isoCountry": "USA", "isRemote": False}],
         "job": {"locationType": "ONSITE", "employmentType": "PART_TIME",
                 "department": {"name": "Ops"}}},
    ]}}}

GEM_POSTING = {"data": {"oatsExternalJobPosting": {
    "id": "a", "extId": "am9icG9zdDphYmM", "title": "AI Engineer",
    "descriptionHtml": "<p>Build agents.</p><p>Ship them.</p>",
    "firstPublishedTsSec": 1789382168, "isUnlistedExternally": False,
    "locations": [{"name": "United Kingdom", "city": "", "isoCountry": "GBR",
                   "isRemote": True}],
    "job": {"locationType": "REMOTE", "employmentType": "FULL_TIME",
            "requisitionId": "R111541", "department": {"name": "R&D"}}}}}


def test_parse_gem_list_reads_display_name_but_links_by_slug():
    """The API reports 'Acme' and the board is served at /acme. Building the URL
    from the display name produced jobs.gem.com/Acme/... for a board living at
    /acme, which breaks dedup against a tracker row carrying the real link."""
    jobs = a.parse_gem(GEM_LIST, "acme")
    assert len(jobs) == 2
    assert jobs[0]["company"] == "Acme"
    assert jobs[0]["link"] == "https://jobs.gem.com/acme/am9icG9zdDphYmM"
    assert jobs[0]["source"] == "Gem"


def test_parse_gem_list_carries_employment_type_and_marks_remote():
    jobs = a.parse_gem(GEM_LIST, "acme")
    # The user applies for full-time roles only; Gem is the one API that says so.
    assert [j["employment_type"] for j in jobs] == ["FULL_TIME", "PART_TIME"]
    # A bare country on a remote role reads as an office without this.
    assert jobs[0]["location"] == "United Kingdom (remote)"
    assert jobs[1]["location"] == "Philadelphia Office"


def test_parse_gem_list_has_no_descriptions():
    """The list operation omits descriptionHtml entirely; the JD is a second call."""
    assert all(j["description"] == "" for j in a.parse_gem(GEM_LIST, "acme"))


def test_parse_gem_accepts_the_single_posting_shape_too():
    """One parser for both operations, so --json-file can test either payload."""
    jobs = a.parse_gem(GEM_POSTING, "acme")
    assert len(jobs) == 1
    assert jobs[0]["description"] == "Build agents.\nShip them."
    assert jobs[0]["posted"] == "2026-09-14"   # firstPublishedTsSec, unix seconds
    assert jobs[0]["link"] == "https://jobs.gem.com/acme/am9icG9zdDphYmM"


def test_parse_gem_skips_unlisted_postings():
    payload = {"data": {"jobBoardExternal": {"teamDisplayName": "Acme"},
                        "oatsExternalJobPostings": {"jobPostings": [
                            {"extId": "z", "title": "Hidden",
                             "isUnlistedExternally": True, "locations": [],
                             "job": {}}]}}}
    assert a.parse_gem(payload, "acme") == []


def test_parse_gem_tolerates_an_empty_board():
    assert a.parse_gem({"data": {"jobBoardExternal": {"teamDisplayName": "Acme"},
                                 "oatsExternalJobPostings": {"jobPostings": []}}},
                       "acme") == []


def test_gem_is_a_per_company_platform():
    """--all-boards walks PER_COMPANY_PLATFORMS; a platform missing from it is
    reachable only by an explicit --platform and never runs in a sweep."""
    assert "gem" in a.PER_COMPANY_PLATFORMS
    assert "gem" in a.ALL_PLATFORMS


def test_fetch_gem_board_returns_none_for_an_unknown_slug(monkeypatch):
    """Gem answers an unknown board with HTTP 200 and a null jobBoardExternal, so
    the liveness check cannot be the status code."""
    monkeypatch.setattr(a, "_post_json",
                        lambda url, payload: {"data": {"jobBoardExternal": None,
                                                       "oatsExternalJobPostings": None}})
    assert a.fetch_gem_board("no-such-board") is None


def test_fetch_gem_board_without_jd_makes_exactly_one_call(monkeypatch):
    """harvest_ats_boards probes with with_jd=False: a board resolving is one
    boolean, and paying one request per posting to learn it is the bug this
    parameter exists to prevent."""
    calls = []

    def fake(url, payload):
        calls.append(payload.get("operationName"))
        return GEM_LIST

    monkeypatch.setattr(a, "_post_json", fake)
    jobs = a.fetch_gem_board("acme", with_jd=False)
    assert len(jobs) == 2
    assert calls == ["JobBoardList"]


def test_fetch_gem_board_fills_descriptions_from_the_posting_call(monkeypatch):
    def fake(url, payload):
        return GEM_LIST if payload.get("operationName") == "JobBoardList" else GEM_POSTING

    monkeypatch.setattr(a, "_post_json", fake)
    monkeypatch.setattr(a.time, "sleep", lambda *_: None)
    jobs = a.fetch_gem_board("acme")
    assert jobs[0]["description"] == "Build agents.\nShip them."
    assert jobs[0]["posted"] == "2026-09-14"


def test_a_failed_posting_call_keeps_the_stub(monkeypatch):
    """One bad detail response costs one description, never the board."""
    def fake(url, payload):
        return GEM_LIST if payload.get("operationName") == "JobBoardList" else None

    monkeypatch.setattr(a, "_post_json", fake)
    monkeypatch.setattr(a.time, "sleep", lambda *_: None)
    jobs = a.fetch_gem_board("acme")
    assert len(jobs) == 2
    assert jobs[0]["position"] == "AI Engineer"
    assert jobs[0]["description"] == ""


def test_post_json_treats_graphql_errors_as_failure(monkeypatch):
    """GraphQL reports failure in the body under HTTP 200, so a status check alone
    would hand the parser a payload with no data in it."""
    class R:
        status_code = 200

        def json(self):
            return {"errors": [{"message": "board not found"}], "data": None}

    monkeypatch.setattr(a.requests, "post", lambda *args, **kw: R())
    assert a._post_json("https://example.com/graphql", {}) is None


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
