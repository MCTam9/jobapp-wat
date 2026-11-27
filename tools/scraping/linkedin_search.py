"""LinkedIn job search adapter → job stubs.

Uses LinkedIn's guest job-search endpoint, which returns clean HTML job cards
without a login (the AdsPower profile's proxy + session is what keeps it
unblocked at volume):

    https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search
        ?keywords=<q>&location=<loc>&start=<n>

Pure parser (`parse_search_results`) is offline-testable via --html-file. Output
matches tools/_schemas/job.json so it feeds straight into sheets_upsert_job.py /
match_and_score.

Usage:
    python tools/scraping/linkedin_search.py --query "Computational Designer" \
        --location "London, United Kingdom" --pages 2 --output .tmp/li.json
    python tools/scraping/linkedin_search.py --html-file fixture.html   # offline
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlencode, urlparse

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _browser import open_browser, polite_delay, settled_content  # noqa: E402

GUEST_SEARCH = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
SOURCE = "LinkedIn"
# The guest endpoint returns ~10 cards per call (NOT 25). We advance `start` by
# the actual batch size and keep paging, so `--pages` means ~this many *pages of
# 25* worth of jobs, not two 25-strided requests that skip 10-24. _MAX_REQUESTS
# caps the loop so a stuck/looping response can't spin forever.
_JOBS_PER_PAGE = 25
_MAX_REQUESTS = 40


def build_search_url(query: str, location: str, *, start: int = 0) -> str:
    qs = urlencode({"keywords": query, "location": location, "start": start})
    return f"{GUEST_SEARCH}?{qs}"


def _text(node) -> str:
    return node.get_text(" ", strip=True) if node else ""


def _clean_link(href: str) -> str:
    """Strip tracking query/fragment — keep the stable /jobs/view/<id> path."""
    if not href:
        return ""
    p = urlparse(href)
    path = p.path
    return f"https://www.linkedin.com{path}" if not p.netloc else f"{p.scheme}://{p.netloc}{path}"


def parse_search_results(html: str) -> list[dict]:
    """Parse LinkedIn guest job cards → list of job dicts. Selector ladder:
    primary classes first, then defensive fallbacks for DOM drift."""
    soup = BeautifulSoup(html, "html.parser")
    cards = soup.select("li div.base-card") or soup.select("div.job-search-card") \
        or soup.select("li")
    jobs: list[dict] = []
    for card in cards:
        title = _text(card.select_one("h3.base-search-card__title")
                      or card.select_one(".base-search-card__title"))
        company = _text(card.select_one("h4.base-search-card__subtitle a")
                        or card.select_one("h4.base-search-card__subtitle")
                        or card.select_one(".base-search-card__subtitle"))
        location = _text(card.select_one("span.job-search-card__location")
                         or card.select_one(".job-search-card__location"))
        a = card.select_one("a.base-card__full-link") or card.select_one("a[href*='/jobs/view/']")
        link = _clean_link(a["href"]) if a and a.has_attr("href") else ""
        time_node = card.select_one("time")
        posted = (time_node.get("datetime") if time_node and time_node.has_attr("datetime")
                  else _text(time_node))
        if not (title and link):
            continue
        jobs.append({"company": company, "position": title, "location": location,
                     "link": link, "posted": posted, "source": SOURCE})
    return jobs


def fetch_search_html(query: str, location: str, *, start: int = 0) -> str:
    url = build_search_url(query, location, start=start)
    with open_browser() as page:
        page.goto(url, wait_until="load", timeout=60_000)
        return settled_content(page)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--query", help="search keywords")
    ap.add_argument("--location", default="United Kingdom")
    ap.add_argument("--pages", type=int, default=1, help="result pages (~25 jobs each)")
    ap.add_argument("--html-file", type=Path, help="parse cached HTML instead of fetching")
    ap.add_argument("--save-html", type=Path, help="save fetched HTML (page 1) for fixtures")
    ap.add_argument("--output", type=Path, help="write JSON results here")
    args = ap.parse_args()

    if args.html_file:
        html = args.html_file.read_text(encoding="utf-8")
        jobs = parse_search_results(html)
    elif args.query:
        jobs, seen = [], set()
        target = max(1, args.pages) * _JOBS_PER_PAGE
        start = 0
        for _ in range(_MAX_REQUESTS):
            html = fetch_search_html(args.query, args.location, start=start)
            if args.save_html and start == 0:
                args.save_html.parent.mkdir(parents=True, exist_ok=True)
                args.save_html.write_text(html, encoding="utf-8")
            batch = parse_search_results(html)
            if not batch:
                break  # ran off the end of the results
            new = [j for j in batch if j["link"] not in seen]
            for j in new:
                seen.add(j["link"])
            jobs.extend(new)
            if not new:
                break  # only repeats now — we've reached the tail
            start += len(batch)          # advance by what this window returned
            if len(jobs) >= target:
                break
            polite_delay()
    else:
        print("  error: --query or --html-file is required", file=sys.stderr)
        return 2

    # dedup by link within this run (no-op for the paged path, which deduped inline)
    seen, deduped = set(), []
    for j in jobs:
        if j["link"] in seen:
            continue
        seen.add(j["link"])
        deduped.append(j)

    print(f"  LinkedIn: parsed {len(deduped)} unique job(s)", flush=True)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps({"jobs": deduped}, indent=2), encoding="utf-8")
    else:
        print(json.dumps(deduped[:5], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
