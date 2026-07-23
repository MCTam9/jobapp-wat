"""Tests for the browser-driver selection in tools/_browser.py — specifically the
`own` apply driver (real Chrome, home IP, NO proxy) that takes the apply flow off
the residential proxy so reCAPTCHA/Turnstile don't flag the proxy IP at submit.

Pure/plumbing only — no browser is launched. We assert driver *selection* and that
the apply tools force `own` independently of scraping's global JOBAPP_BROWSER_DRIVER.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import _browser  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """Start each test from a known env so leftover shell vars don't leak in."""
    for k in ("JOBAPP_BROWSER_DRIVER", "JOBAPP_APPLY_DRIVER",
              "ADSPOWER_JOBAPP_PROFILE_ID"):
        monkeypatch.delenv(k, raising=False)
    yield


def test_select_driver_accepts_own(monkeypatch):
    monkeypatch.setenv("JOBAPP_BROWSER_DRIVER", "own")
    assert _browser._select_driver(None) == "own"


def test_explicit_profile_id_still_forces_adspower(monkeypatch):
    # A truthy AdsPower profile id always wins, even with own set globally.
    monkeypatch.setenv("JOBAPP_BROWSER_DRIVER", "own")
    assert _browser._select_driver("k1dgshre") == "adspower"


def test_apply_driver_default_is_own(monkeypatch):
    # Even when scraping's global driver is proxy, apply defaults to own.
    monkeypatch.setenv("JOBAPP_BROWSER_DRIVER", "proxy")
    assert _browser.apply_driver_default() == "own"


def test_apply_driver_default_override(monkeypatch):
    monkeypatch.setenv("JOBAPP_APPLY_DRIVER", "proxy")
    assert _browser.apply_driver_default() == "proxy"


def test_use_apply_driver_sets_process_env_without_touching_intent(monkeypatch):
    # Scraping global is proxy; use_apply_driver flips THIS process to own so an
    # apply tool won't route through the proxy, while the value it returns is own.
    monkeypatch.setenv("JOBAPP_BROWSER_DRIVER", "proxy")
    resolved = _browser.use_apply_driver(None)
    assert resolved == "own"
    assert _browser._select_driver(None) == "own"


def test_use_apply_driver_defers_to_adspower_profile(monkeypatch):
    # An explicit AdsPower profile id short-circuits to adspower and does NOT
    # clobber the driver env to own.
    monkeypatch.setenv("JOBAPP_BROWSER_DRIVER", "proxy")
    assert _browser.use_apply_driver("k1dgshre") == "adspower"


def test_own_context_kwargs_spoof_nothing():
    # The own path must present a genuine fingerprint — no UA/locale/timezone/viewport
    # override (those would re-introduce inconsistency tells on a real Chrome/real IP).
    kw = _browser._own_context_kwargs()
    for spoof in ("user_agent", "locale", "timezone_id", "viewport", "device_scale_factor"):
        assert spoof not in kw, f"own path must not set {spoof}"
    assert kw.get("no_viewport") is True


def test_launch_apply_session_own_needs_no_proxy(monkeypatch):
    # With use_proxy=False (the default) a missing JOBAPP_PROXY must NOT raise —
    # the own path is deliberately proxy-free. We stop before a real launch by
    # faking the playwright factory, asserting proxy=None reaches the launcher.
    monkeypatch.delenv("JOBAPP_PROXY", raising=False)
    captured = {}

    def _fake_launch_persistent(pw, profile_dir, *, headless, proxy, args, use_chrome, kwargs):
        captured["proxy"] = proxy
        captured["use_chrome"] = use_chrome
        raise _StopLaunch  # bail out before touching a real browser

    class _StopLaunch(Exception):
        pass

    monkeypatch.setattr(_browser, "_launch_persistent", _fake_launch_persistent)
    monkeypatch.setattr(_browser, "_sync_playwright_factory",
                        lambda: (_FakePWFactory, False))

    with pytest.raises(_StopLaunch):
        with _browser.launch_apply_session(profile_dir=str(ROOT / ".tmp" / "t_own"),
                                           cdp_port=9333, use_proxy=False) as _:
            pass
    assert captured["proxy"] is None       # no proxy on the own path
    assert captured["use_chrome"] is True  # real Chrome binary


class _FakeCtx:
    def __enter__(self):
        return _FakePW()

    def __exit__(self, *a):
        return False


class _FakePW:
    class chromium:  # noqa: N801
        pass


def _FakePWFactory():  # noqa: N802 — mimics sync_playwright() returning a context mgr
    return _FakeCtx()
