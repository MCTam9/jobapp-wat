"""Pre-flight gate for scrape_jobs — deterministic, repeatable, testable.

Replaces eyeballing the workflow's "Pre-flight (live runs)" checklist with a
real tool. What it verifies depends on the active browser driver
(`JOBAPP_BROWSER_DRIVER`, see tools/_browser.py):

  proxy  (AdsPower-free residential-proxy path — the default now):
    1. Proxy configured                  (JOBAPP_PROXY host:port:user:pass)
    2. Playwright available               (import + chromium installed)
    3. Proxy egress live  [--live]        (launch, fetch ipinfo → IP + country)
       + board reachability               (LinkedIn guest not hard-walled)

  adspower  (BACKUP path — needs a paid AdsPower Local API plan):
    1. AdsPower Local API reachable        (GET {api_base}/status)
    2. .env complete                       (ADSPOWER_API_KEY + profile id set)
    3. Profile exists in AdsPower          (GET /api/v1/user/list?user_id=...)
    4. LinkedIn session alive  [--live]    (launch profile, detect login wall)

Sheets config (credentials.json / sheet id) is reported as a WARN, not a gate —
it belongs to the tracker phase, not scraping.

Exit code: 0 if all REQUIRED checks pass, 1 otherwise — so callers/CI can gate
on it. Secrets are never printed; only presence/length/boolean status.

    python tools/scraping/preflight_check.py                 # core checks
    python tools/scraping/preflight_check.py --live          # + live browser probe
    python tools/scraping/preflight_check.py --json          # machine-readable

(`--check-linkedin` is kept as an alias for `--live`.)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

# Mirror tools/_browser.py so preflight checks the SAME endpoint the scraper uses.
_DEFAULT_ADSPOWER_API = "http://local.adspower.net:50325"

_REPO_ROOT = Path(__file__).resolve().parents[2]

load_dotenv(_REPO_ROOT / ".env")


def _adspower_get(path: str, api_key: str | None, api_base: str, timeout: int = 10) -> dict:
    """GET an AdsPower Local API path, returning the parsed JSON payload.

    Raises RuntimeError with a human-readable cause on transport failure so the
    check layer can turn it into a clean FAIL line instead of a traceback.
    """
    url = f"{api_base.rstrip('/')}{path}"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.URLError as e:
        raise RuntimeError(
            f"could not reach AdsPower Local API at {api_base} "
            f"(is the desktop app open with Local API enabled?): {e}"
        ) from e
    except (ValueError, json.JSONDecodeError) as e:
        raise RuntimeError(f"AdsPower returned non-JSON from {path}: {e}") from e


def check_adspower_reachable(api_base: str) -> dict:
    try:
        payload = _adspower_get("/status", api_key=None, api_base=api_base)
    except RuntimeError as e:
        return {"name": "AdsPower Local API reachable", "ok": False, "required": True, "detail": str(e)}
    ok = payload.get("code") == 0
    return {
        "name": "AdsPower Local API reachable",
        "ok": ok,
        "required": True,
        "detail": f"{api_base} → {payload.get('msg', payload)}",
    }


def check_env_complete() -> dict:
    api_key = os.environ.get("ADSPOWER_API_KEY", "")
    profile_id = os.environ.get("ADSPOWER_JOBAPP_PROFILE_ID", "")
    missing = [
        name for name, val in (
            ("ADSPOWER_API_KEY", api_key),
            ("ADSPOWER_JOBAPP_PROFILE_ID", profile_id),
        ) if not val.strip()
    ]
    ok = not missing
    detail = (
        "ADSPOWER_API_KEY + ADSPOWER_JOBAPP_PROFILE_ID set"
        if ok else f"missing/empty in .env: {', '.join(missing)}"
    )
    return {"name": ".env complete (AdsPower creds)", "ok": ok, "required": True, "detail": detail}


def check_profile_exists(api_key: str, profile_id: str, api_base: str) -> dict:
    name = "AdsPower profile exists"
    if not (api_key and profile_id):
        return {"name": name, "ok": False, "required": True,
                "detail": "skipped — .env creds missing (fix the check above first)"}
    try:
        payload = _adspower_get(
            f"/api/v1/user/list?user_id={profile_id}", api_key=api_key, api_base=api_base
        )
    except RuntimeError as e:
        return {"name": name, "ok": False, "required": True, "detail": str(e)}
    if payload.get("code") != 0:
        return {"name": name, "ok": False, "required": True,
                "detail": f"AdsPower error: {payload.get('msg', payload)}"}
    rows = payload.get("data", {}).get("list", []) or []
    ok = len(rows) > 0
    detail = (
        f"profile id resolves ({rows[0].get('name', '?')!r})"
        if ok else "profile id not found in this AdsPower account"
    )
    return {"name": name, "ok": ok, "required": True, "detail": detail}


def selected_driver() -> str:
    """Which browser driver the scraper will use — mirrors _browser._select_driver
    (replicated here so the core checks don't import Playwright)."""
    driver = (os.environ.get("JOBAPP_BROWSER_DRIVER") or "").strip().lower()
    if driver in ("adspower", "proxy", "direct"):
        return driver
    return "adspower" if os.environ.get("ADSPOWER_JOBAPP_PROFILE_ID") else "direct"


def _parse_proxy() -> tuple[str, str, bool] | None:
    """Return (host, port, has_creds) from JOBAPP_PROXY or the discrete vars, or
    None if unset. Raises ValueError on a malformed combined line."""
    combined = (os.environ.get("JOBAPP_PROXY") or "").strip()
    if combined:
        parts = combined.split(":")
        if len(parts) != 4:
            raise ValueError("JOBAPP_PROXY must be 'host:port:user:pass' (4 parts)")
        host, port, user, pwd = (p.strip() for p in parts)
    else:
        host = os.environ.get("JOBAPP_PROXY_HOST", "").strip()
        port = os.environ.get("JOBAPP_PROXY_PORT", "").strip()
        user = os.environ.get("JOBAPP_PROXY_USER", "").strip()
        pwd = os.environ.get("JOBAPP_PROXY_PASSWORD", "").strip()
    if not (host and port):
        return None
    return host, port, bool(user or pwd)


def check_proxy_config() -> dict:
    name = "Proxy configured (JOBAPP_PROXY)"
    try:
        parsed = _parse_proxy()
    except ValueError as e:
        return {"name": name, "ok": False, "required": True, "detail": str(e)}
    if not parsed:
        return {"name": name, "ok": False, "required": True,
                "detail": "no proxy set — add JOBAPP_PROXY='host:port:user:pass' to .env"}
    host, port, has_creds = parsed
    return {"name": name, "ok": True, "required": True,
            "detail": f"{host}:{port}, creds {'present' if has_creds else 'MISSING (open proxy?)'}"}


def check_playwright_available() -> dict:
    name = "Playwright available"
    try:
        import importlib  # noqa: PLC0415
        importlib.import_module("playwright.sync_api")
    except Exception as e:  # pragma: no cover - env dependent
        return {"name": name, "ok": False, "required": True,
                "detail": f"playwright not importable: {e} — pip install playwright && playwright install chromium"}
    return {"name": name, "ok": True, "required": True, "detail": "playwright import OK"}


def check_proxy_live() -> list[dict]:
    """Opt-in live probe for the proxy driver: launch Chromium on the proxy,
    confirm egress (IP + country via ipinfo.io) and that LinkedIn's guest job
    search isn't hard-walling the residential IP. Imports the browser lazily."""
    egress = {"name": "Proxy egress live", "ok": False, "required": True, "detail": ""}
    reach = {"name": "LinkedIn reachable (guest)", "ok": False, "required": False, "detail": ""}
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from _browser import open_browser, settle  # noqa: PLC0415,E402  (lazy by design)
    except Exception as e:  # pragma: no cover
        egress["detail"] = f"could not import browser helper: {e}"
        return [egress, reach]

    try:
        with open_browser() as page:
            # 1) Egress: what IP does the world see us as?
            try:
                page.goto("https://ipinfo.io/json", wait_until="domcontentloaded", timeout=30_000)
                body = page.inner_text("body", timeout=10_000)
                info = json.loads(body)
                ip, country, org = info.get("ip", "?"), info.get("country", "?"), info.get("org", "?")
                egress["ok"] = bool(info.get("ip"))
                egress["detail"] = f"egress {ip} ({country}) via {org}"
            except Exception as e:
                egress["detail"] = f"egress probe failed: {e}"

            # 2) Board reachability: guest job search should render, not authwall/challenge.
            try:
                page.goto(
                    "https://www.linkedin.com/jobs/search?keywords=Computational%20Designer&location=London",
                    wait_until="domcontentloaded", timeout=30_000)
                settle(page, min_s=1.5, max_s=2.5)
                url, title = page.url, (page.title() or "")
                walled = "authwall" in url or "/login" in url or "challenge" in url.lower()
                reach["ok"] = not walled
                reach["detail"] = (f"guest search rendered ({title[:50]!r})" if not walled
                                   else f"hard-walled → {url} (try JOBAPP_HEADFUL=1)")
            except Exception as e:
                reach["detail"] = f"reachability probe failed: {e}"
    except Exception as e:
        egress["detail"] = f"browser launch failed: {e}"
    return [egress, reach]


def check_linkedin_session(api_base: str) -> dict:
    """Heavier, opt-in (adspower driver): launch the profile and see if LinkedIn
    shows the feed (logged in) or a login/auth wall. Imports the browser lazily
    so the core checks run even without Playwright installed."""
    name = "LinkedIn session alive"
    try:
        # tools/ holds _browser.py; add it to the path like the scraper adapters do.
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from _browser import open_browser, settle  # noqa: PLC0415,E402  (lazy by design)
    except Exception as e:  # pragma: no cover - import-env dependent
        return {"name": name, "ok": False, "required": False,
                "detail": f"could not import browser helper: {e}"}
    try:
        with open_browser() as page:
            page.goto("https://www.linkedin.com/feed/", wait_until="domcontentloaded", timeout=30_000)
            settle(page, min_s=1.5, max_s=2.5)
            url = page.url
        logged_in = "/feed" in url and "login" not in url and "authwall" not in url
        return {"name": name, "ok": logged_in, "required": False,
                "detail": "feed reached — session live" if logged_in
                else f"redirected to {url} — log the profile into LinkedIn"}
    except Exception as e:
        return {"name": name, "ok": False, "required": False, "detail": f"probe failed: {e}"}


def check_sheets_config() -> dict:
    """WARN-only: tracker phase, not scraping. Surfaced so the user sees it early."""
    cred_path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "")
    sheet_id = os.environ.get("JOB_TRACKER_SHEET_ID", "")
    cred_ok = bool(cred_path) and (_REPO_ROOT / cred_path).exists()
    ok = cred_ok and bool(sheet_id.strip())
    if ok:
        detail = "credentials.json + sheet id present"
    else:
        bits = []
        if not cred_ok:
            bits.append("credentials.json missing/not found")
        if not sheet_id.strip():
            bits.append("JOB_TRACKER_SHEET_ID empty")
        detail = "; ".join(bits)
    return {"name": "Sheets config (tracker phase)", "ok": ok, "required": False, "detail": detail}


def run_checks(*, live: bool) -> list[dict]:
    driver = selected_driver()

    if driver == "proxy":
        results = [check_proxy_config(), check_playwright_available()]
        if live:
            results.extend(check_proxy_live())
        results.append(check_sheets_config())
        return results

    if driver == "direct":
        # Offline-only driver: nothing gates, but warn it can't do a live scrape.
        results = [{
            "name": "Browser driver", "ok": False, "required": True,
            "detail": "JOBAPP_BROWSER_DRIVER is 'direct' (no proxy) — datacenter IP "
                      "will be blocked by LinkedIn/Indeed/Dezeen. Set it to 'proxy'.",
        }, check_sheets_config()]
        return results

    # driver == "adspower" (backup path)
    api_base = os.environ.get("ADSPOWER_LOCAL_API_URL", _DEFAULT_ADSPOWER_API) or _DEFAULT_ADSPOWER_API
    api_key = os.environ.get("ADSPOWER_API_KEY", "")
    profile_id = os.environ.get("ADSPOWER_JOBAPP_PROFILE_ID", "")
    results = [
        check_adspower_reachable(api_base),
        check_env_complete(),
        check_profile_exists(api_key, profile_id, api_base),
        check_sheets_config(),
    ]
    if live:
        results.append(check_linkedin_session(api_base))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Pre-flight gate for scrape_jobs.")
    parser.add_argument("--live", "--check-linkedin", action="store_true", dest="live",
                        help="also launch a browser and probe egress/session live (heavier)")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    args = parser.parse_args()

    driver = selected_driver()
    results = run_checks(live=args.live)
    required_failures = [r for r in results if r["required"] and not r["ok"]]
    gate_ok = not required_failures

    if args.json:
        print(json.dumps({"ok": gate_ok, "driver": driver, "checks": results}, indent=2))
    else:
        print(f"Pre-flight — scrape_jobs  (driver: {driver})\n" + "=" * 40)
        for r in results:
            mark = "✅" if r["ok"] else ("❌" if r["required"] else "⚠️ ")
            tag = "" if r["required"] else "  (warn-only)"
            print(f"{mark} {r['name']}{tag}\n     {r['detail']}")
        print("=" * 40)
        if gate_ok:
            print("READY — required checks passed. Safe to run linkedin_search.py / indeed_search.py.")
        else:
            print(f"BLOCKED — {len(required_failures)} required check(s) failed. "
                  "Fix the ❌ lines above before a live scrape.")
    return 0 if gate_ok else 1


if __name__ == "__main__":
    sys.exit(main())
