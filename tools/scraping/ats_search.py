"""ATS job-board search adapters -> job stubs (with full JDs where the API gives them).

WHY THIS EXISTS (2026-07-30). The pipeline scraped only LinkedIn + Indeed. An audit of
seven roles the user found elsewhere showed FOUR of them (four of them, including both
AECOM AI roles) appeared NOWHERE in 2,960 scraped stubs: they live on company ATS
boards, which the aggregators either never indexed or buried. Those included the two
best-fitting roles of the batch. This tool closes that gap.

These are PUBLIC JSON APIs, so unlike the LinkedIn/Indeed adapters there is no browser,
no residential proxy and no Cloudflare challenge — plain HTTPS + JSON. That makes this
path cheap, fast and reliable; prefer it wherever a target company uses one of these.

Platforms and their access model:
  workable        GLOBAL free-text search across every Workable-hosted company. The
                  single highest-value source here: one query returns matches company-
                  wide AND embeds the full job description, so no second JD fetch.
  ashby           per-org board      api.ashbyhq.com/posting-api/job-board/<org>
  greenhouse      per-board          boards-api.greenhouse.io/v1/boards/<board>/jobs
  lever           per-company        api.lever.co/v0/postings/<company>
  smartrecruiters per-company        api.smartrecruiters.com/v1/companies/<id>/postings
  gem             per-company        jobs.gem.com/api/public/graphql (GraphQL, POST)

Only Workable offers a global search; the rest are per-company, so their company slugs
live in config/ats_boards.yaml. A slug that 404s is reported and skipped, never fatal.

Gem (added 2026-09-15) is the odd one out and worth reading before you touch it. It is
a GraphQL API reached by POST, not a REST GET, and it has no JSON endpoint at all: the
board page is an SPA and the only thing a GET returns is a 4KB shell. The two public
operations the board's own bundle uses are JobBoardList (every posting, no description)
and ExternalJobPosting (one posting WITH descriptionHtml, the first-published
timestamp, requisitionId and employmentType). So a full JD costs one extra call per
posting, which is why fetch_board takes `with_jd`: a sweep wants the descriptions, a
harvest probe only wants to know the board resolves. An unknown slug returns
`{"data": {"jobBoardExternal": null}}` with HTTP 200, never an error status, so the
liveness check is the null, not the status code.

Output matches tools/_schemas/job.json, so this feeds combine_jobs -> cross_reference
-> score_match exactly like the other adapters. Every parser is pure and offline-
testable via --json-file.

    python tools/scraping/ats_search.py --platform workable \
        --query "AI Engineer" --location London --pages 2 --output .tmp/ats_wk.json
    python tools/scraping/ats_search.py --platform ashby --company calder \
        --output .tmp/ats_ashby.json
    python tools/scraping/ats_search.py --all-boards --max-age-days 14 \
        --output .tmp/ats_all.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import requests
import yaml
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _cli import EXIT_USAGE, die, read_json, run  # noqa: E402
from _jobio import dump_jobs, normalize_job  # noqa: E402

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_BOARDS = _REPO_ROOT / "config" / "ats_boards.yaml"

WORKABLE_SEARCH = "https://jobs.workable.com/api/v1/jobs"
ASHBY_BOARD = "https://api.ashbyhq.com/posting-api/job-board/{org}"
GREENHOUSE_BOARD = "https://boards-api.greenhouse.io/v1/boards/{board}/jobs"
LEVER_BOARD = "https://api.lever.co/v0/postings/{company}"
SMARTRECRUITERS_BOARD = "https://api.smartrecruiters.com/v1/companies/{company}/postings"
GEM_GRAPHQL = "https://jobs.gem.com/api/public/graphql"
GEM_JOB_URL = "https://jobs.gem.com/{board}/{ext_id}"

# Both operations are copied from the board's own client bundle, trimmed to the fields
# this pipeline uses. `boardId` is the vanity path segment, e.g. jobs.gem.com/<slug>.
GEM_LIST_QUERY = """
query JobBoardList($boardId: String!) {
  jobBoardExternal(vanityUrlPath: $boardId) { id teamDisplayName pageTitle }
  oatsExternalJobPostings(boardId: $boardId) {
    jobPostings {
      id extId title
      locations { name city isoCountry isRemote }
      job { locationType employmentType department { name } }
    }
  }
}
"""
GEM_POSTING_QUERY = """
query ExternalJobPosting($boardId: String!, $extId: String!) {
  oatsExternalJobPosting(boardId: $boardId, extId: $extId) {
    id extId title descriptionHtml firstPublishedTsSec isUnlistedExternally
    locations { name city isoCountry isRemote }
    job { locationType employmentType requisitionId department { name } }
  }
}
"""
# A board with more postings than this gets its list, and descriptions for the first
# GEM_MAX_JD of them. Same spirit as the SmartRecruiters 500 cap: a sweep must not be
# able to spend an unbounded number of calls on one company.
GEM_MAX_JD = 120

_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 " \
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
_TIMEOUT = 30
_POLITE_SECONDS = 0.7          # these are public APIs, but still don't hammer them

PER_COMPANY_PLATFORMS = ("ashby", "greenhouse", "lever", "smartrecruiters", "gem")
ALL_PLATFORMS = ("workable",) + PER_COMPANY_PLATFORMS


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def html_to_text(html: str) -> str:
    """ATS APIs return descriptions as HTML. Downstream (YAKE keywords, score_match)
    wants plain text, so strip tags but keep block structure as newlines."""
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    text = soup.get_text("\n", strip=True)
    return re.sub(r"\n{3,}", "\n\n", text)


def _iso_date(value: str) -> str:
    """Normalise an API timestamp to YYYY-MM-DD (what combine_jobs._age_days parses)."""
    if not value:
        return ""
    m = re.search(r"\d{4}-\d{2}-\d{2}", str(value))
    return m.group(0) if m else ""


def _get_json(url: str, params: dict | None = None) -> dict | list | None:
    try:
        r = requests.get(url, params=params or {},
                         headers={"User-Agent": _UA, "Accept": "application/json"},
                         timeout=_TIMEOUT)
    except Exception as e:
        print(f"    request failed: {e}", file=sys.stderr)
        return None
    if r.status_code != 200:
        print(f"    HTTP {r.status_code} for {r.url[:110]}", file=sys.stderr)
        return None
    try:
        return r.json()
    except ValueError:
        print(f"    non-JSON response from {r.url[:110]}", file=sys.stderr)
        return None


def _post_json(url: str, payload: dict) -> dict | None:
    """POST a JSON body and return the parsed response. Gem's API is GraphQL, so it
    is the only source here that cannot be reached with _get_json."""
    try:
        r = requests.post(url, json=payload,
                          headers={"User-Agent": _UA, "Accept": "application/json",
                                   "Content-Type": "application/json"},
                          timeout=_TIMEOUT)
    except Exception as e:
        print(f"    request failed: {e}", file=sys.stderr)
        return None
    if r.status_code != 200:
        print(f"    HTTP {r.status_code} for {url}", file=sys.stderr)
        return None
    try:
        body = r.json()
    except ValueError:
        print(f"    non-JSON response from {url}", file=sys.stderr)
        return None
    # GraphQL reports failure in the body with HTTP 200, so a status check is not
    # enough: surface the errors and treat the call as failed.
    if isinstance(body, dict) and body.get("errors"):
        msg = "; ".join(str(e.get("message", e))[:120] for e in body["errors"][:3])
        print(f"    GraphQL error: {msg}", file=sys.stderr)
        return None
    return body


# --------------------------------------------------------------------------- #
# Pure parsers — one per platform, all offline-testable via --json-file
# --------------------------------------------------------------------------- #
def parse_workable(payload: dict) -> list[dict]:
    out = []
    for j in (payload or {}).get("jobs", []) or []:
        loc = j.get("location") or {}
        locs = j.get("locations") or []
        location = locs[0] if locs else ", ".join(
            x for x in [loc.get("city"), loc.get("countryName")] if x)
        # Workable embeds the JD, so these stubs arrive already scorable.
        desc = "\n\n".join(x for x in [j.get("description", ""),
                                       j.get("requirementsSection", "")] if x)
        out.append({
            "company": ((j.get("company") or {}).get("title") or "").strip(),
            "position": (j.get("title") or "").strip(),
            "location": location,
            "link": j.get("url", ""),
            "posted": _iso_date(j.get("created", "")),
            "source": "Workable",
            "description": html_to_text(desc),
        })
    return out


def parse_ashby(payload: dict, org: str = "") -> list[dict]:
    out = []
    for j in (payload or {}).get("jobs", []) or []:
        if j.get("isListed") is False:
            continue
        out.append({
            "company": (payload.get("organizationName") or org or "").strip(),
            "position": (j.get("title") or "").strip(),
            "location": j.get("location") or "",
            "link": j.get("jobUrl") or j.get("applyUrl") or "",
            "posted": _iso_date(j.get("publishedAt", "")),
            "source": "Ashby",
            "description": html_to_text(j.get("descriptionHtml", "")
                                        or j.get("descriptionPlain", "")),
        })
    return out


def parse_greenhouse(payload: dict, board: str = "") -> list[dict]:
    out = []
    for j in (payload or {}).get("jobs", []) or []:
        offices = j.get("offices") or []
        location = (j.get("location") or {}).get("name") or \
                   (offices[0].get("name") if offices else "")
        out.append({
            "company": board,
            "position": (j.get("title") or "").strip(),
            "location": location or "",
            "link": j.get("absolute_url", ""),
            "posted": _iso_date(j.get("updated_at") or j.get("first_published") or ""),
            "source": "Greenhouse",
            "description": html_to_text(j.get("content", "")),
        })
    return out


def parse_lever(payload: list, company: str = "") -> list[dict]:
    out = []
    for j in payload or []:
        cats = j.get("categories") or {}
        out.append({
            "company": company,
            "position": (j.get("text") or "").strip(),
            "location": cats.get("location") or "",
            "link": j.get("hostedUrl") or j.get("applyUrl") or "",
            "posted": _iso_date(
                datetime.fromtimestamp(j["createdAt"] / 1000, timezone.utc).isoformat()
                if isinstance(j.get("createdAt"), (int, float)) else ""),
            "source": "Lever",
            "description": html_to_text(j.get("descriptionPlain")
                                        or j.get("description", "")),
        })
    return out


def parse_smartrecruiters(payload: dict, company: str = "") -> list[dict]:
    out = []
    for j in (payload or {}).get("content", []) or []:
        loc = j.get("location") or {}
        location = loc.get("fullLocation") or ", ".join(
            x for x in [loc.get("city"), loc.get("country")] if x)
        cid = (j.get("company") or {}).get("identifier") or company
        out.append({
            "company": (j.get("company") or {}).get("name") or company,
            "position": (j.get("name") or "").strip(),
            "location": location,
            # The public postings API omits a canonical apply URL; this is the
            # stable jobs.smartrecruiters.com form used by their own board.
            "link": f"https://jobs.smartrecruiters.com/{cid}/{j.get('id','')}",
            "posted": _iso_date(j.get("releasedDate") or j.get("createdOn") or ""),
            "source": "SmartRecruiters",
            "description": "",   # detail needs a per-posting call; fetched on demand
        })
    return out


def _gem_location(posting: dict) -> str:
    """Gem carries a list of location objects plus a separate locationType. Join the
    names, and say REMOTE when that is all the posting commits to, because a bare
    country name on a remote role reads as an office otherwise."""
    names = [(l.get("name") or "").strip()
             for l in (posting.get("locations") or []) if (l.get("name") or "").strip()]
    text = ", ".join(dict.fromkeys(names))
    remote = (posting.get("job") or {}).get("locationType") == "REMOTE" or \
        any(l.get("isRemote") for l in (posting.get("locations") or []))
    if remote and "remote" not in text.lower():
        text = f"{text} (remote)" if text else "Remote"
    return text


def _gem_posting(p: dict, company: str, slug: str) -> dict:
    """One posting node -> a job stub. Shared by both response shapes.

    `company` is the display name the API reports and `slug` is the path segment the
    board lives at. They are NOT the same string and the URL needs the second one:
    building the link from the display name produced jobs.gem.com/Acme/... for a
    board served at /acme, which would have broken dedup against the tracker.
    """
    job = p.get("job") or {}
    ts = p.get("firstPublishedTsSec")
    posted = ""
    if isinstance(ts, (int, float, str)) and str(ts).strip().isdigit():
        posted = datetime.fromtimestamp(int(ts), timezone.utc).date().isoformat()
    return {
        "company": company,
        "position": (p.get("title") or "").strip(),
        "location": _gem_location(p),
        "link": GEM_JOB_URL.format(board=slug or company, ext_id=p.get("extId", "")),
        "posted": posted,
        "source": "Gem",
        "description": html_to_text(p.get("descriptionHtml", "")),
        # Gem is the only adapter whose API states this outright. The user applies for
        # full-time roles only, so a PART_TIME / INTERN posting is worth carrying
        # forward as a fact instead of being inferred from the advert's prose later.
        "employment_type": job.get("employmentType") or "",
    }


def parse_gem(payload: dict, board: str = "") -> list[dict]:
    """Parse EITHER Gem response shape: the board list (no descriptions) or a single
    posting (with one). Both are accepted by the same parser so --json-file can test
    either cached payload without a second --platform name."""
    data = (payload or {}).get("data") or payload or {}
    name = ((data.get("jobBoardExternal") or {}).get("teamDisplayName") or "").strip() \
        if isinstance(data.get("jobBoardExternal"), dict) else ""
    company = name or board
    one = data.get("oatsExternalJobPosting")
    if isinstance(one, dict):
        return [_gem_posting(one, company, board)]
    listing = data.get("oatsExternalJobPostings") or {}
    out = []
    for p in (listing.get("jobPostings") or []):
        if p.get("isUnlistedExternally"):
            continue
        out.append(_gem_posting(p, company, board))
    return out


# --------------------------------------------------------------------------- #
# Fetchers
# --------------------------------------------------------------------------- #
def search_workable(query: str, location: str = "", pages: int = 1) -> list[dict]:
    """Global free-text search. Pages via nextPageToken (20 results/page)."""
    jobs, token = [], None
    for page in range(max(1, pages)):
        params = {"query": query}
        if location:
            params["location"] = location
        if token:
            params["nextPageToken"] = token
        payload = _get_json(WORKABLE_SEARCH, params)
        if not payload:
            break
        batch = parse_workable(payload)
        jobs.extend(batch)
        token = payload.get("nextPageToken")
        total = payload.get("totalSize")
        print(f"    workable '{query}' page {page + 1}: +{len(batch)} "
              f"(total available {total})", flush=True)
        if not token or not batch:
            break
        time.sleep(_POLITE_SECONDS)
    return jobs


def fetch_gem_board(board: str, with_jd: bool = True) -> list[dict] | None:
    """Pull one Gem board. Returns None when the slug does not resolve to a board,
    which Gem signals as a null `jobBoardExternal` under HTTP 200.

    With `with_jd` the descriptions are filled by one extra call per posting, capped
    at GEM_MAX_JD. A posting whose detail call fails keeps its list-level stub, so a
    single bad response costs one description and not the board.
    """
    payload = _post_json(GEM_GRAPHQL, {"operationName": "JobBoardList",
                                       "query": GEM_LIST_QUERY,
                                       "variables": {"boardId": board}})
    if payload is None:
        return None
    if ((payload.get("data") or {}).get("jobBoardExternal")) is None:
        return None
    jobs = parse_gem(payload, board)
    if not with_jd:
        return jobs
    for job in jobs[:GEM_MAX_JD]:
        ext_id = job.get("link", "").rsplit("/", 1)[-1]
        if not ext_id:
            continue
        detail = _post_json(GEM_GRAPHQL, {"operationName": "ExternalJobPosting",
                                          "query": GEM_POSTING_QUERY,
                                          "variables": {"boardId": board,
                                                        "extId": ext_id}})
        parsed = parse_gem(detail or {}, board)
        if parsed and parsed[0].get("description"):
            job["description"] = parsed[0]["description"]
            job["posted"] = parsed[0].get("posted") or job.get("posted", "")
        time.sleep(_POLITE_SECONDS)
    return jobs


def fetch_board(platform: str, company: str, with_jd: bool = True) -> list[dict] | None:
    """Pull one company's board on a per-company platform.

    `with_jd` only means anything for Gem, where a description is a separate call per
    posting; every other platform returns whatever its one call gives.
    """
    if platform == "ashby":
        payload = _get_json(ASHBY_BOARD.format(org=company),
                            {"includeCompensation": "false"})
        return parse_ashby(payload or {}, company)
    if platform == "greenhouse":
        payload = _get_json(GREENHOUSE_BOARD.format(board=company), {"content": "true"})
        return parse_greenhouse(payload or {}, company)
    if platform == "lever":
        payload = _get_json(LEVER_BOARD.format(company=company), {"mode": "json"})
        return parse_lever(payload or [], company)
    if platform == "smartrecruiters":
        out, offset = [], 0
        while True:   # 100/page, walk until exhausted or a sane cap
            payload = _get_json(SMARTRECRUITERS_BOARD.format(company=company),
                                {"limit": 100, "offset": offset})
            if not payload:
                break
            batch = parse_smartrecruiters(payload, company)
            out.extend(batch)
            offset += 100
            if offset >= min(int(payload.get("totalFound", 0)), 500) or not batch:
                break
            time.sleep(_POLITE_SECONDS)
        return out
    if platform == "gem":
        return fetch_gem_board(company, with_jd=with_jd)
    raise ValueError(f"unknown per-company platform: {platform}")


# --------------------------------------------------------------------------- #
def _filter_age(jobs: list[dict], max_age_days: int | None, today: date) -> tuple[list[dict], int]:
    """Drop postings older than the window. A job with NO parseable date is KEPT
    (never drop on doubt — same rule as combine_jobs)."""
    if max_age_days is None:
        return jobs, 0
    kept, dropped = [], 0
    for j in jobs:
        d = _iso_date(j.get("posted", ""))
        if d:
            try:
                if (today - datetime.strptime(d, "%Y-%m-%d").date()).days > max_age_days:
                    dropped += 1
                    continue
            except ValueError:
                pass
        kept.append(j)
    return kept, dropped


def _dedup(jobs: list[dict]) -> tuple[list[dict], int]:
    seen, out, dropped = set(), [], 0
    for j in jobs:
        link = j.get("link", "")
        if not link or link in seen:
            dropped += 1
            continue
        seen.add(link)
        out.append(normalize_job(j))
    return out, dropped


def load_boards(path: Path) -> dict:
    if not path.exists():
        return {}
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("boards", {}) or {}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--platform", choices=ALL_PLATFORMS,
                    help="single platform to query")
    ap.add_argument("--all-boards", action="store_true",
                    help="run every platform in config/ats_boards.yaml (workable "
                         "queries + every per-company board)")
    ap.add_argument("--query", action="append", default=[],
                    help="workable free-text query (repeatable)")
    ap.add_argument("--location", default="London")
    ap.add_argument("--pages", type=int, default=2, help="workable pages (~20 each)")
    ap.add_argument("--company", action="append", default=[],
                    help="company/board slug for a per-company platform (repeatable)")
    ap.add_argument("--boards-config", type=Path, default=_DEFAULT_BOARDS)
    ap.add_argument("--max-age-days", type=int, default=None)
    ap.add_argument("--json-file", type=Path,
                    help="parse a cached API payload instead of fetching (offline test)")
    ap.add_argument("--output", type=Path)
    args = ap.parse_args()

    if not args.platform and not args.all_boards:
        print("  error: --platform or --all-boards is required", file=sys.stderr)
        return 2

    # Offline parser test.
    if args.json_file:
        if not args.platform:
            die("--json-file needs an explicit --platform to know which parser to "
                "use; --all-boards does not imply one", EXIT_USAGE)
        payload = read_json(args.json_file, "--json-file")
        parser = {"workable": lambda p: parse_workable(p),
                  "ashby": lambda p: parse_ashby(p, args.company[0] if args.company else ""),
                  "greenhouse": lambda p: parse_greenhouse(p, args.company[0] if args.company else ""),
                  "lever": lambda p: parse_lever(p, args.company[0] if args.company else ""),
                  "smartrecruiters": lambda p: parse_smartrecruiters(p, args.company[0] if args.company else ""),
                  "gem": lambda p: parse_gem(p, args.company[0] if args.company else "")}[args.platform]
        jobs = parser(payload)
        print(f"  parsed {len(jobs)} job(s) from {args.json_file}")
        if args.output:
            dump_jobs(args.output, [normalize_job(j) for j in jobs], envelope=True)
        return 0

    cfg = load_boards(args.boards_config)
    jobs: list[dict] = []

    platforms = ALL_PLATFORMS if args.all_boards else (args.platform,)
    for platform in platforms:
        if platform == "workable":
            queries = args.query or (cfg.get("workable_queries") or [])
            if not queries:
                print("  workable: no --query and no workable_queries in config, skipped")
                continue
            print(f"  == workable (global search, {len(queries)} quer(y/ies)) ==")
            for q in queries:
                jobs.extend(search_workable(q, args.location, args.pages))
                time.sleep(_POLITE_SECONDS)
            continue

        companies = args.company or (cfg.get(platform) or [])
        if not companies:
            continue
        print(f"  == {platform} ({len(companies)} board(s)) ==")
        for c in companies:
            got = fetch_board(platform, c)
            if got is None:
                print(f"    {platform}/{c}: no such board, skipped", flush=True)
                continue
            print(f"    {platform}/{c}: {len(got)} posting(s)", flush=True)
            jobs.extend(got)
            time.sleep(_POLITE_SECONDS)

    aged, age_dropped = _filter_age(jobs, args.max_age_days, date.today())
    deduped, dup_dropped = _dedup(aged)
    with_jd = sum(1 for j in deduped if (j.get("description") or "").strip())

    print("\nats_search summary")
    print("=" * 40)
    print(f"  raw postings      : {len(jobs)}")
    print(f"  dropped by age    : {age_dropped}"
          + (f" (>{args.max_age_days}d)" if args.max_age_days else ""))
    print(f"  dropped duplicate : {dup_dropped}")
    print(f"  unique            : {len(deduped)}  ({with_jd} with a full JD inline)")
    if args.output:
        dump_jobs(args.output, deduped, envelope=True)
        print(f"  -> {args.output}")
    else:
        print(json.dumps(deduped[:3], indent=2)[:1200])
    return 0


if __name__ == "__main__":
    run(main)
