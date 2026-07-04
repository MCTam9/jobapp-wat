"""Diagnostic: open one custom (react-select) combobox, optionally type a query,
and dump the option labels it renders. READ-ONLY — opens the dropdown, types into
its input, presses Escape; it selects nothing, clicks no option, and never submits.

Use it to debug a `no_option_match` from form_fill_fields.py: see exactly what the
live widget offers for a given query (e.g. does the School picker actually list
"Royal College of Art", and under what exact label?).

Usage:
    python tools/apply/probe_combobox.py --url "<application-url>" \
        --selector "#school--0" --type "Royal College of Art"
    python tools/apply/probe_combobox.py --url "<url>" --selector "#country"   # no typing

Env: ADSPOWER_JOBAPP_PROFILE_ID (+ ADSPOWER_API_KEY) for the live visible window.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _browser import open_apply_browser, settle  # noqa: E402


def _options_for(frame, selector: str, query: str | None) -> list[str]:
    combo = frame.locator(selector).first
    role = (combo.get_attribute("role") or "").lower()
    if role != "combobox":
        raise SystemExit(f"  {selector} is not role=combobox (got {role!r})")
    combo.click(timeout=8_000)
    frame.wait_for_timeout(350)
    if query:
        try:
            combo.fill("", timeout=4_000)
        except Exception:
            pass
        combo.press_sequentially(query, delay=40, timeout=8_000)
        try:
            frame.wait_for_selector('[role="option"]', timeout=4_000)
        except Exception:
            pass
        frame.wait_for_timeout(500)
    labels = frame.eval_on_selector_all(
        '[role="option"]',
        "ns => ns.filter(n => n.offsetParent !== null).map(n => n.textContent.trim()).filter(Boolean)",
    )
    combo.press("Escape")
    return labels


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", required=True)
    ap.add_argument("--selector", required=True, help="combobox selector, e.g. #school--0")
    ap.add_argument("--type", dest="query", default=None, help="text to type to filter (optional)")
    ap.add_argument("--profile-id", default=None,
                    help="AdsPower profile id override (else uses the proxy apply session)")
    args = ap.parse_args()

    with open_apply_browser(profile_id=args.profile_id) as page:
        page.goto(args.url, wait_until="load", timeout=60_000)
        settle(page)
        labels = _options_for(page.main_frame, args.selector, args.query)

    q = f" after typing {args.query!r}" if args.query else " on open"
    print(f"  {args.selector}{q}: {len(labels)} option(s)")
    for o in labels[:40]:
        print(f"    - {o}")
    if len(labels) > 40:
        print(f"    … (+{len(labels) - 40} more)")


if __name__ == "__main__":
    main()
