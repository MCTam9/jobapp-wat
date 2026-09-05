"""Tests for the LIVE autofill tool (tools/apply/form_autofill_live.py).

Two layers:
  * pure — build_plan / mapping precedence / never-submit safety (no browser);
  * live-fixture (headless, `direct` Chromium, no proxy/CDP) — proves the scanner
    pierces an OPEN shadow root and a nested iframe, which the old BeautifulSoup
    pass could not see, and that a live fill via our data-jobapp-fid tag works.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

from apply import form_autofill_live as live  # noqa: E402
from apply import form_extract_fields as fe    # noqa: E402
from apply import form_fill_fields as ff       # noqa: E402
from persona import PERSONA_MASTER, EMAIL, FIRST_NAME, LAST_NAME, PHONE_COMPACT  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
PATTERNS, OVERRIDES = fe.load_field_patterns(ROOT / "config" / "form_field_map.yaml")
ADAPTERS = fe.load_site_adapters(ROOT / "config" / "site_adapters.yaml")
SF = ADAPTERS["successfactors"]

MASTER = PERSONA_MASTER
APP_ANSWERS = {
    "identity": {"first_name": FIRST_NAME, "last_name": LAST_NAME},
    "contact": {"email": EMAIL, "phone": PHONE_COMPACT},
    "address": {"country": "United Kingdom"},
}


def _descriptor(**kw):
    base = {"fid": 1, "tag": "input", "type": "text", "label": "", "name": "", "id": "",
            "placeholder": "", "aria": "", "autocomplete": "", "role": "", "required": False,
            "options": [], "in_shadow": False, "frame": "main"}
    base.update(kw)
    return base


# --------------------------------------------------------------------------- #
# Pure: detection, mapping precedence, plan building, safety
# --------------------------------------------------------------------------- #
def test_detect_ats_successfactors():
    assert fe.detect_ats("<div>Powered by SuccessFactors bizx</div>") == "successfactors"
    assert fe.detect_ats("<div>plain form</div>") == "generic"


def test_detect_adapter_by_marker_and_host():
    name, ad = fe.detect_adapter("... careersection ...", "https://x/y", ADAPTERS)
    assert name == "successfactors" and "combobox" in ad
    # Host match with NO markers in the HTML: the platform domain is what carries
    # the identification when an employer's page gives nothing else away.
    name2, _ = fe.detect_adapter("nothing", "https://career5.sapsf.com/apply", ADAPTERS)
    assert name2 == "successfactors"


def test_field_override_wins_over_generic():
    # adapter field_override maps "Given Name" → first_name at 0.97 (generic would miss it)
    sig = {"label": "Given Name", "name": "", "id": "", "placeholder": "",
           "aria": "", "autocomplete": ""}
    key, conf = fe.map_canonical_key(sig, PATTERNS, OVERRIDES, "successfactors",
                                     SF["field_overrides"])
    assert key == "first_name" and conf == 0.97


def test_build_plan_maps_and_reports_unmatched():
    descriptors = [
        _descriptor(fid=1, label="First Name", name="firstName", type="text"),
        _descriptor(fid=2, label="Email Address", name="email", type="email", in_shadow=True),
        _descriptor(fid=3, label="Country", name="country", type="select",
                    options=["Select…", "United Kingdom", "United States"]),
        _descriptor(fid=4, label="Why do you want to work here?", name="motivation",
                    type="textarea"),
    ]
    plan = live.build_plan(descriptors, {}, APP_ANSWERS, MASTER, None, None,
                           PATTERNS, OVERRIDES, "successfactors", SF)
    by_source = {a.get("source"): a for a in plan["actions"]}
    assert by_source["first_name"]["value"] == FIRST_NAME
    assert by_source["email"]["value"] == EMAIL
    assert by_source["country"]["action"] == "select_option"
    assert by_source["country"]["value"] == "United Kingdom"
    # the free-text question has no canonical key and no answer → unmatched needs_answer
    reasons = {u["reason"] for u in plan["unmatched"]}
    assert "needs_answer" in reasons


def test_free_text_answer_by_label():
    descriptors = [_descriptor(fid=9, label="Why do you want to work here?",
                               name="motivation", type="textarea")]
    answers = {"free_text": {"Why do you want to work here?": "Because Agentforce."}}
    plan = live.build_plan(descriptors, answers, APP_ANSWERS, MASTER, None, None,
                           PATTERNS, OVERRIDES, "successfactors", SF)
    assert plan["actions"] and plan["actions"][0]["value"] == "Because Agentforce."
    assert plan["actions"][0]["action"] == "fill"


def test_plan_only_allowed_actions_and_assert_safe():
    descriptors = [
        _descriptor(fid=1, label="First Name", name="firstName", type="text"),
        _descriptor(fid=2, label="Country", name="country", type="select",
                    options=["United Kingdom"]),
    ]
    plan = live.build_plan(descriptors, {}, APP_ANSWERS, MASTER, None, None,
                           PATTERNS, OVERRIDES, "successfactors", SF)
    assert all(a["action"] in ff.ALLOWED_ACTIONS for a in plan["actions"])
    ff.assert_safe(plan)  # should not raise
    # an injected click must be rejected
    plan["actions"].append({"action": "click", "selector": "button.submit"})
    with pytest.raises(SystemExit):
        ff.assert_safe(plan)


# --------------------------------------------------------------------------- #
# Live fixture (headless direct Chromium) — shadow + iframe piercing
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def sf_page():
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
    page.goto((FIX / "successfactors_form.html").as_uri(), wait_until="load")
    page.wait_for_timeout(300)  # let the web component upgrade
    yield page
    browser.close()
    pw.stop()


def test_scanner_pierces_shadow_and_iframe(sf_page):
    frames, descs = live.scan_frames(sf_page)
    labels = [(d.get("label") or "").lower() for d in descs]
    # shadow-root email field (BeautifulSoup couldn't see this)
    assert any("email" in l for l in labels), f"shadow field missing; got {labels}"
    assert any(d["in_shadow"] for d in descs)
    # iframe phone field lives in a non-main frame
    assert any("phone" in l for l in labels), f"iframe field missing; got {labels}"
    assert any(d["frame"] != "main" for d in descs)
    # every fillable got our stable handle
    assert all(d["fid"] for d in descs)


def test_live_fill_via_fid_into_shadow_root(sf_page):
    frames, descs = live.scan_frames(sf_page)
    email = next(d for d in descs if "email" in (d.get("label") or "").lower())
    frame = frames[email["frame"]]
    loc = frame.locator(f'[data-jobapp-fid="{email["fid"]}"]').first
    loc.fill("alex.rivera@example.com")
    assert loc.input_value() == "alex.rivera@example.com"  # fill pierced the shadow root
