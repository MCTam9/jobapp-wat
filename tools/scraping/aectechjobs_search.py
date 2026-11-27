"""AEC Tech Jobs (aectechjobs.com) search adapter → job stubs.

A niche board for AEC / construction-technology software firms: the small and
mid-sized product companies an AEC-tech adviser told the user to target over
practices (2026-11-11). LinkedIn sweeps miss most of them because they are small.

The site is a Bubble app: the search page is a client-rendered shell, so it must
go through the browser (`open_browser`). It reads only the public search page a
visitor sees; it does not call the app's data API.

The pure parser (`parse_search_results`) is offline-testable via --html-file.
Output matches tools/_schemas/job.json. Postings carry a relative date
("Posted 3 days ago"), converted to an absolute date against today.

Usage:
    python tools/scraping/aectechjobs_search.py --output .tmp/aectj.json
    python tools/scraping/aectechjobs_search.py --region "" --output .tmp/w.json   # worldwide
    python tools/scraping/aectechjobs_search.py --html-file fixture.html   # offline
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _browser import dismiss_cookies, open_browser, settle, settled_content  # noqa: E402

BASE = "https://aectechjobs.com"
SEARCH_URL = f"{BASE}/search"
SOURCE = "AEC Tech Jobs"


def _text(node) -> str:
    return node.get_text(" ", strip=True) if node else ""


_AGO = re.compile(r"posted\s+(\d+)\s+(day|days|week|weeks|month|months|hour|hours)\s+ago", re.I)


def parse_posted(raw: str, today: date | None = None) -> str:
    """'Posted 3 days ago' -> ISO date. 'today'/hours -> today. Unknown -> ''."""
    today = today or date.today()
    raw = (raw or "").strip()
    if re.search(r"posted\s+(today|just now)", raw, re.I):
        return today.isoformat()
    m = _AGO.search(raw)
    if not m:
        return ""
    n, unit = int(m.group(1)), m.group(2).lower()
    days = n if unit.startswith("day") else n * 7 if unit.startswith("week") \
        else n * 30 if unit.startswith("month") else 0
    return (today - timedelta(days=days)).isoformat()


_CARDS = "div.RepeatingGroup.cmhsaT > div.group-item"


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


def _company_from_link(link: str, title: str, shown: str) -> str:
    """The job URL is /job/<company-slug>-<title-slug>. Bubble reuses list cells,
    so a card can show the PREVIOUS card's company text while its link is right
    (seen live 2026-11-12: three cards all read 'Freeda'). Trust the link when the
    shown company does not prefix it."""
    path = _slug(link.rsplit("/job/", 1)[-1])
    if shown and path.startswith(_slug(shown)):
        return shown
    tslug = _slug(title)
    head = path[: -len(tslug)].strip("-") if tslug and path.endswith(tslug) else ""
    if not head:
        idx = path.find(tslug) if tslug else -1
        head = path[:idx].strip("-") if idx > 0 else ""
    return head.replace("-", " ").title() if head else shown


def parse_search_results(html: str, today: date | None = None) -> list[dict]:
    """One stub per result card.

    A card's visible strings run: title, company, location, "Posted N days ago",
    then a hidden list of every role category, then "×" and the card's own
    category. The category is kept as `role_type` (e.g. Software, Product,
    Customer Success) for triage; it is not part of the job schema's core."""
    soup = BeautifulSoup(html, "html.parser")
    jobs: list[dict] = []
    for card in soup.select(_CARDS):
        a = card.select_one("a[href*='/job/']")
        link = a["href"] if a and a.has_attr("href") else ""
        if link.startswith("/"):
            link = BASE + link
        texts = [t.strip() for t in card.find_all(string=True) if t.strip()]
        if not link or len(texts) < 2:
            continue
        posted_raw = next((t for t in texts if t.lower().startswith("posted")), "")
        head = texts[: texts.index(posted_raw)] if posted_raw else texts[:3]
        title, company = head[0], head[1] if len(head) > 1 else ""
        location = head[2] if len(head) > 2 else ""
        role_type = texts[texts.index("×") + 1] if "×" in texts[:-1] else ""
        company = _company_from_link(link, title, company)
        jobs.append({"company": company, "position": title, "location": location,
                     "salary": "", "link": link, "posted": parse_posted(posted_raw, today),
                     "source": SOURCE, "role_type": role_type})
    return jobs


# Filters are plain <select>s, found by an option they carry (cards hold selects too).
_REGION_HAS = "North America"

# WHAT AN ANONYMOUS VISITOR GETS (measured 2026-11-12): the 13 most recent matches
# for the chosen region, out of e.g. "135 results" for Europe, with no pagination.
# Scrolling the list loads nothing. The keyword box did not apply from automation
# (filled or typed, the count stayed at 135, and the box reported not visible),
# and the Country dropdown has no options until a human opens it. So this adapter
# is a RECENCY MONITOR: run it every sweep and it sees each new European posting
# while it is among the 13 newest, roughly a week or two at the board's rate.
# London filtering happens downstream in combine_jobs.py.


def _choose(pg, has_option: str, label: str) -> bool:
    try:
        sel = pg.locator("select").filter(has=pg.locator("option", has_text=has_option)).first
        sel.select_option(label=label, timeout=8_000, force=True)
        settle(pg, min_s=2.5, max_s=4.0)
        return True
    except Exception as exc:  # noqa: BLE001 - a missing option is reported, not fatal
        print(f"  could not choose {label!r} ({type(exc).__name__}: {str(exc)[:160]})",
              file=sys.stderr)
        return False


def fetch_search_html(*, region: str = "Europe") -> tuple[str, list[str]]:
    """Load the search page, apply the region filter, return (html, notes)."""
    notes: list[str] = []
    with open_browser() as pg:
        pg.goto(SEARCH_URL, wait_until="load", timeout=60_000)
        settle(pg, min_s=4.0, max_s=6.0)
        dismiss_cookies(pg)
        if region and not _choose(pg, _REGION_HAS, region):
            notes.append(f"region {region!r} not applied: results are worldwide")
        # The list re-renders in place after a filter change; capture until two
        # consecutive reads parse to the same cards.
        html, prev = settled_content(pg), None
        for _ in range(4):
            cur = [(j["link"], j["location"]) for j in parse_search_results(html)]
            if cur == prev:
                break
            prev = cur
            settle(pg, min_s=3.0, max_s=4.0)
            html = settled_content(pg)
    total = re.search(r"(\d[\d,]*) results", html)
    print(f"  region {region or 'worldwide'}: {total.group(1) if total else '?'} matching, "
          f"{len(parse_search_results(html))} visible", flush=True)
    return html, notes


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--region", default="Europe", help="Location filter ('' for worldwide)")
    ap.add_argument("--html-file", type=Path, help="parse cached HTML instead of fetching")
    ap.add_argument("--save-html", type=Path, help="save the fetched page for fixtures")
    ap.add_argument("--output", type=Path, help="write JSON results here")
    args = ap.parse_args()

    if args.html_file:
        html, notes = args.html_file.read_text(encoding="utf-8"), []
    else:
        html, notes = fetch_search_html(region=args.region)
        if args.save_html:
            args.save_html.parent.mkdir(parents=True, exist_ok=True)
            args.save_html.write_text(html, encoding="utf-8")
    for n in notes:
        print(f"  NOTE: {n}", file=sys.stderr)

    seen, jobs = set(), []
    for j in parse_search_results(html):
        if j["link"] not in seen:
            seen.add(j["link"])
            jobs.append(j)
    if not jobs and not args.html_file:
        print("  AEC Tech Jobs: 0 cards parsed. The page may not have rendered or the "
              "layout changed. This is NOT 'no matching jobs'.", file=sys.stderr)
        return 1
    print(f"  AEC Tech Jobs: parsed {len(jobs)} unique job(s)", flush=True)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps({"jobs": jobs}, indent=2), encoding="utf-8")
    else:
        print(json.dumps(jobs[:5], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
