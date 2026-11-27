"""Dezeen Jobs search adapter → job stubs.

Dezeen Jobs (dezeen.com/jobs) sits behind a Cloudflare managed challenge
(`cf-mitigated: challenge`, "Just a moment" interstitial). A plain HTTP fetch
returns 403, so live runs MUST go through the AdsPower profile (real Chromium
fingerprint + UK residential proxy), which runs the challenge JS and clears it.
The pure parser (`parse_search_results`) is offline-testable via --html-file.
Output matches tools/_schemas/job.json.

Dezeen Jobs is reverse-chronological, so the default is THIS-MONTH-ONLY to skip
already-reviewed postings: pass --since YYYY-MM-DD (defaults to
the first of the current month via the caller) and pagination stops as soon as a
page yields only older jobs.

Usage:
    python tools/scraping/dezeen_search.py --location london --since 2026-06-01 \
        --pages 5 --output .tmp/dezeen_london.json
    python tools/scraping/dezeen_search.py --html-file fixture.html   # offline
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _browser import open_browser, polite_delay, settle, settled_content  # noqa: E402

BASE = "https://www.dezeenjobs.com"
SOURCE = "Dezeen Jobs"

# Cloudflare interstitial markers — if these survive settle(), the challenge
# did not clear and the parse would be garbage.
_CF_MARKERS = ("Just a moment", "Enable JavaScript and cookies to continue",
               "challenges.cloudflare.com")


def build_search_url(location: str = "", *, page: int = 1) -> str:
    loc = (location or "").strip().strip("/").lower()
    base = f"{BASE}/location/{loc}" if loc else BASE
    return f"{base}/page/{page}/" if page > 1 else f"{base}/"


def _text(node) -> str:
    return node.get_text(" ", strip=True) if node else ""


def _parse_posted(raw: str) -> date | None:
    """Dezeen prints absolute dates like '5 June 2026'. Be lenient about format."""
    raw = (raw or "").strip()
    if not raw:
        return None
    raw = re.sub(r"^(posted|date posted)[:\s]*", "", raw, flags=re.I).strip()
    for fmt in ("%d %B %Y", "%d %b %Y", "%B %d, %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def parse_search_results(html: str) -> list[dict]:
    """Parse the main listing (`li.job_listing` WP posts). Ignores the featured
    `slick` carousel at the top, whose cloned slides duplicate links."""
    soup = BeautifulSoup(html, "html.parser")
    cards = soup.select("li.job_listing")
    jobs: list[dict] = []
    for card in cards:
        title_a = card.select_one("h1.entry-title a[href*='/job/']") \
            or card.select_one("a[href*='/job/']")
        title = _text(title_a)
        link = title_a["href"] if title_a and title_a.has_attr("href") else ""
        if link and link.startswith("/"):
            link = BASE + link
        # Company sits in the "...at <Company>" link, or the card's outer a[title].
        company = _text(card.select_one("h1.entry-title a[href*='/company/']"))
        if not company:
            outer = card.select_one("a[title]")
            company = outer.get("title", "").strip() if outer else ""
        location = _text(card.select_one(".location-tag-list")).replace(" ,", ",").strip(", ")
        posted = _text(card.select_one("time.entry-date") or card.select_one("time"))
        if not (title and link):
            continue
        jobs.append({"company": company, "position": title, "location": location,
                     "salary": "", "link": link, "posted": posted, "source": SOURCE})
    return jobs


def _challenge_present(html: str) -> bool:
    head = html[:6000]
    return any(m in head for m in _CF_MARKERS)


def fetch_search_html(location: str, *, page: int = 1) -> str:
    url = build_search_url(location, page=page)
    with open_browser() as pg:
        pg.goto(url, wait_until="load", timeout=60_000)
        settle(pg)
        html = settled_content(pg)
        # Give the Cloudflare managed challenge a second pass if it is still up.
        if _challenge_present(html):
            settle(pg, min_s=4.0, max_s=6.0)
            html = settled_content(pg)
        return html


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--location", default="london", help="Dezeen location slug, e.g. london")
    ap.add_argument("--since", help="YYYY-MM-DD; drop jobs posted before this date")
    ap.add_argument("--pages", type=int, default=5, help="max listing pages to pull")
    ap.add_argument("--html-file", type=Path, help="parse cached HTML instead of fetching")
    ap.add_argument("--save-html", type=Path, help="save fetched HTML (page 1) for fixtures")
    ap.add_argument("--output", type=Path, help="write JSON results here")
    args = ap.parse_args()

    since = _parse_posted(args.since) if args.since else None

    if args.html_file:
        jobs = parse_search_results(args.html_file.read_text(encoding="utf-8"))
    else:
        jobs = []
        for page_n in range(1, args.pages + 1):
            html = fetch_search_html(args.location, page=page_n)
            if page_n == 1 and _challenge_present(html):
                print("  Dezeen: Cloudflare challenge did not clear — is AdsPower "
                      "on the residential proxy? Aborting.", file=sys.stderr)
                return 3
            if args.save_html and page_n == 1:
                args.save_html.parent.mkdir(parents=True, exist_ok=True)
                args.save_html.write_text(html, encoding="utf-8")
            batch = parse_search_results(html)
            if not batch:
                break
            # This-month-only: stop once a page is entirely older than --since.
            if since:
                fresh = [j for j in batch if (_parse_posted(j["posted"]) or date.max) >= since]
                jobs.extend(fresh)
                if len(fresh) < len(batch):
                    break  # crossed the cutoff; older pages follow
            else:
                jobs.extend(batch)
            polite_delay()

    # Apply --since to the offline path too.
    if since and args.html_file:
        jobs = [j for j in jobs if (_parse_posted(j["posted"]) or date.max) >= since]

    seen, deduped = set(), []
    for j in jobs:
        if j["link"] in seen:
            continue
        seen.add(j["link"])
        deduped.append(j)

    print(f"  Dezeen Jobs: parsed {len(deduped)} unique job(s)"
          + (f" since {since}" if since else ""), flush=True)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps({"jobs": deduped}, indent=2), encoding="utf-8")
    else:
        print(json.dumps(deduped[:5], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
