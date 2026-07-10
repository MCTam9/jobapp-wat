"""Tests for tools/apply/select_yesno.py — the custom Yes/No question selector.

Live-fixture (headless direct Chromium, no proxy/CDP): proves the scanner finds
Yes/No groups WITH their question text across an OPEN shadow root AND a nested
iframe (the exact Ashby structure that left these `unmatched` in the fillers),
resolves accessible names for both wrapping-label and sibling-labelled checkboxes,
clicks the requested option, leaves the others untouched, and never clicks the
submit control or navigates.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from apply import select_yesno as yn  # noqa: E402

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def yn_page():
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        pytest.skip("playwright not installed")
    pw = None
    try:
        pw = sync_playwright().start()
        browser = pw.chromium.launch(headless=True)
    except Exception as e:
        if pw:
            pw.stop()
        pytest.skip(f"chromium unavailable: {e}")
    page = browser.new_context().new_page()
    page.goto((FIX / "yesno_form.html").as_uri(), wait_until="load")
    page.wait_for_timeout(300)  # let the web component upgrade + iframe render
    yield page
    browser.close()
    pw.stop()


def _iframe(page):
    return next(f for f in page.frames if f != page.main_frame)


def _shadow_checked(page, cid):
    return page.evaluate(
        "(id) => document.querySelector('yn-shadow').shadowRoot.getElementById(id).checked", cid)


def test_scan_finds_groups_across_shadow_and_iframe(yn_page):
    groups = yn.scan_groups(yn_page)
    qs = [g["question"].lower() for g in groups]
    assert len(groups) == 2, qs
    assert any("authorized to work" in q for q in qs), qs   # shadow-root question
    assert any("visa sponsorship" in q for q in qs), qs     # iframe question


def test_selects_requested_option_and_never_submits(yn_page):
    groups = yn.scan_groups(yn_page)
    # authorized -> Yes  (shadow root, wrapping-label checkbox)
    g1 = next(g for g in groups if "authorized to work" in g["question"].lower())
    yn._click_option(g1["frame"], g1["gid"], "yes")
    # visa sponsorship -> No  (iframe, sibling-labelled checkbox)
    g2 = next(g for g in groups if "visa sponsorship" in g["question"].lower())
    yn._click_option(g2["frame"], g2["gid"], "no")

    # the requested options are selected, their opposites are not
    assert _shadow_checked(yn_page, "q1yes") is True
    assert _shadow_checked(yn_page, "q1no") is False
    fr = _iframe(yn_page)
    assert fr.evaluate("() => document.getElementById('q2no').checked") is True
    assert fr.evaluate("() => document.getElementById('q2yes').checked") is False

    # never-submit: the submit button (text is not Yes/No) was never clicked
    assert not yn_page.evaluate("() => window.__submitted")


def test_click_option_refuses_submit_typed_control(yn_page):
    # tag the submit button as if it were a Yes/No option, then confirm the guard
    # refuses to click a submit-typed control.
    yn_page.evaluate("() => document.getElementById('sub').setAttribute('data-jobapp-yn', '99:yes')")
    with pytest.raises(RuntimeError):
        yn._click_option(yn_page.main_frame, 99, "yes")
    assert not yn_page.evaluate("() => window.__submitted")
