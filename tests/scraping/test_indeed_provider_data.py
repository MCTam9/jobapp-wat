"""Indeed adapter: the results JSON, and the sign-in wall (2026-09-15).

TWO WALLS, and only one of them was known. Search pages serve a Cloudflare
challenge, which the pipeline detects and reports loudly. JOB pages serve an
Indeed SIGN-IN wall, which is not Cloudflare: HTTP 200, real HTML, so `cleared`
was True and a 590-character page titled "Ready to take the next step?" was
written out as a job description.

The answer is not an account. Automating a logged-in Indeed session puts the
user's live applications and employer messages at risk of suspension, and the
2026-08-09 measurement (detail pages rate-limited after roughly ONE request)
says it would probably not work anyway. So: read the snippet Indeed already
embeds in its search results, and refuse the job page with instructions.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "scraping"))

import _browser  # noqa: E402
import indeed_search as I  # noqa: E402
import job_scrape_listing as J  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"


# --------------------------------------------------------------------------- #
# The embedded results JSON
# --------------------------------------------------------------------------- #
def test_provider_data_parses_the_live_serp():
    jobs = I.parse_provider_data((FIXTURES / "indeed_search_live.html")
                                 .read_text(encoding="utf-8", errors="ignore"))
    assert len(jobs) == 15
    first = jobs[0]
    assert first["link"] == "https://uk.indeed.com/viewjob?jk=7a1ed2e5f0bc9d71"
    assert first["position"] == "Data Engineer"
    assert first["source"] == "Indeed"


def test_every_result_carries_a_snippet():
    """The snippet is the ONLY description this pipeline can get from Indeed
    without an account, so a layout change that drops it must fail here."""
    jobs = I.parse_provider_data((FIXTURES / "indeed_search_live.html")
                                 .read_text(encoding="utf-8", errors="ignore"))
    assert all(len(j["snippet"]) > 80 for j in jobs)
    assert "<" not in "".join(j["snippet"] for j in jobs), "HTML must be stripped"


def test_the_date_is_exact_not_relative():
    """The card DOM has no date at all, which is why `fromage=N` exists, and the
    relative text tops out at '30+ days ago'. pubDate is an exact epoch."""
    jobs = I.parse_provider_data((FIXTURES / "indeed_search_live.html")
                                 .read_text(encoding="utf-8", errors="ignore"))
    assert jobs[0]["posted"] == "2026-06-24"
    assert all(len(j["posted"]) == 10 for j in jobs if j["posted"])


def test_employment_type_is_read_from_the_board_not_inferred():
    """He applies for full-time roles only. Indeed states the type outright, and
    inferring it from advert prose downstream has misread it before."""
    jobs = I.parse_provider_data((FIXTURES / "indeed_search_live.html")
                                 .read_text(encoding="utf-8", errors="ignore"))
    assert "Full-time" in jobs[0]["employment_type"]


def test_salary_comes_off_the_structured_field():
    jobs = I.parse_provider_data((FIXTURES / "indeed_search_live.html")
                                 .read_text(encoding="utf-8", errors="ignore"))
    assert "£" in jobs[0]["salary"]


def test_parse_search_results_prefers_the_blob_and_falls_back_to_cards():
    """A layout with cards but no blob must degrade, never break."""
    live = (FIXTURES / "indeed_search_live.html").read_text(encoding="utf-8",
                                                            errors="ignore")
    assert I.parse_search_results(live) == I.parse_provider_data(live)
    # The old minimal fixture has no blob; the card parser still answers.
    old = (FIXTURES / "indeed_search.html").read_text(encoding="utf-8")
    assert I.parse_provider_data(old) == []
    assert isinstance(I.parse_search_results(old), list)


def test_a_malformed_blob_returns_empty_rather_than_raising():
    html = ('window.mosaic.providerData["mosaic-provider-jobcards"] = {not json};\n')
    assert I.parse_provider_data(html) == []
    assert I.parse_provider_data("") == []


def test_a_result_with_no_jobkey_is_skipped():
    """Without a jobkey there is no stable link, and a job with no link cannot be
    deduped against the tracker or applied to."""
    html = ('window.mosaic.providerData["mosaic-provider-jobcards"] = '
            '{"metaData": {"mosaicProviderJobCardsModel": {"results": ['
            '{"title": "Engineer"}, {"jobkey": "abc", "title": "Real Job"}]}}};\n')
    jobs = I.parse_provider_data(html)
    assert [j["position"] for j in jobs] == ["Real Job"]


# --------------------------------------------------------------------------- #
# The sign-in wall
# --------------------------------------------------------------------------- #
def test_the_sign_in_wall_is_now_a_challenge_marker():
    """It returns HTTP 200 with real HTML, so nothing else catches it."""
    for wall in ("Ready to take the next step?", "Create an account or sign in.",
                 "secure.indeed.com/auth"):
        assert any(m in wall.lower() for m in _browser._CHALLENGE_MARKERS), wall


def test_indeed_job_pages_are_refused_with_instructions():
    url = "https://uk.indeed.com/viewjob?jk=13111855b5a0b9ff"
    assert J.is_indeed_job_page(url)
    msg = J.indeed_manual_instructions(url)
    assert "REFUSED" in msg
    assert ".tmp/indeed_13111855b5a0b9ff.html" in msg, "names the file to save"
    assert "--html-file" in msg, "and the command that parses it"


def test_other_boards_are_not_refused():
    for url in ["https://uk.linkedin.com/jobs/view/123",
                "https://jobs.ashbyhq.com/acme/abc",
                "https://uk.indeed.com/jobs?q=engineer",
                "https://uk.indeed.com/cmp/acme"]:
        assert not J.is_indeed_job_page(url), url


def test_a_batch_skips_indeed_job_pages_without_spending_a_fetch(monkeypatch):
    """A challenged fetch costs a page load and a retry. Indeed detail pages are
    known-walled, so the batch must not queue them at all."""
    class _FakeCtx:
        def __enter__(self):
            return object()

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(J, "open_browser", lambda: _FakeCtx())
    monkeypatch.setattr(J, "polite_delay", lambda *a, **k: None)
    monkeypatch.setattr(J, "_grab_html", lambda page, url, *a, **k: ("<html></html>", True))
    monkeypatch.setattr(J, "extract_description", lambda html: {"description": "body"})

    jobs = [{"company": "Acme", "position": "Engineer", "link": "https://fixture.co.uk/1"},
            {"company": "Northgate", "position": "Engineer", "snippet": "keeps this",
             "link": "https://uk.indeed.com/viewjob?jk=abc123"}]
    out = J.fetch_batch(jobs)
    by = {j["company"]: j for j in out}
    assert by["Acme"]["description"] == "body"
    assert by["Northgate"]["_jd_unfetched"] == "indeed-signin"
    assert by["Northgate"]["snippet"] == "keeps this", "the snippet survives"
