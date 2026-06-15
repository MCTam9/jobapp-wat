"""Offline parser tests for the search adapters — no network, fixture HTML only."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from datetime import date  # noqa: E402

from scraping import dezeen_search, indeed_search, job_scrape_listing, linkedin_search  # noqa: E402

FIX = Path(__file__).parent / "fixtures"


def test_linkedin_parse():
    jobs = linkedin_search.parse_search_results((FIX / "linkedin_search.html").read_text())
    assert len(jobs) == 2
    first = jobs[0]
    assert first["position"] == "Computational Designer"
    assert first["company"] == "Arup"
    assert first["location"] == "London, England, United Kingdom"
    assert first["source"] == "LinkedIn"
    assert first["posted"] == "2026-06-01"
    # tracking params stripped, stable /jobs/view/ path kept
    assert first["link"] == "https://www.linkedin.com/jobs/view/3812345678/"
    assert "trk=" not in first["link"]


def test_indeed_parse():
    jobs = indeed_search.parse_search_results((FIX / "indeed_search.html").read_text())
    assert len(jobs) == 2
    ds = jobs[0]
    assert ds["position"] == "Data Scientist"
    assert ds["company"] == "DeepMind"
    assert ds["location"] == "London"
    assert ds["salary"].startswith("£60,000")
    assert ds["source"] == "Indeed"
    # stable viewjob URL built from the job key
    assert ds["link"] == "https://uk.indeed.com/viewjob?jk=abc123def4560001"
    # the second card resolves its jk from the href, not data-jk-less path
    assert jobs[1]["link"] == "https://uk.indeed.com/viewjob?jk=ffee99887766aabb"


def test_parsers_ignore_empty_cards():
    assert linkedin_search.parse_search_results("<ul><li></li></ul>") == []
    assert indeed_search.parse_search_results("<div class='job_seen_beacon'></div>") == []
    assert dezeen_search.parse_search_results("<ul><li class='job_listing'></li></ul>") == []


# --- Dezeen Jobs (dezeenjobs.com — separate domain, Cloudflare-gated) ---

_DEZEEN_CARD = """
<ul>
  <li class="post-1 job_listing location-london">
    <a href="https://www.dezeenjobs.com/job/whitby-wood-bid-coordinator-1097822/" title="Whitby Wood"></a>
    <article class="job-info-block"><header class="entry-header">
      <div class="tag-list location-tag-list">
        <a href="/location/london/">London</a> , <a href="/location/uk/">UK</a>
      </div>
      <h1 class="entry-title">
        <a href="https://www.dezeenjobs.com/job/whitby-wood-bid-coordinator-1097822/">Bid coordinator</a>
        at <a href="https://www.dezeenjobs.com/company/whitby-wood/">Whitby Wood</a>
      </h1>
    </header></article>
    <time class="entry-date">12 June 2026</time>
  </li>
</ul>
"""


def test_dezeen_parse():
    jobs = dezeen_search.parse_search_results(_DEZEEN_CARD)
    assert len(jobs) == 1
    j = jobs[0]
    assert j["position"] == "Bid coordinator"
    assert j["company"] == "Whitby Wood"      # from the '...at <Company>' link
    assert j["location"] == "London, UK"      # stray space before comma normalised
    assert j["posted"] == "12 June 2026"
    assert j["source"] == "Dezeen Jobs"
    assert j["link"] == "https://www.dezeenjobs.com/job/whitby-wood-bid-coordinator-1097822/"


def test_dezeen_parse_date():
    assert dezeen_search._parse_posted("12 June 2026") == date(2026, 6, 12)
    assert dezeen_search._parse_posted("Posted: 5 Jun 2026") == date(2026, 6, 5)
    assert dezeen_search._parse_posted("") is None


def test_dezeen_live_fixture_extracts_jobs():
    html = (FIX / "dezeen_search_live.html").read_text(encoding="utf-8")
    jobs = dezeen_search.parse_search_results(html)
    assert len(jobs) >= 8, "Dezeen selectors drifted — live page parsed too few jobs"
    for j in jobs:
        assert j["position"] and j["company"] and j["link"]
        assert j["link"].startswith("https://www.dezeenjobs.com/job/")
    # the featured slick carousel must not leak duplicate/cloned cards
    assert len({j["link"] for j in jobs}) == len(jobs)


# --- Regression tests against real captured pages (first live run, 2026-06-12).
# These guard against board DOM drift: e.g. Indeed dropping h2.jobTitle, which
# silently emptied every title and dropped all cards until the selector was fixed.

def test_linkedin_live_fixture_extracts_jobs():
    html = (FIX / "linkedin_search_live.html").read_text(encoding="utf-8")
    jobs = linkedin_search.parse_search_results(html)
    assert len(jobs) >= 8, "LinkedIn selectors drifted — live page parsed too few jobs"
    for j in jobs:
        assert j["position"] and j["company"] and j["link"]
        assert j["link"].startswith("http")


def test_indeed_live_fixture_extracts_jobs():
    html = (FIX / "indeed_search_live.html").read_text(encoding="utf-8")
    jobs = indeed_search.parse_search_results(html)
    assert len(jobs) >= 10, "Indeed selectors drifted — live page parsed too few jobs"
    for j in jobs:
        # the bug was empty titles slipping through; assert every kept job has one
        assert j["position"], "Indeed card parsed with empty title (h2.jobTitle drift?)"
        assert j["link"].startswith("https://uk.indeed.com/viewjob?jk=")


# Logged-in LinkedIn serves a whole-page fallback; clean_description() must strip
# the nav/footer chrome that otherwise polluted JD keywords + gaps (2026-06-12).
def test_clean_description_strips_linkedin_chrome():
    raw = "\n".join([
        "0 notifications", "Skip to main content", "Home", "My Network", "Jobs",
        "Apply", "Save", "Retry Premium for £0",
        "About the job",
        "We are seeking a Computational Designer fluent in Rhino and Grasshopper.",
        "You will write Python to automate parametric workflows.",
        "Set alert", "People also viewed", "Select language", "Français (French)",
    ])
    out = job_scrape_listing.clean_description(raw)
    assert "Computational Designer" in out and "Grasshopper" in out
    for chrome in ["notifications", "Skip to main", "My Network", "Set alert",
                   "Select language", "Retry Premium"]:
        assert chrome not in out, f"chrome leaked: {chrome!r}"


def test_extract_description_pulls_salary():
    html = ("<h1>BIM coordinator</h1><div class='job-description'>"
            "We seek a BIM coordinator fluent in Rhino. " * 10
            + "Salary: £50,000 - £55,000</div>")
    out = job_scrape_listing.extract_description(html)
    assert out["salary"] == "£50,000 - £55,000"


def test_clean_description_noop_on_clean_text():
    clean = "We need a Data Scientist with Python and SQL. Apply via our site."
    assert job_scrape_listing.clean_description(clean) == clean


# Dezeen Jobs wraps the JD in "...Share this <body> Browse more jobs / Dezeen
# Jobs Daily" chrome that polluted YAKE gaps (company-name fragments etc.).
def test_clean_description_strips_dezeen_chrome():
    raw = " ".join([
        "Your application has been submitted See my submitted applications",
        "Browse more jobs London , UK BIM coordinator at Studio Egret West",
        "Share this",
        "Studio Egret West is recruiting a BIM coordinator fluent in Revit and Rhino.",
        "Browse more jobs Dezeen Jobs Daily Sign up to our newsletter",
    ])
    out = job_scrape_listing.clean_description(raw)
    assert "BIM coordinator fluent in Revit and Rhino" in out
    for chrome in ["application has been submitted", "submitted applications",
                   "Dezeen Jobs Daily", "Sign up to our newsletter"]:
        assert chrome not in out, f"Dezeen chrome leaked: {chrome!r}"
