"""Indeed job search adapter → job stubs.

Indeed gates results behind Cloudflare. As of 2026-08-08 the RESIDENTIAL-PROXY path
no longer gets through at all: search pages, and even uk.indeed.com itself, return a
39k "Just a moment..." / "Blocked - Indeed.com" interstitial whose Turnstile widget
never even renders an iframe, so there is nothing to solve or wait out.

What DOES work, verified live: the `own` driver (real Chrome, the user's home IP, no
proxy) run HEADFUL. Same request, 1.4 MB of real page with job cards. Measured
matrix, all with patchright active:

    proxy  + headless -> blocked        own + headless -> "Blocked - Indeed.com"
    proxy  + headful  -> blocked        own + headful   -> CLEARED

So this adapter forces own+headful for itself, the way the apply tools force their
own driver, instead of leaving it to whoever remembers the env vars. Scraping's
global JOBAPP_BROWSER_DRIVER stays untouched for the other boards. Override with
JOBAPP_INDEED_DRIVER / JOBAPP_INDEED_HEADFUL=0 if Indeed's posture changes again.

Cost of this path, worth knowing: it uses the home IP rather than the proxy, and a
visible Chrome window opens for each fetch.

The pure parser (`parse_search_results`) is offline-testable via --html-file.
Output matches tools/_schemas/job.json.

Usage:
    python tools/scraping/indeed_search.py --query "Data Scientist" \
        --location "London" --pages 2 --output .tmp/in.json
    python tools/scraping/indeed_search.py --html-file fixture.html   # offline
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
import time
from html import unescape as _unescape
from pathlib import Path
from urllib.parse import urlencode

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _browser import (goto_resilient, is_challenged, open_browser, settled_content,  # noqa: E402
                      polite_delay, settle)


def _force_indeed_driver() -> tuple[str, bool]:
    """Pin THIS process to the only configuration Indeed currently serves.

    Sets the env vars `_browser` reads, for this process only, so the global
    scraping driver used by LinkedIn/Dezeen is unaffected. Returns
    (driver, headful) for logging."""
    driver = (os.environ.get("JOBAPP_INDEED_DRIVER") or "own").strip().lower()
    headful = (os.environ.get("JOBAPP_INDEED_HEADFUL") or "1").strip() not in ("0", "false", "no")
    os.environ["JOBAPP_BROWSER_DRIVER"] = driver
    if headful:
        os.environ["JOBAPP_HEADFUL"] = "1"
    return driver, headful

# uk.indeed.com for UK roles; change the host if the user's market differs.
BASE = "https://uk.indeed.com/jobs"
SOURCE = "Indeed"


def build_search_url(query: str, location: str, *, start: int = 0,
                     max_age_days: int | None = None) -> str:
    # Indeed's search cards carry NO posted-date text (verified 2026-07-30: the
    # card DOM has title/salary/type/benefits but no "Posted N days ago"), so the
    # downstream age filter in combine_jobs can't bound Indeed results. Indeed's own
    # `fromage=N` query param filters to the last N days SERVER-SIDE, which is the
    # reliable way to honour a date window for this board.
    params = {"q": query, "l": location, "start": start}
    if max_age_days is not None:
        params["fromage"] = max_age_days
    return f"{BASE}?{urlencode(params)}"


def _text(node) -> str:
    return node.get_text(" ", strip=True) if node else ""


def _job_link(card) -> str:
    """Resolve a stable viewjob URL from the card's job key (jk)."""
    a = card.select_one("a.jcs-JobTitle") or card.select_one("h2.jobTitle a") \
        or card.select_one("a[data-jk]")
    jk = ""
    if a:
        jk = a.get("data-jk", "")
        if not jk and a.has_attr("href"):
            m = re.search(r"jk=([0-9a-f]+)", a["href"])
            jk = m.group(1) if m else ""
    return f"https://uk.indeed.com/viewjob?jk={jk}" if jk else ""


_PROVIDER_RE = re.compile(
    r'window\.mosaic\.providerData\["mosaic-provider-jobcards"\]\s*=\s*(\{.*?\});\s*\n',
    re.S)
_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(s: str) -> str:
    """Snippets arrive as a small HTML fragment (usually a <ul>)."""
    return re.sub(r"\s+", " ", _unescape(_TAG_RE.sub(" ", s or ""))).strip()


def parse_provider_data(html: str) -> list[dict]:
    """Parse Indeed's EMBEDDED results JSON rather than the rendered cards.

    WHY (2026-09-15). Indeed's SERP carries
    `window.mosaic.providerData["mosaic-provider-jobcards"]`, a blob holding every
    result as structured data. It beats the DOM on three counts, each of which had
    cost something:

      - `snippet`: roughly 160 characters of the advert itself. Indeed's JOB pages
        are behind a sign-in wall, so this is the only description this pipeline
        can get for the board without an account. It is scored as a snippet, never
        as a JD (see match_and_score.md).
      - `pubDate`: an exact epoch in milliseconds. The card DOM has no date at all
        (the 2026-07-30 finding that forced `fromage=N`), and the relative text
        tops out at "30+ days ago".
      - `jobTypes`: "Full-time", "Part-time", "Internship". He applies for
        full-time roles only (memory `full-time-only`), and inferring that from
        advert prose downstream has misread it before.

    Returns [] when the blob is absent, so `parse_search_results` can fall back to
    the card parser for a layout that does not carry it.
    """
    m = _PROVIDER_RE.search(html or "")
    if not m:
        return []
    try:
        payload = json.loads(m.group(1))
    except ValueError:
        return []
    results = ((payload.get("metaData") or {})
               .get("mosaicProviderJobCardsModel") or {}).get("results") or []
    out = []
    for r in results:
        jk = (r.get("jobkey") or "").strip()
        title = (r.get("title") or r.get("displayTitle") or "").strip()
        if not (jk and title):
            continue
        posted = ""
        pub = r.get("pubDate")
        if isinstance(pub, (int, float, str)) and str(pub).strip().isdigit():
            try:
                posted = _dt.datetime.fromtimestamp(
                    int(pub) / 1000, _dt.timezone.utc).date().isoformat()
            except (ValueError, OSError, OverflowError):
                posted = ""
        salary = ""
        sal = r.get("salarySnippet")
        if isinstance(sal, dict):
            salary = (sal.get("text") or "").strip()
        types = r.get("jobTypes")
        if isinstance(types, str):
            types = [t.strip() for t in types.strip("[]").replace("'", "").split(",") if t.strip()]
        out.append({
            "company": (r.get("company") or "").strip(),
            "position": title,
            "location": (r.get("formattedLocation") or r.get("jobLocationCity") or "").strip(),
            "salary": salary,
            "link": f"https://uk.indeed.com/viewjob?jk={jk}",
            "posted": posted,
            "source": SOURCE,
            # ~160 chars of the advert. EVIDENCE, NOT A JD: score_match counts it
            # toward the pre-rank and still reports the row as title-only.
            "snippet": _strip_html(r.get("snippet") or ""),
            "employment_type": ", ".join(types) if isinstance(types, list) else "",
        })
    return out


def parse_search_results(html: str) -> list[dict]:
    """Structured results first, rendered cards as the fallback. The blob carries
    a snippet, an exact date and the employment type; the DOM carries none of
    those, so a layout that still has cards but no blob degrades rather than
    breaks."""
    structured = parse_provider_data(html)
    if structured:
        return structured
    soup = BeautifulSoup(html, "html.parser")
    cards = soup.select("div.job_seen_beacon") or soup.select("td.resultContent") \
        or soup.select("div.cardOutline")
    jobs: list[dict] = []
    for card in cards:
        # Indeed dropped h2.jobTitle (2026-06); the title now sits in the job
        # link's span[title]. Keep the old selectors as fallbacks.
        title = _text(card.select_one("a.jcs-JobTitle span[title]")
                      or card.select_one("a[data-jk] span[title]")
                      or card.select_one("a span[title]")
                      or card.select_one("h2.jobTitle span[title]")
                      or card.select_one("h2.jobTitle span")
                      or card.select_one("h2.jobTitle"))
        company = _text(card.select_one("span[data-testid='company-name']")
                        or card.select_one("span.companyName"))
        location = _text(card.select_one("div[data-testid='text-location']")
                         or card.select_one("div.companyLocation"))
        salary = _text(card.select_one("div[data-testid='attribute_snippet_testid']")
                       or card.select_one("div.salary-snippet-container")
                       or card.select_one("div.metadata.salary-snippet-container"))
        posted = _text(card.select_one("span[data-testid='myJobsStateDate']")
                       or card.select_one("span.date"))
        link = _job_link(card)
        if not (title and link):
            continue
        jobs.append({"company": company, "position": title, "location": location,
                     "salary": salary, "link": link, "posted": posted, "source": SOURCE})
    return jobs


def _wait_for_a_human(page, seconds: float | None = None) -> bool:
    """Hold a HEADFUL window open so the user can clear a challenge by hand.

    This adapter already runs headful on the own driver, so when the automatic
    path fails there is a real Chrome window sitting in front of a real person
    with a checkbox in it. Waiting is free and asking costs one sentence; the
    alternative is a walled run that reports nothing.

    Returns True if the challenge cleared. Disable with JOBAPP_INDEED_HUMAN_WAIT=0
    for an unattended run, where nobody is there to click and the wait is dead
    time.
    """
    if seconds is None:
        try:
            seconds = float(os.environ.get("JOBAPP_INDEED_HUMAN_WAIT") or 45)
        except ValueError:
            seconds = 45.0
    if seconds <= 0:
        return False
    print(f"  Indeed: challenged. A Chrome window is open: click the verification "
          f"box in it. Waiting up to {int(seconds)}s (JOBAPP_INDEED_HUMAN_WAIT=0 "
          f"to skip this when running unattended)…", flush=True)
    deadline = time.time() + seconds
    while time.time() < deadline:
        time.sleep(2.0)
        try:
            if not is_challenged(page):
                print("  Indeed: cleared.", flush=True)
                return True
        except Exception:      # noqa: BLE001  the page can navigate mid-poll
            continue
    print("  Indeed: still challenged after the wait.", flush=True)
    return False


def fetch_search_html(query: str, location: str, *, start: int = 0,
                      max_age_days: int | None = None) -> tuple[str, bool]:
    """Fetch one Indeed SERP. Returns (html, cleared).

    `cleared` is False when a Cloudflare managed challenge never resolved.
    Indeed began challenging SEARCH pages (not just per-listing detail pages)
    by 2026-08-08: a bare `page.goto` returned a 39k "Just a moment..."
    interstitial, every selector missed, and the run reported "parsed 0 unique
    job(s)" — indistinguishable from a genuinely empty market. Twenty queries
    in a row read as a dead board when the board was simply walled.

    `goto_resilient` is what job_scrape_listing.py has used since 2026-07-03 to
    survive exactly this; the search adapter was never updated to match. Use it
    here, and hand the caller the truth about whether a real page loaded.
    """
    url = build_search_url(query, location, start=start, max_age_days=max_age_days)
    with open_browser(headless=False) as page:
        cleared = goto_resilient(page, url, wait_until="domcontentloaded",
                                 timeout=60_000)
        if not cleared:
            cleared = _wait_for_a_human(page)
        settle(page)
        return settled_content(page), cleared


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--query")
    ap.add_argument("--location", default="United Kingdom")
    ap.add_argument("--pages", type=int, default=1, help="result pages (~15 jobs each)")
    ap.add_argument("--max-age-days", type=int, default=None,
                    help="server-side date window via Indeed's fromage=N (e.g. 14 = "
                         "last 2 weeks); Indeed cards carry no date, so this is the "
                         "only reliable way to bound age for this board")
    ap.add_argument("--html-file", type=Path, help="parse cached HTML instead of fetching")
    ap.add_argument("--save-html", type=Path, help="save fetched HTML (page 1) for fixtures")
    ap.add_argument("--output", type=Path, help="write JSON results here")
    args = ap.parse_args()

    if args.html_file:
        jobs = parse_search_results(args.html_file.read_text(encoding="utf-8"))
    elif args.query:
        drv, hf = _force_indeed_driver()
        print(f"  Indeed: driver={drv} headful={hf} (the only config Indeed serves; "
              f"override with JOBAPP_INDEED_DRIVER / JOBAPP_INDEED_HEADFUL)", flush=True)
        # Indeed serves ~15 results/page via the `start` offset. Advance by the
        # actual batch size and page until a target count, instead of two
        # fixed 10-strided requests that overlapped and capped ~16.
        jobs_per_page, max_requests = 15, 40
        jobs, seen = [], set()
        target = max(1, args.pages) * jobs_per_page
        start, blocked = 0, False
        for _ in range(max_requests):
            html, cleared = fetch_search_html(args.query, args.location, start=start,
                                              max_age_days=args.max_age_days)
            if args.save_html and start == 0:
                args.save_html.parent.mkdir(parents=True, exist_ok=True)
                args.save_html.write_text(html, encoding="utf-8")
            if not cleared:
                # BLOCKED is not EMPTY. Say so, and exit non-zero below, so a
                # walled board can never be mistaken for a board with no jobs.
                blocked = True
                print(f"  Indeed: BLOCKED by an anti-bot challenge at start={start} "
                      f"(no results parsed). Retry with JOBAPP_HEADFUL=1, or wait out "
                      f"the block. This is NOT 'no matching jobs'.", file=sys.stderr)
                break
            batch = parse_search_results(html)
            if not batch:
                break
            new = [j for j in batch if j["link"] not in seen]
            for j in new:
                seen.add(j["link"])
            jobs.extend(new)
            if not new:
                break  # only repeats — reached the tail
            start += len(batch)
            if len(jobs) >= target:
                break
            polite_delay()
    else:
        print("  error: --query or --html-file is required", file=sys.stderr)
        return 2

    seen, deduped = set(), []
    for j in jobs:
        if j["link"] in seen:
            continue
        seen.add(j["link"])
        deduped.append(j)

    blocked = locals().get("blocked", False)
    status = " (BLOCKED — partial/empty)" if blocked else ""
    print(f"  Indeed: parsed {len(deduped)} unique job(s){status}", flush=True)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps({"jobs": deduped}, indent=2), encoding="utf-8")
    else:
        print(json.dumps(deduped[:5], indent=2))
    # Exit 1 on a block so a sweep loop cannot silently record a walled board as
    # a board with nothing on it. A genuinely empty result still exits 0.
    return 1 if blocked else 0


if __name__ == "__main__":
    sys.exit(main())
