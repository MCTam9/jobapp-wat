"""Contact extraction and ranking. Offline: fixture HTML, never the network."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from outreach import find_contacts as F  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


def test_mailto_links_are_found():
    html = '<a href="mailto:studio@fairhaven.co.uk">email us</a>'
    assert F.extract_emails(html) == ["studio@fairhaven.co.uk"]


def test_plain_text_addresses_are_found():
    assert "hello@acme.co.uk" in F.extract_emails("<p>Say hi: hello@acme.co.uk</p>")


@pytest.mark.parametrize("text", [
    "studio [at] fairhaven [dot] co.uk",
    "studio (at) fairhaven (dot) co.uk",
    "studio at fairhaven dot co.uk",
])
def test_obfuscated_addresses_are_deobfuscated(text):
    """Small studios obfuscate constantly. A scraper that only reads mailto:
    links misses most of the practices this channel targets."""
    assert "studio@fairhaven.co.uk" in F.extract_emails(f"<p>{text}</p>")


def test_a_documentation_domain_is_never_treated_as_a_real_address():
    """example.com and friends appear on template pages and in schema markup."""
    assert F.extract_emails("<p>studio [at] example [dot] com</p>") == []


@pytest.mark.parametrize("addr", [
    "noreply@example.co.uk", "postmaster@x.co.uk", "logo@2x.png",
    "someone@example.com", "hi@wixpress.com", "privacy@firm.co.uk",
])
def test_junk_is_rejected(addr):
    assert F.is_junk(addr)


def test_a_retina_asset_never_becomes_a_recipient():
    """`logo@2x.png` parses as an address and appears on a large share of sites."""
    assert F.extract_emails('<img src="logo@2x.png"> mail: studio@firm.co.uk') \
        == ["studio@firm.co.uk"]


def test_ranking_puts_a_person_first_then_the_studio_inbox_then_careers():
    """The inversion is deliberate: at a small practice `studio@` reaches a
    director and `careers@` is a CV dump nobody opens between hires."""
    ranked = F.rank_emails(
        ["careers@firm.co.uk", "info@firm.co.uk", "jane.smith@firm.co.uk"],
        "https://firm.co.uk")
    assert ranked == ["jane.smith@firm.co.uk", "info@firm.co.uk", "careers@firm.co.uk"]


def test_an_address_on_another_domain_sorts_last():
    ranked = F.rank_emails(["someone@example.com", "studio@firm.co.uk"],
                           "https://firm.co.uk")
    assert ranked[0] == "studio@firm.co.uk"


def test_studio_inbox_order_is_stable_within_its_tier():
    ranked = F.rank_emails(["info@firm.com", "studio@firm.com"], "https://firm.com")
    assert ranked == ["studio@firm.com", "info@firm.com"]


def test_a_contact_name_is_only_used_when_the_page_confirms_it():
    """Guessing a name off surrounding markup produced wrong ones, and a cold
    email opening with the wrong name is worse than one opening with none."""
    assert F.contact_name("<p>Jane Smith, Director</p>", "jane.smith@f.com") == "Jane Smith"
    assert F.contact_name("<p>nobody here</p>", "jane.smith@f.com") == ""
    assert F.contact_name("<p>Jane Smith</p>", "studio@f.com") == ""


# ------------------------------------------------------------------- enrich
def test_enrich_reads_a_saved_page_and_picks_the_best_address():
    result = F.enrich({"company": "Fixture Studio", "website": "https://fixture.co.uk"},
                      config={}, html_file=FIXTURES / "studio_contact.html")
    assert result["email"] == "jane.smith@fixture.co.uk"
    assert result["_contact"]["outcome"] == "found"


def test_a_page_with_no_address_reports_none_found_not_a_failure():
    result = F.enrich({"company": "Empty", "website": "https://empty.co.uk"},
                      config={}, html_file=FIXTURES / "no_contact.html")
    assert result["_contact"]["outcome"] == "none-found"
    assert not result.get("email")


def test_a_target_with_no_website_is_reported_rather_than_fetched():
    result = F.enrich({"company": "Nowhere"}, config={})
    assert result["_contact"]["outcome"] == "no-website"


def test_a_given_address_short_circuits_the_fetch():
    """A `email:` override in config must win over anything on the web, and must
    not cost a request."""
    result = F.enrich({"company": "X", "email": "known@x.com",
                       "website": "https://x.com"}, config={})
    assert result["email"] == "known@x.com"
    assert result["_contact"]["outcome"] == "given"


def test_a_blocked_fetch_is_not_reported_as_an_empty_site(monkeypatch):
    """The Indeed lesson: a site that could not be READ tells you nothing about
    whether the firm publishes an address. Conflating the two makes you act on
    the wrong conclusion, and there is no signal later that you did."""
    monkeypatch.setattr(F, "fetch", lambda url, **kw: ("", "HTTP 403"))
    result = F.enrich({"company": "Blocked", "website": "https://blocked.co.uk"},
                      config={"scraper": {"contact_paths": ["/"], "delay_seconds": 0}})
    assert result["_contact"]["outcome"] == "fetch-failed"
    assert result["_contact"]["errors"]
