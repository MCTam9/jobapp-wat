"""Long-lived apply browser for the LIVE autofill flow.

Opens ONE headful browser (real Chrome on the OWN home IP by default, NO proxy) +
a per-portal persistent profile, exposing a CDP endpoint the live fill tool
re-attaches to. The human drives THIS window — logs in (password / 2FA / SSO),
clears any consent, and navigates to the application form — then, in a separate
terminal, runs `form_autofill_live.py` to fill the current step. Because this one
process stays alive, the login cookies, wizard position and any solved captcha
survive across every fill call (a launch-per-call tool can't share the profile — a
persistent profile dir is single-instance-locked).

Why OWN (no proxy) by default: applying is authenticated and tied to the real
identity, so a genuine applicant uses their own network. Routing apply through the
residential proxy is what gets the SUBMISSION flagged — reCAPTCHA/Turnstile list
"using a VPN or proxy" as their first spam reason. Use `--proxy` only to fall back
to the legacy residential-proxy path. Scraping still uses the proxy independently
(this tool sets its own driver and does not touch JOBAPP_BROWSER_DRIVER).

Run it in the BACKGROUND (it blocks to keep the window open):

    python tools/apply/apply_session.py start --portal sap_ey        # then log in + navigate
    python tools/apply/form_autofill_live.py --portal sap_ey         # in another terminal

Security: this tool NEVER types credentials or submits — it only opens a window.
Log in from the SAME network you apply from (portals tie a session to IP +
fingerprint) — on the OWN path that is just your home connection. First time on a
portal, bank the login with `python tools/scraping/login_session.py --portal
sap_ey` (same profile dir). Keep the profile DEDICATED so your everyday Chrome
identity stays isolated from automation.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _browser import (APPLY_PORTALS, _DEFAULT_CDP_PORT, apply_profile_dir,  # noqa: E402
                      launch_apply_session)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    start = sub.add_parser("start", help="open the apply browser and keep it alive")
    start.add_argument("--portal", choices=sorted(APPLY_PORTALS),
                       help="portal preset (picks the profile dir + opening URL)")
    start.add_argument("--profile-dir", default=None,
                       help="override the persistent profile dir (default: per-portal .sessions/<slug>)")
    start.add_argument("--url", default=None,
                       help="page to open on start (default: the portal's login/careers URL, else blank)")
    start.add_argument("--cdp-port", type=int, default=_DEFAULT_CDP_PORT,
                       help=f"CDP port the fill tool attaches to (default {_DEFAULT_CDP_PORT})")
    start.add_argument("--proxy", action="store_true",
                       help="fall back to the legacy residential-proxy path (real Chrome on "
                            "your own home IP with no proxy is the default and clears "
                            "reCAPTCHA/Turnstile at submit)")
    args = ap.parse_args()

    # Apply uses the OWN driver (real Chrome, home IP, no proxy) by default — the
    # proxy IP is reCAPTCHA/Turnstile's #1 spam signal at submit. This is set only
    # on THIS tool's process, so scraping's global JOBAPP_BROWSER_DRIVER is untouched.
    # `--proxy` opts back into the residential-proxy path + undetected kernel.
    os.environ["JOBAPP_BROWSER_DRIVER"] = "proxy" if args.proxy else "own"
    if args.proxy:
        os.environ.setdefault("JOBAPP_UNDETECTED", "1")

    preset = APPLY_PORTALS.get(args.portal or "", {})
    profile_dir = args.profile_dir or str(apply_profile_dir(args.portal))
    open_url = args.url or preset.get("url", "")

    print(f"  portal      : {args.portal or '(none)'}")
    print(f"  network     : {'residential proxy (legacy)' if args.proxy else 'OWN home IP, no proxy (real Chrome)'}")
    print(f"  profile dir : {profile_dir}")
    print(f"  cdp port    : {args.cdp_port}")
    print(f"  opening     : {open_url or '(blank tab — navigate manually)'}")
    print("  → Log in and navigate to the application form in THIS window.", flush=True)
    print(f"  → Then run: python tools/apply/form_autofill_live.py "
          f"{'--portal ' + args.portal if args.portal else '--cdp-port ' + str(args.cdp_port)}",
          flush=True)

    with launch_apply_session(profile_dir=profile_dir, cdp_port=args.cdp_port,
                              use_proxy=args.proxy) as page:
        if open_url:
            try:
                page.goto(open_url, wait_until="domcontentloaded", timeout=60_000)
            except Exception as e:
                print(f"  (could not open {open_url}: {str(e).splitlines()[0]} — "
                      "navigate manually)", flush=True)
        print("\n  Session is live. Leave this running; Ctrl-C to close the window.\n", flush=True)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            print("\n  closing apply session.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
