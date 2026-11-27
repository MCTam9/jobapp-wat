"""AEC Tech Jobs adapter: card parsing and relative-date conversion.

The fixture mirrors the live Bubble markup captured 2026-11-12 (a RepeatingGroup
of group-item cards whose strings run title, company, location, "Posted N days
ago", a hidden category list, then "×" and the card's own category)."""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))

from scraping import aectechjobs_search as aec  # noqa: E402

_CATS = "".join(f"<div>{c}</div>" for c in
                ["Software", "Sales", "Product", "Customer Success", "AI / Machine Learning"])


def _card(slug: str, title: str, company: str, loc: str, posted: str, cat: str) -> str:
    return (f'<div class="bubble-element group-item">'
            f'<a href="https://aectechjobs.com/job/{slug}">'
            f"<div>{title}</div></a><div>{company}</div><div>{loc}</div>"
            f"<div>{posted}</div>{_CATS}<div>×</div><div>{cat}</div></div>")


_PAGE = ('<div class="bubble-element RepeatingGroup cmhsaT bubble-rg">'
         + _card("acme-full-stack-engineer", "Full-Stack Engineer", "Acme", "London, UK",
                 "Posted 3 days ago", "Software")
         + _card("northgate-associate-pm", "Associate Product Manager", "Northgate",
                 "Paris, France", "Posted 1 weeks ago", "Product")
         + '<div class="bubble-element group-item"><div>no link here</div></div>'
         + "</div>")


def test_parses_cards_and_skips_linkless_ones():
    jobs = aec.parse_search_results(_PAGE, today=date(2026, 11, 12))
    assert [j["company"] for j in jobs] == ["Acme", "Northgate"]
    j = jobs[0]
    assert j["position"] == "Full-Stack Engineer"
    assert j["location"] == "London, UK"
    assert j["link"] == "https://aectechjobs.com/job/acme-full-stack-engineer"
    assert j["posted"] == "2026-11-09"
    assert j["source"] == "AEC Tech Jobs"
    # The card's own category is the one after "×", not the hidden list's first entry.
    assert j["role_type"] == "Software"
    assert jobs[1]["role_type"] == "Product"
    assert jobs[1]["posted"] == "2026-11-05"


def test_parse_posted_relative_dates():
    today = date(2026, 11, 12)
    assert aec.parse_posted("Posted 1 days ago", today) == "2026-11-11"
    assert aec.parse_posted("Posted 2 weeks ago", today) == "2026-10-29"
    assert aec.parse_posted("Posted today", today) == "2026-11-12"
    assert aec.parse_posted("Posted 5 hours ago", today) == "2026-11-12"
    assert aec.parse_posted("", today) == ""


def test_empty_page_parses_to_nothing():
    assert aec.parse_search_results("<html><body></body></html>") == []


def test_company_comes_from_link_when_card_shows_a_stale_one():
    # Bubble reused a cell: the card says "Acme" but the link belongs to Northgate.
    stale = _card("northgate-field-marketing-manager", "Field Marketing Manager", "Acme",
                  "London, UK", "Posted 3 days ago", "Marketing")
    page = '<div class="bubble-element RepeatingGroup cmhsaT bubble-rg">' + stale + "</div>"
    (j,) = aec.parse_search_results(page, today=date(2026, 11, 12))
    assert j["company"] == "Northgate"
