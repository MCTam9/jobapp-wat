"""Shared browser-automation helper — Playwright with three selectable drivers.

Which driver is used is decided by `JOBAPP_BROWSER_DRIVER` (env) and whether an
explicit `profile_id` is passed:

  1. AdsPower CDP  (driver "adspower"; also auto-selected when a profile id is
     configured and no driver override is set): launches an AdsPower-managed
     Chromium profile through the Local API and attaches Playwright over CDP.
     The profile carries the residential proxy + logged-in session.
     NOTE: AdsPower's Local API is a PAID feature — on a free-tier account both
     browser/start and user/list return "only available in paid subscriptions",
     so this driver is dead on a free plan. Use "proxy" instead.

  2. Proxy Playwright  (driver "proxy"): launches a local Chromium bound to the
     residential proxy in `JOBAPP_PROXY` (host:port:user:pass) with a desktop
     fingerprint + a light stealth init-script (navigator.webdriver, languages,
     plugins, WebGL vendor). This is the AdsPower-free path for live scraping —
     the residential IP is what gets us past datacenter-IP bot filters. It has
     NO logged-in session, so it works for guest job search, not the apply flow.
     Set JOBAPP_HEADFUL=1 to run headful if a board challenges the headless UA.

  3. Direct Playwright  (driver "direct"; auto-selected when nothing else is
     configured): a plain headless Chromium, no proxy. Fine for offline fixture
     capture / testing, NOT for live LinkedIn/Indeed (they block datacenter IPs).

The AdsPower path never stops the profile (no /browser/stop call) so the user's
window stays open across runs — lifecycle stays with the AdsPower UI.

    from _browser import open_browser

    with open_browser() as page:            # driver from JOBAPP_BROWSER_DRIVER
        page.goto(url, wait_until="load")
        html = page.content()
"""
from __future__ import annotations

import json
import os
import random
import re
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from dotenv import load_dotenv
from playwright.sync_api import Page, sync_playwright

load_dotenv()

_DESKTOP_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
)
_VIEWPORT = {"width": 1440, "height": 900}
_DEFAULT_ADSPOWER_API = "http://local.adspower.net:50325"

# Repo root (tools/_browser.py → parents[1]); persistent profile lives under .tmp
# (gitignored, disposable) so a solved Cloudflare `cf_clearance` cookie + asset
# cache survive across runs instead of every fetch being a cold, re-challenged
# browser. This is the single biggest anti-Cloudflare + bandwidth win.
_REPO_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_PROFILE_DIR = _REPO_ROOT / ".tmp" / "pw_profile"
# Persistent profile the APPLY flow reuses (portal login + multi-step form state).
# Created by tools/scraping/login_session.py; same default so "log in once, then
# apply" just works.
_DEFAULT_APPLY_PROFILE = _REPO_ROOT / ".sessions" / "linkedin"

# Resource types safe to drop — cuts residential-proxy bandwidth (the metered
# cost) by ~70% on image-heavy boards. JD/search text is HTML, never images, and
# Cloudflare's challenge runs via scripts (kept), so blocking these is safe.
_BLOCK_RESOURCE_TYPES = {"image", "media", "font"}

# LESSON (2026-07-03): over-injected JS stealth is itself a Cloudflare tell — a
# `navigator.webdriver` getter returning undefined, or a WebGL getParameter
# override whose .toString() is non-native, FAILS the managed challenge and, on a
# Mac UA, spoofing WebGL to "Intel" is an internal inconsistency (Macs report
# Apple GPU). So we now inject the MINIMUM: `--disable-blink-features=Automation
# ControlledPatch` (launch arg) makes navigator.webdriver false natively, and
# locale sets navigator.languages. The only JS patch left is the well-known
# headless permission/Notification inconsistency, which is a genuine consistency
# fix, not a spoof. Real headful (JOBAPP_HEADFUL=1) + a persisted profile is what
# actually clears the challenge — not more injection.
_STEALTH_JS = """
try {
  const _q = navigator.permissions && navigator.permissions.query;
  if (_q) navigator.permissions.query = (p) => (
    p && p.name === 'notifications'
      ? Promise.resolve({state: Notification.permission})
      : _q(p)
  );
} catch (e) {}
"""

# Cloudflare / anti-bot interstitial fingerprints (lower-cased title or body).
_CHALLENGE_MARKERS = (
    "just a moment", "additional verification required", "checking your browser",
    "cf-mitigated", "troubleshooting cloudflare", "verify you are human",
    "enable javascript and cookies to continue",
)


def resolve_proxy() -> dict | None:
    """Parse the residential proxy from env into a Playwright `proxy=` dict, or
    None if unconfigured. Accepts the single `JOBAPP_PROXY=host:port:user:pass`
    line (same format create_profile.py reads) or the discrete
    JOBAPP_PROXY_HOST/PORT/USER/PASSWORD vars. `JOBAPP_PROXY_TYPE` (http|socks5,
    default http) picks the scheme. Raises ValueError on a malformed combined
    line so the caller fails loudly rather than launching un-proxied."""
    ptype = (os.environ.get("JOBAPP_PROXY_TYPE") or "http").strip().lower()
    combined = (os.environ.get("JOBAPP_PROXY") or "").strip()
    if combined:
        parts = combined.split(":")
        if len(parts) != 4:
            raise ValueError(
                "JOBAPP_PROXY must be 'host:port:user:pass' (4 colon-separated "
                f"parts); got {len(parts)}."
            )
        host, port, user, pwd = (p.strip() for p in parts)
    else:
        host = (os.environ.get("JOBAPP_PROXY_HOST") or "").strip()
        port = (os.environ.get("JOBAPP_PROXY_PORT") or "").strip()
        user = (os.environ.get("JOBAPP_PROXY_USER") or "").strip()
        pwd = (os.environ.get("JOBAPP_PROXY_PASSWORD") or "").strip()
    if not (host and port):
        return None
    scheme = "socks5" if ptype.startswith("socks") else "http"
    proxy: dict = {"server": f"{scheme}://{host}:{port}"}
    if user:
        proxy["username"] = user
    if pwd:
        proxy["password"] = pwd
    return proxy


def _env_flag(name: str, default: bool = False) -> bool:
    val = (os.environ.get(name) or "").strip().lower()
    if not val:
        return default
    return val in ("1", "true", "yes", "on")


def _sync_playwright_factory():
    """Return (sync_playwright, undetected). With JOBAPP_UNDETECTED=1 use
    `patchright` — a drop-in Playwright fork that hides the CDP `Runtime.enable`
    leak and other automation tells that vanilla Playwright exposes (which is what
    Cloudflare's managed challenge detects, and what AdsPower's patched kernel hid).
    Falls back to stock Playwright if patchright isn't installed."""
    if _env_flag("JOBAPP_UNDETECTED"):
        try:
            from patchright.sync_api import sync_playwright as _sp  # noqa: PLC0415
            return _sp, True
        except Exception as e:  # pragma: no cover
            print(f"  _browser: JOBAPP_UNDETECTED set but patchright unavailable "
                  f"({e}); falling back to stock playwright.", flush=True)
    return sync_playwright, False


def _context_kwargs() -> dict:
    """Context options that keep the fingerprint internally consistent (Mac UA →
    Mac-ish scale factor, en-GB → London tz)."""
    return dict(
        user_agent=_DESKTOP_UA, viewport=_VIEWPORT,
        locale="en-GB", timezone_id="Europe/London",
        device_scale_factor=2,          # macOS retina, consistent with the Mac UA
        java_script_enabled=True,
    )


def _install_asset_blocking(context) -> None:
    """Abort image/media/font requests to save residential-proxy bandwidth.
    Opt-out with JOBAPP_BLOCK_ASSETS=0 (e.g. if a board lazy-renders text via a
    canvas/image, which none of ours do)."""
    if not _env_flag("JOBAPP_BLOCK_ASSETS", default=True):
        return

    def _route(route):
        try:
            if route.request.resource_type in _BLOCK_RESOURCE_TYPES:
                route.abort()
            else:
                route.continue_()
        except Exception:
            try:
                route.continue_()
            except Exception:
                pass

    context.route("**/*", _route)


@contextmanager
def _open_proxy(headless: bool) -> Iterator[Page]:
    """Local Chromium bound to the residential proxy, AdsPower-free.

    Uses a PERSISTENT profile dir by default so a solved Cloudflare cf_clearance
    cookie + HTTP cache survive across runs (set JOBAPP_BROWSER_PROFILE_DIR="" to
    force a fresh ephemeral context, e.g. for parallel workers — a persistent dir
    is single-instance and would lock). Headful via JOBAPP_HEADFUL=1 (needed to
    clear managed challenges). Sandbox is left ON (no --no-sandbox) for safety."""
    proxy = resolve_proxy()
    if not proxy:
        raise RuntimeError(
            "JOBAPP_BROWSER_DRIVER=proxy but no proxy is configured. Set "
            "JOBAPP_PROXY='host:port:user:pass' in .env."
        )
    if "username" not in proxy:
        print("  _browser: WARNING — proxy has no credentials (open proxy?); "
              "residential providers normally require auth.", flush=True)
    pw_factory, undetected = _sync_playwright_factory()
    launch_headless = headless and not _env_flag("JOBAPP_HEADFUL")
    # patchright manages its own stealth — extra automation-flag args and our JS
    # patches would fight it, so drop them in undetected mode.
    args = [] if undetected else ["--disable-blink-features=AutomationControlled"]
    # Persistence is OPT-IN (JOBAPP_BROWSER_PROFILE_DIR set to a path). Default is
    # a fresh EPHEMERAL context. LESSON (2026-07-03): a persistent profile only
    # helps if we can actually SOLVE a challenge (to bank cf_clearance) — for
    # Cloudflare managed challenges we can't, so the profile instead accumulates a
    # FLAGGED fingerprint and gets *harder*-challenged than a fresh context. Point
    # this at a dir only to reuse a cf_clearance you solved manually on this IP.
    profile_dir = (os.environ.get("JOBAPP_BROWSER_PROFILE_DIR") or "").strip()

    with pw_factory() as pw:
        browser = None
        if profile_dir:
            Path(profile_dir).mkdir(parents=True, exist_ok=True)
            context = pw.chromium.launch_persistent_context(
                profile_dir, headless=launch_headless, proxy=proxy, args=args,
                **_context_kwargs(),
            )
        else:
            browser = pw.chromium.launch(headless=launch_headless, proxy=proxy, args=args)
            context = browser.new_context(**_context_kwargs())
        if not undetected:
            context.add_init_script(_STEALTH_JS)
        _install_asset_blocking(context)
        page = context.pages[0] if context.pages else context.new_page()
        try:
            yield page
        finally:
            for closer in (context.close, (browser.close if browser else None)):
                if closer is None:
                    continue
                try:
                    closer()
                except Exception:
                    pass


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


def _select_driver(profile_id: str | None) -> str:
    """Decide which browser path to use. An explicit truthy `profile_id` always
    means AdsPower (the apply/instagram tools that need a logged-in session).
    Otherwise `JOBAPP_BROWSER_DRIVER` (adspower|proxy|direct) wins; with none
    set, fall back to the legacy auto rule: AdsPower if a profile id is
    configured, else direct."""
    if profile_id:
        return "adspower"
    driver = (os.environ.get("JOBAPP_BROWSER_DRIVER") or "").strip().lower()
    if driver in ("adspower", "proxy", "direct"):
        return driver
    return "adspower" if os.environ.get("ADSPOWER_JOBAPP_PROFILE_ID") else "direct"


@contextmanager
def open_browser(*, headless: bool = True, profile_id: str | None = None) -> Iterator[Page]:
    """Open a Playwright Page via the configured driver (see module docstring and
    `_select_driver`): AdsPower CDP, residential-proxy Chromium, or a plain
    direct Chromium for offline work."""
    driver = _select_driver(profile_id)

    if driver == "adspower":
        effective = profile_id or os.environ.get("ADSPOWER_JOBAPP_PROFILE_ID")
        if not effective:
            raise RuntimeError(
                "driver 'adspower' needs ADSPOWER_JOBAPP_PROFILE_ID (or a "
                "profile_id arg). Set JOBAPP_BROWSER_DRIVER=proxy for the "
                "AdsPower-free residential-proxy path."
            )
        with _open_adspower(effective) as page:
            yield page
        return

    if driver == "proxy":
        with _open_proxy(headless) as page:
            yield page
        return

    # driver == "direct": plain headless Chromium, no proxy (offline/testing).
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


@contextmanager
def open_apply_browser(*, profile_id: str | None = None) -> Iterator[Page]:
    """Headful browser for the APPLY flow, which needs a persisted, logged-in
    session (portal login + multi-step form state kept across the fill).

    - AdsPower when a profile id is set (explicit `profile_id`, or
      JOBAPP_BROWSER_DRIVER=adspower with ADSPOWER_JOBAPP_PROFILE_ID) — the
      original behaviour, preserved.
    - Otherwise the proxy driver bound to the persistent apply-session profile
      (JOBAPP_APPLY_PROFILE_DIR or JOBAPP_BROWSER_PROFILE_DIR, default
      .sessions/linkedin). Create/refresh that session with
      `python tools/scraping/login_session.py` before applying.

    Always headful — a visible window is required so the user verifies and submits.
    """
    if _select_driver(profile_id) == "proxy":
        prof = (os.environ.get("JOBAPP_APPLY_PROFILE_DIR")
                or os.environ.get("JOBAPP_BROWSER_PROFILE_DIR")
                or str(_DEFAULT_APPLY_PROFILE))
        if not Path(prof).exists():
            print(f"  _browser: WARNING — apply session profile {prof!r} does not "
                  "exist yet, so you are NOT logged in. Run "
                  "`python tools/scraping/login_session.py` first (portal logins "
                  "and LinkedIn Easy Apply need a live session).", flush=True)
        prev = os.environ.get("JOBAPP_BROWSER_PROFILE_DIR")
        os.environ["JOBAPP_BROWSER_PROFILE_DIR"] = prof   # persistent, not ephemeral
        try:
            with open_browser(headless=False, profile_id=profile_id) as page:
                yield page
        finally:
            if prev is None:
                os.environ.pop("JOBAPP_BROWSER_PROFILE_DIR", None)
            else:
                os.environ["JOBAPP_BROWSER_PROFILE_DIR"] = prev
    else:
        with open_browser(headless=False, profile_id=profile_id) as page:
            yield page


# --------------------------------------------------------------------------- #
# Live apply session: one long-lived headful CDP browser the human drives (login
# + wizard navigation), that the live fill tool re-attaches to over CDP. Keeping
# ONE process alive is what lets login cookies, wizard position and solved
# captchas survive across separate tool calls (a launch-per-call tool can't share
# the persistent profile — it's single-instance-locked).
# --------------------------------------------------------------------------- #
# Portal presets. profile_dir is per-portal + gitignored so cookie jars never mix
# (a flagged SuccessFactors jar must not contaminate the LinkedIn session).
APPLY_PORTALS = {
    "linkedin":    {"url": "https://www.linkedin.com/login", "success": "/feed",
                    "slug": "linkedin"},
    "sap_ey":      {"url": "https://careers.ey.com/ey/", "success": "careersection",
                    "slug": "sap_ey"},
    "sap_dentons": {"url": "https://dentons.jobs/", "success": "careersection",
                    "slug": "sap_dentons"},
}
_DEFAULT_CDP_PORT = 9222


def apply_profile_dir(portal: str | None = None, slug: str | None = None) -> Path:
    """Per-portal persistent profile dir under .sessions/ (gitignored). Falls back
    to a bare slug or 'linkedin' so an unknown portal still gets its own jar."""
    s = slug or (APPLY_PORTALS.get(portal or "", {}) or {}).get("slug") or (portal or "linkedin")
    return _REPO_ROOT / ".sessions" / s


@contextmanager
def launch_apply_session(*, profile_dir: str, cdp_port: int = _DEFAULT_CDP_PORT) -> Iterator[Page]:
    """Launch the headful apply browser bound to the residential proxy + a
    PERSISTENT per-portal profile, exposing a CDP endpoint on `cdp_port` so the
    live fill tool can attach to THIS SAME process. The human logs in and
    navigates in this window; it stays open until the caller exits. Assets are NOT
    blocked (the human needs the real UI). Never submits — it just opens a window."""
    proxy = resolve_proxy()
    if not proxy:
        raise RuntimeError(
            "apply session needs a proxy: set JOBAPP_PROXY='host:port:user:pass' in .env."
        )
    pw_factory, undetected = _sync_playwright_factory()
    args = [f"--remote-debugging-port={int(cdp_port)}"]
    if not undetected:
        args.append("--disable-blink-features=AutomationControlled")
    Path(profile_dir).mkdir(parents=True, exist_ok=True)
    with pw_factory() as pw:
        context = pw.chromium.launch_persistent_context(
            profile_dir, headless=False, proxy=proxy, args=args, **_context_kwargs(),
        )
        if not undetected:
            context.add_init_script(_STEALTH_JS)
        page = context.pages[0] if context.pages else context.new_page()
        try:
            yield page
        finally:
            try:
                context.close()
            except Exception:
                pass


def _pick_apply_tab(pages: list, url_contains: str | None):
    """Choose the application tab: one whose URL contains `url_contains` (portal
    host), else the last real (non-blank) tab."""
    real = [p for p in pages
            if p.url and not p.url.startswith(("about:", "chrome://"))]
    if url_contains:
        for p in real:
            if url_contains.lower() in p.url.lower():
                return p
    if real:
        return real[-1]
    return pages[-1] if pages else None


@contextmanager
def attach_apply_session(*, cdp_port: int = _DEFAULT_CDP_PORT,
                         url_contains: str | None = None) -> Iterator[Page]:
    """Attach over CDP to a running apply session (started by launch_apply_session
    / apply_session.py) and yield the application tab. Leaves the browser, its
    context, its pages AND the human's window fully intact on exit — it only drops
    the CDP client connection. Stock playwright is fine for the connect side —
    patchright is only needed at launch.

    IMPORTANT: never call `browser.close()` here. Over a CDP connection that closes
    the remote pages/window — which would destroy the very window the human needs
    to review + submit. We just let the process exit; the socket drops cleanly."""
    endpoint = f"http://127.0.0.1:{int(cdp_port)}"
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.connect_over_cdp(endpoint, timeout=15_000)
        except Exception as e:
            raise RuntimeError(
                f"could not attach to an apply session at {endpoint}. Start one "
                f"first: python tools/apply/apply_session.py start --portal <name>. "
                f"Underlying error: {e}"
            ) from e
        pages = [p for ctx in browser.contexts for p in ctx.pages]
        page = _pick_apply_tab(pages, url_contains)
        if page is None:
            raise RuntimeError(
                f"attached to {endpoint} but found no open tab — navigate the "
                "apply-session window to the application form first."
            )
        # Do NOT close browser/context/page — dropping the CDP client on block exit
        # leaves the human's window untouched.
        yield page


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


# Common "accept cookies" controls. Many ATS/career sites render the actual form
# only AFTER the consent banner is dismissed, so the apply flow clicks one of
# these first (best-effort, never fatal) before extracting/filling.
_COOKIE_ACCEPT_SELECTORS = [
    "#onetrust-accept-btn-handler",                                  # OneTrust
    "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",        # Cookiebot
    "#CybotCookiebotDialogBodyButtonAccept",
    "button[aria-label*='accept all' i]",
    "button[aria-label*='accept cookies' i]",
    "[data-testid*='accept' i]",
]
_COOKIE_ACCEPT_TEXTS = ("accept all", "accept cookies", "allow all", "i agree",
                        "accept & close", "accept and continue", "got it")


def dismiss_cookies(page: Page) -> bool:
    """Best-effort click of a cookie-consent 'accept' button so a form gated
    behind the banner can render. Returns True if something was clicked. Never
    raises — a missing banner is the normal case."""
    for sel in _COOKIE_ACCEPT_SELECTORS:
        try:
            el = page.locator(sel).first
            if el.count() and el.is_visible():
                el.click(timeout=3_000)
                page.wait_for_timeout(600)
                return True
        except Exception:
            continue
    # Text fallback: a button/role=button whose visible text is an accept phrase.
    try:
        btns = page.locator("button, [role='button']")
        for i in range(min(btns.count(), 40)):
            el = btns.nth(i)
            try:
                if not el.is_visible():
                    continue
                txt = (el.inner_text(timeout=800) or "").strip().lower()
            except Exception:
                continue
            if any(t in txt for t in _COOKIE_ACCEPT_TEXTS) and len(txt) < 40:
                try:
                    el.click(timeout=3_000)
                    page.wait_for_timeout(600)
                    return True
                except Exception:
                    continue
    except Exception:
        pass
    return False


def is_challenged(page: Page) -> bool:
    """True if the current page looks like a Cloudflare / anti-bot interstitial
    (checked cheaply via <title> first, then a short body sniff)."""
    try:
        title = (page.title() or "").lower()
    except Exception:
        title = ""
    if any(m in title for m in _CHALLENGE_MARKERS):
        return True
    try:
        body = (page.inner_text("body", timeout=2_000) or "").lower()[:800]
    except Exception:
        body = ""
    return any(m in body for m in _CHALLENGE_MARKERS)


def goto_resilient(page: Page, url: str, *, wait_until: str = "domcontentloaded",
                   timeout: int = 60_000, cf_wait_s: float = 40.0) -> bool:
    """Navigate to `url` and, if a Cloudflare managed challenge is shown, give its
    JS time to solve + redirect. A patched browser (JOBAPP_UNDETECTED=1) passes
    the probe — the interstitial then shows "Verification successful, waiting for
    … to respond" and issues a cf_clearance cookie — so once we're past it a
    reload serves the real page. We poll for the markers to clear and try one
    reload mid-way (cf_clearance is set by then).

    Returns True if a real page is showing, False if still challenged after
    `cf_wait_s`. Never raises on the challenge path — callers decide what to do
    with a False (e.g. mark the JD blocked)."""
    page.goto(url, wait_until=wait_until, timeout=timeout)
    if not is_challenged(page):
        return True
    deadline = time.time() + cf_wait_s
    reloaded = False
    while time.time() < deadline:
        page.wait_for_timeout(1_500)
        try:
            page.wait_for_load_state("networkidle", timeout=4_000)
        except Exception:
            pass
        if not is_challenged(page):
            return True
        # Past the half-way mark, cf_clearance is usually set — one reload then
        # serves the real page instead of the (cached) interstitial DOM.
        if not reloaded and time.time() > deadline - cf_wait_s / 2:
            reloaded = True
            try:
                page.reload(wait_until=wait_until, timeout=20_000)
            except Exception:
                pass
    return not is_challenged(page)


# A repeatable-section "Add another …" control (e.g. a second Education entry).
_ADD_SECTION_RE = re.compile(r"\badd\b.*\b(another|more|education|employment|"
                             r"experience|school|degree|entry)\b|^\s*\+\s*add\b", re.I)
# Anything that could submit the form or leave the page — never click these.
_SUBMIT_LIKE_RE = re.compile(r"\b(submit|apply|continue|next|previous|back|save|"
                             r"finish|review|send|cancel|close)\b", re.I)


def _find_add_button(page: Page, hint: str | None):
    """Return (locator, text) for an in-page 'Add another …' control, or (None, "").
    Matches visible text against the add-section pattern and refuses any submit-like
    text. If `hint` is given, the button's text MUST contain it (no fallback) — so a
    hint that matches no button clicks nothing, rather than wrongly clicking another
    section's button. With no hint, returns the first add-section control found."""
    hint = (hint or "").strip().lower()
    candidates = page.locator("button, [role='button'], a")
    for i in range(min(candidates.count(), 200)):
        el = candidates.nth(i)
        try:
            if not el.is_visible():
                continue
            txt = (el.inner_text(timeout=1_000) or "").strip()
        except Exception:
            continue
        low = txt.lower()
        if not _ADD_SECTION_RE.search(low) or _SUBMIT_LIKE_RE.search(low):
            continue
        if hint and hint not in low:
            continue
        return el, txt
    return None, ""


def click_add_section(page: Page, hint: str | None = None, *, times: int = 1) -> int:
    """Click an in-page 'Add another …' control `times` times to reveal repeated
    field groups (e.g. a second Education entry), returning the number of clicks
    made.

    HARD SAFETY: only ever clicks an element whose visible text matches an
    add-section pattern and does NOT match submit/apply/next/save/etc; after each
    click it asserts the page URL is unchanged (an in-page add-section never
    navigates) and raises if it changed — so this can never submit or advance the
    form. A `hint` must appear in the button text (no cross-section fallback).
    Returns early if no further matching control is found."""
    clicked = 0
    for _ in range(max(0, times)):
        before = page.url
        btn, txt = _find_add_button(page, hint)
        if btn is None:
            break
        btn.scroll_into_view_if_needed(timeout=4_000)
        print(f"    add-section: clicking {txt!r}", flush=True)
        btn.click(timeout=8_000)
        page.wait_for_timeout(700)
        if page.url != before:
            raise RuntimeError(
                f"add-section click changed the URL ({before} -> {page.url}); "
                "refusing to proceed — it may have submitted/advanced the form")
        clicked += 1
    return clicked
