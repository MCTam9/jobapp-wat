"""Consider job-board adapter → job stubs.

Many VC portfolio job boards (a16z `jobs.a16z.com`, Battery `jobs.battery.com`,
and others) run on the **Consider** platform. The board is a client-side SPA that
loads jobs by POSTing to `/<origin>/api-boards/search-jobs` and rendering the
JSON. Rather than reverse-engineer the obfuscated query payload, this adapter
drives the real board page in a browser and **intercepts the search-jobs XHR
response** — the page constructs the correct query (locations, salary band, etc.)
straight from the URL params the user passes, so whatever filters are in the URL
are honoured for free.

Output matches tools/_schemas/job.json so it feeds straight into
cross_reference.py / sheets_upsert_job.py / match_and_score.

Usage:
    python tools/scraping/consider_search.py \
        --url "https://jobs.a16z.com/jobs?locations=London" \
        --source "a16z portfolio" --max-pages 6 --output .tmp/a16z.json

    # inspect the raw captured API payload (job-object shape) without parsing:
    python tools/scraping/consider_search.py --url "<board url>" --dump-raw .tmp/raw.json

Notes / quirks:
  - Public boards: no datacenter-IP block, so this forces plain headless Chromium
    (it pops ADSPOWER_JOBAPP_PROFILE_ID for the run) — no AdsPower dependency.
  - The board lazy-loads more jobs on scroll; we scroll to the bottom up to
    --max-pages times, collecting every search-jobs response seen.
  - `grouped:true` responses nest a company's roles under one entry; this
    flattens them. Each job carries a stable absolute link built from its slug.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _browser import open_browser  # noqa: E402

SEARCH_PATH = "api-boards/search-jobs"


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


def _first(d: dict, *keys):
    for k in keys:
        v = d.get(k)
        if v not in (None, "", []):
            return v
    return None


def _flatten_jobs(payload: dict) -> list[dict]:
    """A search-jobs response is {jobs:[...]}. With grouped:true each element may
    itself hold a `jobs` array (a company's roles). Yield the leaf job dicts."""
    out: list[dict] = []
    for entry in payload.get("jobs") or []:
        if isinstance(entry, dict) and isinstance(entry.get("jobs"), list) and entry["jobs"]:
            out.extend(j for j in entry["jobs"] if isinstance(j, dict))
        elif isinstance(entry, dict):
            out.append(entry)
    return out


def _normalise(job: dict, origin: str, source: str) -> dict | None:
    title = _first(job, "title", "name", "jobTitle")
    company = _first(job, "companyName", "organizationName")
    # company is often a nested object
    if not company:
        comp = job.get("company") or job.get("organization") or {}
        if isinstance(comp, dict):
            company = _first(comp, "name", "slug")
    # link: prefer an explicit url, else build from slug
    link = _first(job, "url", "applyUrl", "jobUrl")
    slug = _first(job, "slug", "id", "jobSlug")
    if not link and slug:
        link = f"{origin}/jobs/{slug}"
    # location: a list of strings or {name/city/label} objects. Multi-office roles
    # carry dozens of entries; lead with London (the board filter) + summarise rest.
    loc = job.get("locations") or job.get("location") or job.get("offices")
    parts: list[str] = []
    if isinstance(loc, list):
        for x in loc:
            if isinstance(x, str):
                parts.append(x)
            elif isinstance(x, dict):
                parts.append(_first(x, "name", "city", "label") or "")
    elif isinstance(loc, dict):
        parts.append(_first(loc, "name", "city", "label") or "")
    elif loc:
        parts.append(str(loc))
    parts = [p for p in dict.fromkeys(parts) if p]  # dedup, keep order
    london = next((p for p in parts if "london" in p.lower()), None)
    if london and len(parts) > 1:
        location = f"{london} (+{len(parts) - 1} other)"
    else:
        location = ", ".join(parts)
    if job.get("remote"):
        location = (location + " / Remote").strip(" /")
    # salary: {minValue,maxValue,currency:{value},period:{value}}
    salary = ""
    comp = job.get("compensation") or job.get("salary")
    if isinstance(comp, dict):
        lo, hi = comp.get("minValue") or comp.get("min"), comp.get("maxValue") or comp.get("max")
        cur = comp.get("currency")
        cur = (cur.get("value") if isinstance(cur, dict) else cur) or ""
        per = comp.get("period")
        per = (per.get("value") if isinstance(per, dict) else per) or ""
        if lo or hi:
            rng = f"{lo or ''}–{hi or ''}".strip("–")
            salary = " ".join(s for s in [cur, rng, f"/{per}" if per else ""] if s).strip()
    elif isinstance(comp, str):
        salary = comp
    posted = _first(job, "timeStamp", "createdAt", "publishedAt", "postedAt", "updatedAt") or ""

    if not (title and link):
        return None
    return {
        "company": company or "",
        "position": title,
        "location": location,
        "link": link,
        "salary": salary,
        "posted": posted,
        "source": source,
    }


def _pick_filtered_body(bodies: list[dict], url: str) -> dict | None:
    """On load the board fires two search-jobs requests: an unfiltered prefetch
    and the real filtered one carrying the URL's locations / salaryRange. Prefer
    the request whose query actually has a `locations` filter (the filtered one);
    fall back to the last seen."""
    if not bodies:
        return None
    filtered = [b for b in bodies
                if isinstance(b.get("query"), dict) and b["query"].get("locations")]
    return (filtered or bodies)[-1]


def capture(url: str, *, max_pages: int, page_size: int,
            raw_out: Path | None) -> list[dict]:
    """Drive the board page to learn the (board, query) it sends, then replay
    search-jobs through the browser context with the meta.sequence cursor to page
    deterministically through the whole filtered result set."""
    # Public board — force plain Chromium (no AdsPower needed for non-blocked sites).
    os.environ.pop("ADSPOWER_JOBAPP_PROFILE_ID", None)

    origin = _origin(url)
    req_bodies: list[dict] = []
    captured: list[dict] = []
    raw_payloads: list[dict] = []

    with open_browser() as page:
        def on_request(req):
            if SEARCH_PATH in req.url and req.method == "POST":
                try:
                    req_bodies.append(json.loads(req.post_data))
                except Exception:
                    pass

        page.on("request", on_request)
        page.goto(url, wait_until="load", timeout=60_000)
        try:
            page.wait_for_load_state("networkidle", timeout=15_000)
        except Exception:
            pass

        body = _pick_filtered_body(req_bodies, url)
        if not body:
            print("  warn: never saw a search-jobs request; board may have changed",
                  file=sys.stderr)
            return []
        board, query = body.get("board"), body.get("query")

        seq, total = None, None
        for i in range(max_pages):
            meta = {"size": page_size}
            if seq:
                meta["sequence"] = seq
            resp = page.request.post(
                f"{origin}/{SEARCH_PATH}",
                data=json.dumps({"board": board, "query": query, "meta": meta}),
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                timeout=30_000,
            )
            payload = resp.json()
            raw_payloads.append(payload)
            batch = _flatten_jobs(payload)
            captured.extend(batch)
            total = payload.get("total")
            seq = (payload.get("meta") or {}).get("sequence")
            if not batch or not seq or len(captured) >= (total or 0):
                break
            time.sleep(0.6)

    if total is not None and len(captured) < total:
        print(f"  note: collected {len(captured)} of {total} (raise --max-pages "
              f"to go further)", file=sys.stderr)
    if raw_out:
        raw_out.parent.mkdir(parents=True, exist_ok=True)
        raw_out.write_text(json.dumps(raw_payloads, indent=2), encoding="utf-8")
    return captured


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", required=True, help="full board jobs URL incl. filters")
    ap.add_argument("--source", default="Consider board", help="source label for the tracker")
    ap.add_argument("--max-pages", type=int, default=20, help="max API pages to follow")
    ap.add_argument("--page-size", type=int, default=100, help="jobs per API page")
    ap.add_argument("--output", type=Path, help="write parsed JSON results here")
    ap.add_argument("--dump-raw", type=Path, help="also write the raw captured API payloads")
    args = ap.parse_args()

    origin = _origin(args.url)
    raw_jobs = capture(args.url, max_pages=args.max_pages, page_size=args.page_size,
                       raw_out=args.dump_raw)

    jobs, seen = [], set()
    for rj in raw_jobs:
        norm = _normalise(rj, origin, args.source)
        if not norm or norm["link"] in seen:
            continue
        seen.add(norm["link"])
        jobs.append(norm)

    print(f"  Consider [{args.source}]: parsed {len(jobs)} unique job(s) "
          f"from {len(raw_jobs)} raw entries", flush=True)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps({"jobs": jobs}, indent=2), encoding="utf-8")
    else:
        print(json.dumps(jobs[:5], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
