"""Interactive login helper — bank a logged-in session into a persistent profile
so later scrapes/applies run authenticated.

Launches a browser HEADFUL with a PERSISTENT profile dir, opens the login page,
and waits while YOU log in by hand (including any 2FA / security checkpoint). The
session cookies are written to the profile dir continuously, so once you're in,
later runs that point JOBAPP_BROWSER_PROFILE_DIR at the same dir reuse the login.

IMPORTANT — bank the login on the SAME network the later use runs on (portals tie
a session to IP + fingerprint; a session that jumps IPs triggers checkpoints):
  - SCRAPING logins (LinkedIn, and the no-portal default) use the RESIDENTIAL
    PROXY, because scraping runs on the proxy IP.
  - APPLY-portal logins (sap_ey, sap_dentons, …) use your OWN home IP + real
    Chrome (no proxy), matching the apply flow — which now applies on your own IP
    so reCAPTCHA/Turnstile don't flag the proxy at submit.
Force a driver with --proxy / --own if the default for a portal isn't what you want.

    # 1) one-time interactive login (opens a real browser window):
    python tools/scraping/login_session.py --portal linkedin
    python tools/scraping/login_session.py --portal sap_ey      # SAP SuccessFactors portal
    # 2) then scrape / apply authenticated by pointing at the same profile:
    JOBAPP_BROWSER_PROFILE_DIR=.sessions/linkedin \\
        python tools/scraping/linkedin_search.py --query "..." --location "London"
    # for the live apply flow, apply_session.py --portal <name> reuses the same dir.

Caveat: use each login profile ONLY for the portal you logged into (--portal picks
a per-portal .sessions/<slug> dir so cookie jars never mix). Reusing one for
Cloudflare-gated boards (Indeed) can accumulate a flagged fingerprint — keep
those on the default ephemeral context.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _browser import APPLY_PORTALS, apply_profile_dir  # noqa: E402

_REPO = Path(__file__).resolve().parents[2]
_DEFAULT_PROFILE = _REPO / ".sessions" / "linkedin"
_LOGIN_URL = "https://www.linkedin.com/login"
# URL fragments that mean "not logged in yet / still working" — keep waiting.
_PENDING = ("/login", "/checkpoint", "/authwall", "/uas/login")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--portal", choices=sorted(APPLY_PORTALS),
                    help="portal preset — fills --url / --success / --profile-dir "
                         "(linkedin | sap_ey | sap_dentons). Manual flags override it.")
    ap.add_argument("--url", default=None, help="login page to open")
    ap.add_argument("--profile-dir", default=None,
                    help="persistent profile dir to write the session into")
    ap.add_argument("--success", default=None,
                    help="URL fragment that signals a completed login")
    ap.add_argument("--timeout", type=int, default=300,
                    help="seconds to keep the window open waiting for login")
    ap.add_argument("--headless", action="store_true",
                    help="debug: run headless (won't let you log in — plumbing check only)")
    drv = ap.add_mutually_exclusive_group()
    drv.add_argument("--proxy", action="store_true",
                     help="force the residential-proxy driver (scraping logins)")
    drv.add_argument("--own", action="store_true",
                     help="force the own real-Chrome / home-IP driver (apply-portal logins)")
    args = ap.parse_args()

    # Resolve portal preset, letting explicit flags win over it.
    preset = APPLY_PORTALS.get(args.portal or "", {})
    args.url = args.url or preset.get("url") or _LOGIN_URL
    args.success = args.success or preset.get("success") or "/feed"
    args.profile_dir = (args.profile_dir
                        or (str(apply_profile_dir(args.portal)) if args.portal else None)
                        or str(_DEFAULT_PROFILE))

    # Driver must match the network the session will later run on. Default: LinkedIn
    # / no-portal → proxy (scraping IP); any other (apply) portal → own home IP.
    if args.proxy:
        driver = "proxy"
    elif args.own:
        driver = "own"
    else:
        driver = "proxy" if args.portal in (None, "linkedin") else "own"

    # Force the driver + persistent profile for this process. Set BEFORE importing
    # _browser so open_browser() reads them.
    os.environ["JOBAPP_BROWSER_DRIVER"] = driver
    os.environ["JOBAPP_BROWSER_PROFILE_DIR"] = args.profile_dir
    if driver == "proxy":
        os.environ.setdefault("JOBAPP_UNDETECTED", "1")
    if not args.headless:
        os.environ["JOBAPP_HEADFUL"] = "1"
    # Don't block the login page's own assets — we want the real UI here.
    os.environ["JOBAPP_BLOCK_ASSETS"] = "0"

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from _browser import open_browser  # noqa: E402  (after env is set)

    Path(args.profile_dir).mkdir(parents=True, exist_ok=True)
    print(f"  network     : {'residential proxy' if driver == 'proxy' else 'OWN home IP, no proxy (real Chrome)'}")
    print(f"  profile dir : {args.profile_dir}")
    print(f"  opening     : {args.url}")
    print("  → Log in in the browser window (do any 2FA / checkpoint). "
          "Cookies save automatically.", flush=True)

    with open_browser(headless=args.headless) as page:
        page.goto(args.url, wait_until="domcontentloaded", timeout=60_000)
        deadline = time.time() + args.timeout
        logged_in = False
        while time.time() < deadline:
            url = page.url
            if args.success in url and not any(p in url for p in _PENDING):
                logged_in = True
                break
            page.wait_for_timeout(2_000)
        # settle so the last cookies flush to the profile dir before we close
        page.wait_for_timeout(1_500)

    if logged_in:
        print("  ✅ login detected — session saved.", flush=True)
        print(f"     Scrape authenticated with: "
              f"JOBAPP_BROWSER_PROFILE_DIR={args.profile_dir} python tools/scraping/<tool>.py ...",
              flush=True)
        return 0
    print("  ⚠️  did not detect a completed login before timeout. Whatever you "
          "did was still saved to the profile — re-run to continue or extend "
          "--timeout.", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
