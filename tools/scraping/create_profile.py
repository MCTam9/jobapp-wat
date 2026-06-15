"""Create the AdsPower profile for JobApp scraping, via the Local API.

One-time-ish setup tool (re-runnable when you rotate proxies). Reads the proxy
credentials from the environment / .env — NEVER from the command line — so the
secret stays out of the shell history and the chat transcript, per invariant #4.

Proxy input (either form, read from .env):
  JOBAPP_PROXY = "host:port:user:pass"        # single line, easiest
    ...or discrete vars:
  JOBAPP_PROXY_HOST, JOBAPP_PROXY_PORT, JOBAPP_PROXY_USER, JOBAPP_PROXY_PASSWORD
  JOBAPP_PROXY_TYPE = http|socks5             # optional, default http

On success it prints the new profile's user_id and writes it to
ADSPOWER_JOBAPP_PROFILE_ID in .env (the id is not a secret; the proxy creds,
which AdsPower now stores internally, do not need to live in .env afterward).

    python tools/scraping/create_profile.py --dry-run   # show masked payload
    python tools/scraping/create_profile.py             # actually create it

After it runs: open the profile in AdsPower and log into LinkedIn manually, then
`preflight_check.py --check-linkedin` to confirm the session.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

_DEFAULT_ADSPOWER_API = "http://local.adspower.net:50325"
_REPO_ROOT = Path(__file__).resolve().parents[2]
_ENV_PATH = _REPO_ROOT / ".env"

# Mirrors tools/_browser.py _DESKTOP_UA. Pinned so AdsPower can't randomise the
# profile onto a MOBILE/iOS fingerprint — the job-board parsers expect the
# desktop DOM, and a desktop UA matches the user's real macOS machine.
_DESKTOP_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36"
)

load_dotenv(_ENV_PATH)


def _resolve_proxy() -> dict:
    """Build AdsPower's user_proxy_config from env, supporting either the single
    JOBAPP_PROXY line or the discrete vars. Raises ValueError with a clear
    message if nothing usable is set."""
    ptype = (os.environ.get("JOBAPP_PROXY_TYPE") or "http").strip().lower()
    combined = os.environ.get("JOBAPP_PROXY", "").strip()
    if combined:
        parts = combined.split(":")
        if len(parts) != 4:
            raise ValueError(
                "JOBAPP_PROXY must be 'host:port:user:pass' (4 colon-separated "
                f"fields); got {len(parts)} field(s)."
            )
        host, port, user, pwd = parts
    else:
        host = os.environ.get("JOBAPP_PROXY_HOST", "").strip()
        port = os.environ.get("JOBAPP_PROXY_PORT", "").strip()
        user = os.environ.get("JOBAPP_PROXY_USER", "").strip()
        pwd = os.environ.get("JOBAPP_PROXY_PASSWORD", "").strip()
    if not (host and port):
        raise ValueError(
            "No proxy configured. Set JOBAPP_PROXY='host:port:user:pass' in .env "
            "(or the JOBAPP_PROXY_HOST/PORT/USER/PASSWORD vars)."
        )
    return {
        "proxy_soft": "other",
        "proxy_type": ptype,
        "proxy_host": host,
        "proxy_port": port,
        "proxy_user": user,
        "proxy_password": pwd,
    }


def _mask(proxy: dict) -> dict:
    """Copy of the proxy config safe to print — host/port shown, creds masked."""
    safe = dict(proxy)
    if safe.get("proxy_user"):
        safe["proxy_user"] = safe["proxy_user"][:2] + "***"
    if safe.get("proxy_password"):
        safe["proxy_password"] = "***"
    return safe


def _build_payload(name: str, proxy: dict) -> dict:
    return {
        "name": name,
        "group_id": "0",
        "user_proxy_config": proxy,
        # UK-leaning DESKTOP fingerprint matching the London search targets; UA
        # pinned to macOS Chrome so AdsPower can't randomise onto mobile/iOS.
        # webrtc routed through the proxy so the real IP can't leak past the exit.
        "fingerprint_config": {
            "automatic_timezone": "1",
            "language": ["en-GB", "en"],
            "ua": _DESKTOP_UA,
            "screen_resolution": "1440_900",
            "webrtc": "proxy",
            "flash": "block",
        },
    }


def _write_profile_id(user_id: str) -> None:
    text = _ENV_PATH.read_text()
    new, n = re.subn(
        r"^ADSPOWER_JOBAPP_PROFILE_ID=.*$",
        f"ADSPOWER_JOBAPP_PROFILE_ID={user_id}",
        text,
        flags=re.M,
    )
    if n == 0:
        new = text.rstrip("\n") + f"\nADSPOWER_JOBAPP_PROFILE_ID={user_id}\n"
    _ENV_PATH.write_text(new)


def main() -> int:
    parser = argparse.ArgumentParser(description="Create the JobApp AdsPower profile.")
    parser.add_argument("--name", default="JobApp-LinkedIn", help="profile name in AdsPower")
    parser.add_argument("--update", metavar="USER_ID",
                        help="update an existing profile (fix fingerprint/proxy) instead of creating")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the masked payload and exit without creating")
    args = parser.parse_args()

    try:
        proxy = _resolve_proxy()
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    payload = _build_payload(args.name, proxy)
    endpoint = "/api/v1/user/update" if args.update else "/api/v1/user/create"
    if args.update:
        payload["user_id"] = args.update

    if args.dry_run:
        safe = dict(payload)
        safe["user_proxy_config"] = _mask(proxy)
        print(f"DRY RUN — would POST {endpoint} with (creds masked):")
        print(json.dumps(safe, indent=2))
        return 0

    api_key = os.environ.get("ADSPOWER_API_KEY", "").strip()
    if not api_key:
        print("ERROR: ADSPOWER_API_KEY missing from .env.", file=sys.stderr)
        return 1
    api_base = (os.environ.get("ADSPOWER_LOCAL_API_URL") or _DEFAULT_ADSPOWER_API).rstrip("/")

    req = urllib.request.Request(
        f"{api_base}{endpoint}",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        resp = json.loads(urllib.request.urlopen(req, timeout=30).read())
    except urllib.error.URLError as e:
        print(f"ERROR: could not reach AdsPower Local API at {api_base}: {e}", file=sys.stderr)
        return 1

    verb = "update" if args.update else "create"
    if resp.get("code") != 0:
        print(f"ERROR: AdsPower refused to {verb} the profile: {resp.get('msg', resp)}", file=sys.stderr)
        return 1

    if args.update:
        print(f"✅ Updated profile {args.update} — desktop fingerprint applied.")
        print("   Re-open it in AdsPower (close first if open) and log into LinkedIn, then:")
        print("   python tools/scraping/preflight_check.py --check-linkedin")
        return 0

    user_id = resp.get("data", {}).get("id") or resp.get("data", {}).get("user_id")
    if not user_id:
        print(f"ERROR: create succeeded but no user_id in response: {resp}", file=sys.stderr)
        return 1

    _write_profile_id(user_id)
    print(f"✅ Created profile {args.name!r} → user_id={user_id}")
    print("   Written to ADSPOWER_JOBAPP_PROFILE_ID in .env.")
    print("   NEXT: open this profile in AdsPower, log into LinkedIn, then run:")
    print("   python tools/scraping/preflight_check.py --check-linkedin")
    return 0


if __name__ == "__main__":
    sys.exit(main())
