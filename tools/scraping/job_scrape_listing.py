"""Fetch one job listing URL → full job-description JSON.

Board-agnostic: tries a ladder of common JD containers (LinkedIn, Indeed,
Greenhouse, Lever, Workday, generic) and falls back to the largest text block.
Runs through AdsPower for boards that block datacenter IPs. Pure extractor
(`extract_description`) is offline-testable via --html-file.

Usage:
    python tools/scraping/job_scrape_listing.py --url "<listing-url>" \
        --output .tmp/jd.json
    python tools/scraping/job_scrape_listing.py --html-file fixture.html
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from html import unescape
from pathlib import Path

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _browser import goto_resilient, open_browser, polite_delay, settle, settled_content  # noqa: E402
from _cli import EXIT_REFUSED  # noqa: E402
from _jobio import dump_jobs, load_jobs, normalize_job  # noqa: E402

# Indeed JOB pages sit behind a sign-in wall, and the decision (2026-09-15) is to
# leave them there. Reaching them needs an authenticated session, which puts the
# user's own Indeed account behind automation that Indeed's terms forbid: the
# account carries live applications and employer messages, and a suspension costs
# those. The 2026-08-09 measurement says it probably would not even work, since
# detail pages rate-limited after roughly ONE request per session. So this tool
# refuses the fetch and tells the user how to supply the page by hand, and
# `indeed_search.py` reads the ~160-character snippet Indeed embeds in its own
# results JSON, which is enough to pre-rank.
_INDEED_JOB_RE = re.compile(r"indeed\.com/(?:viewjob|m/viewjob|rc/clk)", re.I)


def is_indeed_job_page(url: str) -> bool:
    return bool(_INDEED_JOB_RE.search(url or ""))


def indeed_manual_instructions(url: str) -> str:
    jk = ""
    m = re.search(r"jk=([0-9a-f]+)", url or "")
    if m:
        jk = m.group(1)
    stem = f".tmp/indeed_{jk or 'job'}.html"
    return (f"  REFUSED: {url}\n"
            f"  Indeed job pages are behind a sign-in wall, and this pipeline does "
            f"not automate a logged-in Indeed account (see the Indeed section of "
            f"workflows/scrape_jobs.md).\n"
            f"  To read this one:\n"
            f"    1. open the link in your own browser, signed in as yourself\n"
            f"    2. save the page (File > Save Page As) to {stem}\n"
            f"    3. python tools/scraping/job_scrape_listing.py "
            f"--html-file {stem} --url \"{url}\" --output .tmp/indeed_jd.json\n"
            f"  For ranking alone the search snippet is usually enough: "
            f"indeed_search.py carries one per result.")

# Container selectors in priority order — first non-trivial hit wins.
JD_SELECTORS = [
    "div.jobs-description__content",            # LinkedIn logged-in
    "div.jobs-description-content__text",       # LinkedIn logged-in
    "div#job-details",                          # LinkedIn logged-in
    "article.jobs-description__container",      # LinkedIn logged-in
    "div.show-more-less-html__markup",          # LinkedIn guest
    "div.description__text",                    # LinkedIn guest
    "div#jobDescriptionText",                   # Indeed
    "div#content .opening",                     # Lever
    "div#grnhse_app, div.job__description",     # Greenhouse
    "div[data-automation-id='jobPostingDescription']",  # Workday
    "div.job-description, section.job-description",
    "article",
]

# When we fall back to a whole-page text block (logged-in LinkedIn DOM drift), the
# real JD is bracketed by a start marker and a footer marker; everything else is
# nav + language-selector chrome. clean_description() recovers the body.
# Dezeen Jobs wraps the body between "Share this" (after the title/company header,
# preceded by "Your application has been submitted / Browse more jobs" chrome) and
# a "Browse more jobs / Dezeen Jobs Daily" footer.
_JD_START_MARKERS = ["About the job", "Share this"]
_JD_FOOTER_MARKERS = [
    "Set alert", "People also viewed", "Similar jobs", "Show more jobs",
    "More jobs", "Recommended for you", "Recommended Content", "Select language",
    "See who you know", "Referrals increase", "Get notified about new",
    # Dezeen Jobs footer chrome
    "Browse more jobs", "Dezeen Jobs Daily", "Apply for this job",
    "Sign up to our newsletter", "Share this job", "Save job", "Subscribe",
]
# Exact standalone nav/boilerplate lines to drop (case-insensitive, whole-line).
_CHROME_LINES = {
    "skip to search", "skip to main content", "skip to primary content",
    "skip to aside", "skip to footer", "home", "my network", "jobs", "messaging",
    "notifications", "me", "for business", "apply", "save", "easy apply",
    "promoted by hirer", "promoted by hirer ·", "responses managed off linkedin",
    "hybrid", "full-time", "on-site", "remote", "use ai to assess how you fit",
    "show match details", "tailor my resume", "help me stand out", "show all",
    "people you can reach out to", "·",
}


def clean_description(text: str) -> str:
    """Strip LinkedIn page chrome from an extracted description. No-op for clean
    Indeed/ATS text (markers simply absent)."""
    if not text:
        return text
    # 1) Slice from the JD start marker if present.
    for m in _JD_START_MARKERS:
        i = text.find(m)
        if i != -1:
            text = text[i + len(m):]
            break
    # 2) Cut at the earliest footer marker.
    cut = len(text)
    for m in _JD_FOOTER_MARKERS:
        k = text.find(m)
        if k != -1:
            cut = min(cut, k)
    text = text[:cut]
    # 3) Drop standalone nav lines + counter lines like "0 notifications" / "16".
    out = []
    for ln in text.splitlines():
        s = ln.strip()
        low = s.lower()
        if low in _CHROME_LINES:
            continue
        if re.fullmatch(r"\d+", s) or re.fullmatch(r"\d+\s+notifications?", low):
            continue
        if low.startswith("retry ") and ("premium" in low or "£0" in low):
            continue
        out.append(ln)
    return "\n".join(out).strip()


def _clean(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _jsonld_jobposting(soup) -> dict:
    """Pull the schema.org JobPosting blob many boards emit (Dezeen, Greenhouse,
    Indeed, LinkedIn). It states title/company/location/date outright, so it beats
    guessing at CSS selectors: Dezeen's only <h1> is the SITE banner ("Dezeen
    Jobs"), which silently became the job title on every single-URL fetch.

    Returns {} when absent or unparseable — callers keep their selector fallback."""
    for sc in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(sc.string or sc.get_text() or "")
        except (ValueError, TypeError):
            continue
        nodes = data if isinstance(data, list) else (data.get("@graph") or [data])
        for node in nodes:
            if not isinstance(node, dict) or node.get("@type") != "JobPosting":
                continue
            org = node.get("hiringOrganization")
            company = org.get("name", "") if isinstance(org, dict) else (org or "")
            loc = node.get("jobLocation")
            if isinstance(loc, list):
                loc = loc[0] if loc else {}
            addr = loc.get("address", "") if isinstance(loc, dict) else ""
            if isinstance(addr, dict):  # some boards nest a PostalAddress
                addr = ", ".join(
                    str(addr[k]) for k in
                    ("addressLocality", "addressRegion", "addressCountry") if addr.get(k)
                )
            return {
                "title": str(node.get("title") or "").strip(),
                "company": str(company or "").strip(),
                "location": str(addr or "").strip(),
                "posted": str(node.get("datePosted") or "").strip(),
                "description": str(node.get("description") or ""),
            }
    return {}


def extract_description(html: str) -> dict:
    """Return {title, company, location, posted, salary, description} best-effort
    from a listing page. Structured JobPosting data wins where present."""
    soup = BeautifulSoup(html, "html.parser")
    meta = _jsonld_jobposting(soup)  # before decompose() strips the ld+json <script>
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    title = ""
    for sel in ["h1.top-card-layout__title", "h1.jobsearch-JobInfoHeader-title",
                "h1[data-testid='jobTitle']", "h1"]:
        node = soup.select_one(sel)
        if node:
            title = node.get_text(" ", strip=True)
            break

    company = ""
    for sel in ["a.topcard__org-name-link", "span.topcard__flavor",
                "div[data-testid='inlineHeader-companyName']", "span.companyName"]:
        node = soup.select_one(sel)
        if node:
            company = node.get_text(" ", strip=True)
            break

    description = ""
    for sel in JD_SELECTORS:
        node = soup.select_one(sel)
        if node:
            txt = _clean(node.get_text("\n", strip=True))
            if len(txt) > 200:  # ignore stub containers
                description = txt
                break
    if not description:
        # Fallback: the single largest text block on the page.
        blocks = [(_clean(d.get_text("\n", strip=True))) for d in soup.find_all(["div", "section"])]
        description = max(blocks, key=len, default="")

    description = clean_description(description)
    if not description and meta.get("description"):
        # Last resort: the JobPosting blob carries an HTML-escaped body.
        description = _clean(
            BeautifulSoup(unescape(meta["description"]), "html.parser").get_text("\n", strip=True)
        )
    # Many boards (Dezeen especially) print a "Salary: £x - £y" / "Salary:
    # Undisclosed" line in the body. Capture it so it reaches the tracker.
    salary = ""
    m = re.search(r"Salary:\s*([^\n]+)", description)
    if m:
        salary = m.group(1).strip()
    return {"title": meta.get("title") or title,
            "company": meta.get("company") or company,
            "location": meta.get("location", ""),
            "posted": meta.get("posted", ""),
            "salary": salary,
            "description": description}


def _scroll_through(page, passes: int) -> None:
    """Scroll the page in steps so viewport-lazy blocks actually render.

    `settle` scrolls once, 700px, which is enough for an ordinary job advert where
    the whole JD is in the initial payload. It is not enough for a page that
    renders a block only when it scrolls into view: a Notion candidate hub fetched
    on 2026-09-05 returned every one of its embedded databases as the literal text
    "No results", which reads exactly like an empty page rather than an unrendered
    one. Best-effort throughout, because a scroll failure must not lose a JD that
    was already captured."""
    for _ in range(max(0, passes)):
        try:
            page.mouse.wheel(0, 2_000)
            page.wait_for_timeout(900)
        except Exception:
            return
    try:
        page.wait_for_load_state("networkidle", timeout=8_000)
    except Exception:
        pass


def _grab_html(page, url: str, scroll_passes: int = 0) -> tuple[str, bool]:
    """Navigate to a listing and return (html, cleared). `cleared` is False when a
    Cloudflare managed challenge never resolved (headless can't clear one — retry
    the run with JOBAPP_HEADFUL=1, which also persists cf_clearance for next time)."""
    # domcontentloaded, not "load": with images/fonts blocked and a residential
    # proxy, waiting for full load often times out on heavy boards.
    cleared = goto_resilient(page, url, wait_until="domcontentloaded", timeout=60_000)
    settle(page)
    # LinkedIn guest pages hide the full JD behind a "show more" button.
    try:
        btn = page.query_selector("button.show-more-less-html__button")
        if btn:
            btn.click()
            page.wait_for_timeout(800)
    except Exception:
        pass
    _scroll_through(page, scroll_passes)
    return settled_content(page), cleared


def fetch_html(url: str, scroll_passes: int = 0) -> tuple[str, bool]:
    """(html, cleared) for one listing. The `cleared` flag USED to be dropped here,
    which made --url the one path with no block detection: a challenged fetch was
    written out as a normal JD and only looked odd if someone read the char count
    (Dezeen, 2026-08-11, 259 chars of "Performing security verification")."""
    with open_browser() as page:
        return _grab_html(page, url, scroll_passes)


def _merge_jd(job: dict, html: str) -> dict:
    """Merge an extracted JD back into a stub (description + salary backfill)."""
    parsed = extract_description(html)
    merged = dict(job)
    merged["description"] = parsed.get("description", "")
    if parsed.get("salary") and not merged.get("salary"):
        merged["salary"] = parsed["salary"]
    merged.pop("_jd_blocked", None)
    merged.pop("_jd_unfetched", None)
    return merged


def plan_batch(jobs: list[dict], max_fetch: int) -> tuple[list[dict], list[dict], list[dict]]:
    """Split stubs into (already_have_jd, to_fetch, over_cap). Pure, so the cap's
    ORDER is testable without a browser.

    Two rules, both from the 2026-09-15 coverage audit:

    1. A stub that already carries a description is NOT re-fetched. ATS adapters
       (Workable/Ashby/Greenhouse/Lever/Gem) embed the JD, and re-fetching one
       through a browser only re-exposes it to Cloudflare for nothing. The
       workflow said to filter these out by hand before calling; doing it here
       means forgetting costs nothing.
    2. The cap falls on the LOWEST pre-rank. Input is sorted by `fit_score`
       descending when scored, so a run that cannot afford every survivor spends
       its budget on the most promising ones and NAMES the rest.
    """
    have = [j for j in jobs if (j.get("description") or "").strip()]
    want = [j for j in jobs if not (j.get("description") or "").strip()]
    # Indeed job pages are a sign-in wall this pipeline deliberately does not
    # automate, so a batch must not spend a browser launch (or a challenge) on one.
    # They keep their search snippet and come back flagged.
    want = [j for j in want if not is_indeed_job_page(j.get("link", ""))]
    want.sort(key=lambda j: (j.get("fit_score") if isinstance(j.get("fit_score"), int)
                             else j.get("score") if isinstance(j.get("score"), int)
                             else -1), reverse=True)
    if max_fetch is not None and max_fetch >= 0:
        return have, want[:max_fetch], want[max_fetch:]
    return have, want, []


def fetch_batch(jobs: list[dict], max_fetch: int | None = None) -> list[dict]:
    """Fetch full JDs for many stubs, merging `description` back into each stub.

    Pass 1 uses ONE shared session (fewer launches, more human-like). Pass 2
    re-fetches anything that hit an anti-bot challenge in its OWN fresh isolated
    context — empirically, challenged boards (Indeed/Cloudflare) flag a
    long-lived shared session, but a clean context clears them. A single failure
    is logged and skipped, never aborts the batch.

    `max_fetch` caps the run. Everything is returned either way: a stub past the
    cap comes back unchanged carrying `_jd_unfetched`, so a shortlist can never
    contain a role that was silently never looked at.
    """
    skipped_indeed = [j for j in jobs if is_indeed_job_page(j.get("link", ""))
                      and not (j.get("description") or "").strip()]
    kept, jobs, over_cap = plan_batch(jobs, max_fetch)
    if skipped_indeed:
        print(f"  {len(skipped_indeed)} Indeed job page(s) NOT fetched: sign-in "
              f"walled, and the account is deliberately not automated. They keep "
              f"their search snippet; fetch one by hand with --html-file if you "
              f"need the full advert.", flush=True)
    if kept:
        print(f"  {len(kept)} stub(s) already carry a JD (ATS inline), not re-fetched",
              flush=True)
    if over_cap:
        print(f"  CAP: {len(over_cap)} stub(s) past --max-fetch {max_fetch} were NOT "
              f"fetched. They are the lowest pre-ranks and they are still in the "
              f"output, flagged `_jd_unfetched`:", flush=True)
        for j in over_cap[:20]:
            print(f"      {j.get('company','?')[:24]:26}{j.get('position','?')[:52]}",
                  flush=True)
        if len(over_cap) > 20:
            print(f"      … and {len(over_cap) - 20} more", flush=True)
    out: list[dict] = []
    blocked: list[int] = []            # indices in `out` to retry fresh
    # A WALLED BOARD IS NOT A SLOW ONE. On 2026-08-09 an Indeed batch of 63 was
    # challenged on 62, then retried all 62 in fresh contexts and recovered ONE —
    # 126 fetches and about an hour to learn what the first eight already showed.
    # Indeed's SEARCH pages clear on the own driver but its DETAIL pages are hard
    # rate-limited after roughly one request. So: give up early and say why.
    give_up_after = max(6, len(jobs) // 8)
    consecutive = 0
    aborted = False
    with open_browser() as page:
        for i, job in enumerate(jobs, 1):
            if consecutive >= give_up_after and not any(j.get("description") for j in out):
                aborted = True
                print(f"  ABORTING pass 1: {consecutive} consecutive challenges and not one "
                      f"JD recovered. This board is walled right now, not slow — "
                      f"{len(jobs) - i + 1} listing(s) skipped. Fetch a couple by hand with "
                      f"--url, or come back later.", flush=True)
                out.extend(dict(j) for j in jobs[i - 1:])
                break
            url = job.get("link", "")
            label = f"[{i}/{len(jobs)}] {job.get('position','?')[:38]} @ {job.get('company','?')[:18]}"
            if not url:
                print(f"  {label} — no link, skipped", flush=True)
                out.append(job)
                continue
            try:
                html, cleared = _grab_html(page, url)
                if cleared:
                    merged = _merge_jd(job, html)
                    out.append(merged)
                    consecutive = 0
                    print(f"  {label} — {len(merged['description'])} chars", flush=True)
                else:
                    m = dict(job)
                    m["description"] = ""
                    m["_jd_blocked"] = True
                    out.append(m)
                    blocked.append(len(out) - 1)
                    consecutive += 1
                    print(f"  {label} — challenged (queued for fresh retry)", flush=True)
            except Exception as e:
                print(f"  {label} — FETCH FAILED: {e}", flush=True)
                out.append(job)
            if i < len(jobs):
                polite_delay()

    # Pass 2: fresh isolated context per challenged listing (outer session closed).
    if blocked and aborted:
        print(f"  skipping the fresh-context retry of {len(blocked)} listing(s): pass 1 "
              f"proved the board is walled, so retrying is just the same hour again.",
              flush=True)
    elif blocked:
        print(f"  retrying {len(blocked)} challenged listing(s) in fresh contexts…", flush=True)
        for idx in blocked:
            job = out[idx]
            url = job.get("link", "")
            label = f"  [retry] {job.get('position','?')[:38]} @ {job.get('company','?')[:18]}"
            try:
                with open_browser() as page:
                    html, cleared = _grab_html(page, url)
                if cleared:
                    out[idx] = _merge_jd(job, html)
                    print(f"{label} — {len(out[idx]['description'])} chars (recovered)", flush=True)
                else:
                    print(f"{label} — still BLOCKED", flush=True)
            except Exception as e:
                print(f"{label} — retry FAILED: {e}", flush=True)
            polite_delay()
    for j in over_cap:
        m = dict(j)
        m["_jd_unfetched"] = "cap"
        out.append(m)
    for j in skipped_indeed:
        m = dict(j)
        m["_jd_unfetched"] = "indeed-signin"
        out.append(m)
    return kept + out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", help="listing URL to fetch")
    ap.add_argument("--input", type=Path, help="batch: jobs JSON of stubs to enrich with JDs")
    ap.add_argument("--html-file", type=Path, help="parse cached HTML instead of fetching")
    ap.add_argument("--save-html", type=Path,
                    help="also write the fetched HTML here (feed it back via --html-file "
                         "to iterate on selectors without re-fetching a gated board)")
    ap.add_argument("--output", type=Path, help="write JSON result here")
    ap.add_argument("--max-fetch", type=int, default=150, metavar="N",
                    help="batch: fetch at most N JDs, spending the budget on the "
                         "HIGHEST pre-ranks first (input is sorted by fit_score). "
                         "Stubs past the cap are still returned, flagged "
                         "`_jd_unfetched`, and named in the output. Default 150, "
                         "which covered every sweep measured to 2026-09-15; use a "
                         "negative value for no cap. Stubs that already carry a "
                         "description (ATS inline) are never re-fetched and do not "
                         "count against it")
    ap.add_argument("--scroll-passes", type=int, default=0, metavar="N",
                    help="scroll N times before capturing, for pages that render a "
                         "block only when it scrolls into view (Notion hubs, some "
                         "SPA boards). Costs ~1s per pass; 0 (default) keeps an "
                         "ordinary advert fetch as fast as it was")
    args = ap.parse_args()

    # Batch mode: one session, many listings → enriched jobs list.
    if args.input:
        # Shared loud loader. Hand-rolling the envelope unwrap here is exactly
        # the silent-drop bug _jobio was written to kill: a bare single-job dict
        # evaporated to [] with no error.
        stubs = load_jobs(args.input)
        enriched = fetch_batch(stubs, args.max_fetch)
        got = sum(1 for j in enriched if (j.get("description") or "").strip())
        uncapped = sum(1 for j in enriched if j.get("_jd_unfetched"))
        blocked = sum(1 for j in enriched if j.get("_jd_blocked"))
        print(f"\n  batch: {got}/{len(enriched)} JD(s) present "
              f"({blocked} blocked, {uncapped} past the cap)", flush=True)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(enriched, indent=2), encoding="utf-8")
        return 0

    if args.html_file:
        result = extract_description(args.html_file.read_text(encoding="utf-8"))
    elif args.url:
        if is_indeed_job_page(args.url):
            print(indeed_manual_instructions(args.url), file=sys.stderr)
            return EXIT_REFUSED
        html, cleared = fetch_html(args.url, args.scroll_passes)
        if args.save_html:
            args.save_html.parent.mkdir(parents=True, exist_ok=True)
            args.save_html.write_text(html, encoding="utf-8")
        if not cleared:
            # Refuse to write. A blocked fetch that returns 0 is worse than a
            # crash: the scored/tailored artifacts downstream all look fine.
            print(f"  BLOCKED: {args.url} never cleared its anti-bot challenge; "
                  f"nothing written. Retry with JOBAPP_HEADFUL=1 (persists a "
                  f"cf_clearance cookie for next time), or save the page by hand "
                  f"and parse it with --html-file.", file=sys.stderr)
            return 1
        result = extract_description(html)
        result["link"] = args.url
    else:
        print("  error: --url, --input, or --html-file is required", file=sys.stderr)
        return 2

    # Emit the SAME shape as the batch/search stages: a {'jobs': [...]} envelope with
    # `position` mirrored from `title` and `source`/`location` present, so a --url
    # fetch feeds score_match / sheets_upsert_job directly (no remap, no silent drop
    # from `data.get('jobs', [])`). normalize_job fills the title<->position alias.
    result.setdefault("source", "Company site")
    result.setdefault("location", "")
    result = normalize_job(result)

    print(f"  {result.get('title','?')} @ {result.get('company','?')} "
          f"— {len(result.get('description',''))} chars", flush=True)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        dump_jobs(args.output, [result], envelope=True)
    else:
        print(json.dumps({"jobs": [result]}, indent=2)[:1500])
    return 0


if __name__ == "__main__":
    sys.exit(main())
