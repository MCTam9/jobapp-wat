"""Shared browser-automation helper — AdsPower-routed Playwright.

Two paths, selected by environment:

  1. AdsPower CDP (default when ADSPOWER_JOBAPP_PROFILE_ID is set): launches an
     AdsPower-managed Chromium profile through the Local API and attaches
     Playwright over CDP. The profile carries the residential proxy + the
     logged-in LinkedIn session, which is what gets us past the bot filters.

  2. Direct Playwright (fallback when no profile id): a plain headless Chromium
     with a desktop fingerprint. Fine for offline fixture capture / testing,
     NOT for live LinkedIn/Indeed (they block datacenter IPs).

The AdsPower path never stops the profile (no /browser/stop call) so the user's
window stays open across runs — lifecycle stays with the AdsPower UI.

    from _browser import open_browser

    with open_browser() as page:
        page.goto(url, wait_until="load")
        html = page.content()
"""
from __future__ import annotations

import json
import os
import random
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from typing import Iterator

from dotenv import load_dotenv
from playwright.sync_api import Page, sync_playwright

load_dotenv()

_DESKTOP_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36"
)
_VIEWPORT = {"width": 1440, "height": 900}
_DEFAULT_ADSPOWER_API = "http://local.adspower.net:50325"


def _adspower_start_profile(profile_id: str, api_key: str, api_base: str) -> str:
    """Launch the AdsPower profile and return its CDP websocket URL. Idempotent:
    if already running, AdsPower returns the existing CDP URL."""
    url = f"{api_base.rstrip('/')}/api/v1/browser/start?user_id={profile_id}"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {api_key}"})
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            payload = json.loads(resp.read())
    except urllib.error.URLError as e:
        raise RuntimeError(
            f"Could not reach AdsPower Local API at {api_base}. Is the AdsPower "
            f"app running with Local API enabled? Underlying error: {e}"
        ) from e
    if payload.get("code") != 0:
        raise RuntimeError(f"AdsPower refused to launch profile {profile_id!r}: {payload}")
    ws = payload.get("data", {}).get("ws", {}).get("puppeteer")
    if not ws:
        raise RuntimeError(f"AdsPower response missing CDP url. Full response: {payload}")
    return ws


@contextmanager
def _open_adspower(profile_id: str) -> Iterator[Page]:
    api_key = os.environ.get("ADSPOWER_API_KEY")
    if not api_key:
        raise RuntimeError("ADSPOWER_API_KEY is missing from environment. See .env.example.")
    api_base = os.environ.get("ADSPOWER_LOCAL_API_URL", _DEFAULT_ADSPOWER_API)
    cdp_url = _adspower_start_profile(profile_id, api_key, api_base)

    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(cdp_url, timeout=15_000)
        try:
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            yield page
        finally:
            # Disconnect Playwright but leave the AdsPower browser running.
            try:
                browser.close()
            except Exception:
                pass


@contextmanager
def open_browser(*, headless: bool = True, profile_id: str | None = None) -> Iterator[Page]:
    """Open a Playwright Page, routed through AdsPower when a profile id is
    configured (explicit arg or ADSPOWER_JOBAPP_PROFILE_ID env), else a direct
    headless Chromium for offline work."""
    effective = profile_id or os.environ.get("ADSPOWER_JOBAPP_PROFILE_ID")
    if effective:
        with _open_adspower(effective) as page:
            yield page
        return

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless)
        context = browser.new_context(
            user_agent=_DESKTOP_UA, viewport=_VIEWPORT,
            locale="en-GB", timezone_id="Europe/London",
        )
        page = context.new_page()
        try:
            yield page
        finally:
            context.close()
            browser.close()


def settle(page: Page, *, min_s: float = 2.0, max_s: float = 4.0) -> None:
    """Wait for the network to quiet, then a humanised pause + light scroll.
    Best-effort — never fails the run on a settle hiccup."""
    try:
        page.wait_for_load_state("networkidle", timeout=12_000)
    except Exception:
        pass
    time.sleep(random.uniform(min_s, max_s))
    try:
        page.mouse.wheel(0, 700)
        time.sleep(random.uniform(0.8, 1.6))
    except Exception:
        pass


def polite_delay(min_seconds: float = 2.0, max_seconds: float = 5.0) -> None:
    """Pause between page fetches to look human and respect rate limits."""
    time.sleep(random.uniform(min_seconds, max_seconds))
