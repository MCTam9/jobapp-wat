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


# --------------------------------------------------------------------------- #
# Parallel workers and the persistent profile lock (2026-09-15).
#
# Two scrape workers ran concurrently, both were told to set
# JOBAPP_BROWSER_PROFILE_DIR="" for an ephemeral context as the docstring said,
# and under the default undetected mode that value is overridden to the shared
# undetected dir. They collided on its single-instance lock, the handler reported
# "real Chrome unavailable", and every call fell back to bundled Chromium, which
# is one of the configurations patchright explicitly warns against. The stealth
# degraded exactly when the work was scaled up and the log named the wrong cause.
# --------------------------------------------------------------------------- #
class _FakeChromium:
    """Records launch attempts and fails them on demand, no browser involved."""

    def __init__(self, fail_dirs, exc_message):
        self.fail_dirs = fail_dirs
        self.exc_message = exc_message
        self.calls = []

    def launch_persistent_context(self, profile_dir, **kwargs):
        self.calls.append({"profile_dir": profile_dir,
                           "channel": kwargs.get("channel")})
        if profile_dir in self.fail_dirs:
            raise RuntimeError(self.exc_message)
        return f"context:{profile_dir}"


class _FakePw:
    def __init__(self, chromium):
        self.chromium = chromium


LOCK_MSG = ("Failed to create a ProcessSingleton for your profile directory. "
            "This means that running multiple instances would start multiple "
            "browser processes rather than opening a new window")


def test_a_profile_lock_is_not_reported_as_a_missing_chrome_channel(capsys):
    """The two failures need different answers, so they must not share a handler."""
    chromium = _FakeChromium(fail_dirs={"/tmp/p"}, exc_message=LOCK_MSG)
    with pytest.raises(_browser.ProfileLocked):
        _browser._launch_persistent(_FakePw(chromium), "/tmp/p", headless=True,
                                    proxy=None, args=[], use_chrome=True, kwargs={})
    # It must NOT have retried the same locked dir with bundled Chromium, which is
    # what silently cost the real-Chrome fingerprint.
    assert len(chromium.calls) == 1
    assert chromium.calls[0]["channel"] == "chrome"
    assert "falling back to bundled Chromium" not in capsys.readouterr().out


def test_a_genuinely_missing_chrome_channel_still_falls_back(capsys):
    """The original behaviour has to survive: no Chrome installed is a real case
    and bundled Chromium is the right answer to it."""
    chromium = _FakeChromium(fail_dirs=set(), exc_message="")

    calls = []

    def launch(profile_dir, **kwargs):
        calls.append(kwargs.get("channel"))
        if kwargs.get("channel") == "chrome":
            raise RuntimeError("Chromium distribution 'chrome' is not found")
        return "context"

    chromium.launch_persistent_context = launch
    got = _browser._launch_persistent(_FakePw(chromium), "/tmp/p", headless=True,
                                      proxy=None, args=[], use_chrome=True, kwargs={})
    assert got == "context"
    assert calls == ["chrome", None]
    assert "falling back to bundled Chromium" in capsys.readouterr().out


def test_a_lock_on_the_chromium_path_also_raises():
    """use_chrome=False reaches the second launch directly; a lock there was
    previously an unhandled raise with no explanation attached."""
    chromium = _FakeChromium(fail_dirs={"/tmp/p"}, exc_message=LOCK_MSG)
    with pytest.raises(_browser.ProfileLocked):
        _browser._launch_persistent(_FakePw(chromium), "/tmp/p", headless=True,
                                    proxy=None, args=[], use_chrome=False, kwargs={})


def test_a_non_lock_failure_on_the_chromium_path_is_not_swallowed():
    chromium = _FakeChromium(fail_dirs={"/tmp/p"}, exc_message="disk is full")
    with pytest.raises(RuntimeError) as e:
        _browser._launch_persistent(_FakePw(chromium), "/tmp/p", headless=True,
                                    proxy=None, args=[], use_chrome=False, kwargs={})
    assert not isinstance(e.value, _browser.ProfileLocked)


def test_worker_profile_dir_is_private_to_this_process():
    """Keyed on the pid, so two workers that both lose the race cannot collide
    with each other on the way out of the collision."""
    import os
    got = _browser._worker_profile_dir("/tmp/pw_profile_undetected")
    assert got == f"/tmp/pw_profile_undetected.w{os.getpid()}"
    assert got != "/tmp/pw_profile_undetected"
    # A trailing slash must not produce a doubled separator.
    assert _browser._worker_profile_dir("/tmp/p/") == f"/tmp/p.w{os.getpid()}"


def test_lock_detection_reads_the_real_chrome_message():
    assert _browser._is_profile_lock_error(RuntimeError(LOCK_MSG))
    assert _browser._is_profile_lock_error(RuntimeError("SingletonLock exists"))
    assert _browser._is_profile_lock_error(RuntimeError("profile is already in use"))
    assert not _browser._is_profile_lock_error(
        RuntimeError("Chromium distribution 'chrome' is not found"))
