"""settled_content() must survive a page that is still navigating.

Regression for the 2026-10-24 sweep: 6 of 21 LinkedIn queries (every fourth one,
Full Stack Engineer, AI Engineer, Automation Engineer, Part 2 Architectural
Assistant, Computational Designer, DfMA) died on `Page.content: Unable to retrieve
content because the page is navigating and changing the content.` The adapter called
a bare `page.content()` straight after `goto`, so a late redirect killed the whole
query and its results were silently missing from the merge.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import _browser  # noqa: E402

NAVIGATING = ("Page.content: Unable to retrieve content because the page is "
              "navigating and changing the content.")


class FakePage:
    def __init__(self, failures: int, error: str = NAVIGATING):
        self.failures = failures
        self.error = error
        self.calls = 0
        self.waits = 0

    def content(self):
        self.calls += 1
        if self.calls <= self.failures:
            raise RuntimeError(self.error)
        return "<html>cards</html>"

    def wait_for_load_state(self, state="load", timeout=None):
        self.waits += 1


def test_returns_content_after_a_navigation_race():
    page = FakePage(failures=2)
    assert _browser.settled_content(page) == "<html>cards</html>"
    assert page.waits == 2


def test_gives_up_after_the_attempt_budget():
    page = FakePage(failures=10)
    with pytest.raises(RuntimeError, match="navigating"):
        _browser.settled_content(page, attempts=3)
    assert page.calls == 3


def test_other_errors_are_not_retried():
    page = FakePage(failures=1, error="Target page, context or browser has been closed")
    with pytest.raises(RuntimeError, match="closed"):
        _browser.settled_content(page)
    assert page.calls == 1


def test_scraping_adapters_do_not_call_bare_content():
    """When one adapter gets a resilience fix, the others get it too."""
    for name in ("linkedin_search.py", "indeed_search.py",
                 "job_scrape_listing.py", "dezeen_search.py"):
        src = (ROOT / "tools" / "scraping" / name).read_text()
        assert ".content()" not in src, f"{name} still calls a bare .content()"
