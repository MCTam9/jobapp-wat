"""Instagram job-discovery adapter -> job stubs.

Small studios (especially architecture/Part II) post "we're hiring" on Instagram
and nowhere else. IG walls logged-out access and does NOT ship post captions in the
page HTML; the web app loads them via authenticated GraphQL / api/v1 XHR after
render. The robust method (see workflows/instagram-scraping-playbook.md) is to let
IG's OWN logged-in JS fetch the posts and capture those network responses, then
parse captions + metadata out of the JSON.

This adapter:
  1. live_capture(): opens a handle's profile in the AdsPower browser, listens on
     context responses, scrolls to trigger lazy-load, and collects caption-bearing
     JSON bodies. Early-stops when no new posts arrive or posts pre-date --since.
  2. find_posts(): pure parser, recursively pulls {shortcode, url, taken_at, owner,
     caption} from BOTH the GraphQL (edge_media_to_caption) and api/v1 (caption)
     shapes. Offline-unit-tested (the verified core).
  3. is_hiring() + guess_role(): keyword filter to keep only hiring posts and a
     best-effort role label. Final role/location parsing stays with the agent.
Output matches tools/_schemas/job.json so it flows into combine_jobs ->
cross_reference -> score_match like every other source.

LIVE runs need AdsPower running with a profile LOGGED IN to Instagram. Set
ADSPOWER_IG_PROFILE_ID to use a dedicated IG profile (recommended: a secondary
account, not your personal one); otherwise it falls back to the default JobApp
profile via _browser.open_browser.

Usage:
    python tools/scraping/instagram_search.py --handle zahahadidarchitects --since 2026-06-01
    python tools/scraping/instagram_search.py --config            # all config/search.yaml handles
    python tools/scraping/instagram_search.py --json-file cap.json # offline parser test
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _browser import open_browser, polite_delay  # noqa: E402

SOURCE = "Instagram"
_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_CONFIG = _REPO_ROOT / "config" / "search.yaml"

# Caption-bearing responses look like these.
_CAP_MARKERS = ("edge_media_to_caption", '"caption"')

# Hiring signals (word-boundary, case-insensitive). Kept broad; the agent reviews.
_HIRING = re.compile(
    r"\b(hiring|we['’]?re hiring|now hiring|looking for|seeking|join (our|the) team|"
    r"vacanc(y|ies)|recruit(ing|ment)?|position[s]? (open|available)|role[s]? available|"
    r"we are looking|applications? (are )?open|apply by|job opening|open position|"
    r"part\s*(i{1,3}|[123]|one|two|three)\b[^.\n]{0,30}(assistant|architect)|"
    r"year out|placement|we['’]?re growing)\b", re.I)

# Best-effort role labels, most specific first.
_ROLE_PATTERNS = [
    r"part\s*(?:ii|2|two)\s*(?:architectural\s*)?assistant",
    r"part\s*(?:iii|3|three)\s*architect",
    r"part\s*(?:i|1|one)\s*(?:architectural\s*)?assistant",
    r"architectural\s*(?:assistant|technologist|technician|designer)",
    r"computational\s*designer", r"design\s*technologist", r"bim\s*\w+",
    r"(?:senior|junior|project|landscape|interior)?\s*architect",
    r"(?:interior|product|graphic|urban)\s*designer",
]


def _caption_of(d: dict) -> str:
    cap = d.get("caption")
    if isinstance(cap, dict):
        return (cap.get("text") or "").strip()
    if isinstance(cap, str):
        return cap.strip()
    emc = d.get("edge_media_to_caption")
    if isinstance(emc, dict):
        for e in emc.get("edges", []):
            t = (e.get("node") or {}).get("text")
            if t:
                return t.strip()
    return ""


def _is_post(d: dict) -> bool:
    has_code = "shortcode" in d or "code" in d
    has_cap = any(k in d for k in ("edge_media_to_caption", "caption", "taken_at_timestamp", "taken_at"))
    return has_code and has_cap


def _ts_to_date(d: dict) -> str:
    ts = d.get("taken_at_timestamp") or d.get("taken_at")
    if isinstance(ts, (int, float)) and ts > 0:
        return datetime.fromtimestamp(ts, tz=timezone.utc).date().isoformat()
    return ""


def find_posts(payloads: list) -> list[dict]:
    """Recursively pull posts from captured JSON (list of dicts or raw body strings).
    Handles GraphQL + api/v1 shapes. Deduped by shortcode."""
    out: dict[str, dict] = {}

    def walk(node):
        if isinstance(node, dict):
            if _is_post(node):
                code = node.get("shortcode") or node.get("code") or ""
                cap = _caption_of(node)
                if code and code not in out:
                    owner = (node.get("owner") or node.get("user") or {})
                    out[code] = {
                        "shortcode": code,
                        "url": f"https://www.instagram.com/p/{code}/",
                        "owner": owner.get("username", "") if isinstance(owner, dict) else "",
                        "taken_at": _ts_to_date(node),
                        "caption": cap,
                    }
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    for p in payloads:
        if isinstance(p, str):
            try:
                p = json.loads(p)
            except (ValueError, TypeError):
                continue
        walk(p)
    return list(out.values())


def is_hiring(caption: str) -> bool:
    return bool(_HIRING.search(caption or ""))


def guess_role(caption: str) -> str:
    low = (caption or "").lower()
    for pat in _ROLE_PATTERNS:
        m = re.search(pat, low)
        if m:
            return m.group(0).strip().title()
    first = next((ln.strip() for ln in (caption or "").splitlines() if ln.strip()), "")
    return (first[:60] + "...") if len(first) > 60 else (first or "Open role - see caption")


def post_to_job(post: dict, *, company: str = "") -> dict:
    cap = post.get("caption", "")
    return {
        "company": company or post.get("owner", "") or "Instagram studio",
        "position": guess_role(cap),
        "link": post["url"],
        "source": SOURCE,
        "location": "",            # rarely structured; agent/JD step fills it
        "salary": "",
        "posted": post.get("taken_at", ""),
        "description": cap,
    }


def live_capture(handle: str, *, max_scrolls: int = 6, profile_id: str | None = None) -> list:
    """Open @handle, capture caption-bearing JSON responses while scrolling.
    Early-stops when two consecutive scrolls add no new posts."""
    pid = profile_id or os.environ.get("ADSPOWER_IG_PROFILE_ID")
    bodies: list[str] = []

    def handler(resp):
        try:
            u = resp.url
            if ("graphql" in u or "/api/v1/" in u) and \
               "json" in resp.headers.get("content-type", ""):
                b = resp.text()
                if any(m in b for m in _CAP_MARKERS):
                    bodies.append(b)
        except Exception:
            pass

    with open_browser(profile_id=pid) as page:
        page.context.on("response", handler)
        page.goto(f"https://www.instagram.com/{handle}/", wait_until="domcontentloaded", timeout=60_000)
        page.wait_for_timeout(2500)
        seen = 0
        stale = 0
        for _ in range(max_scrolls):
            page.mouse.wheel(0, 4000)
            page.wait_for_timeout(random.randint(1600, 2400))
            n = len({p["shortcode"] for p in find_posts(bodies)})
            if n <= seen:
                stale += 1
                if stale >= 2:
                    break
            else:
                stale = 0
            seen = n
    return bodies


_SHORTCODE_RE = re.compile(r"/(?:p|reel)/([A-Za-z0-9_-]+)/?")


def extract_shortcodes(html: str) -> list[dict]:
    """Pull post/reel shortcodes from grid HTML (the <a href='/p/<code>/'> links
    that ARE present even though captions are not). Ordered, deduped. Pure/testable."""
    seen, out = set(), []
    for code in _SHORTCODE_RE.findall(html or ""):
        if code not in seen:
            seen.add(code)
            out.append({"shortcode": code, "url": f"https://www.instagram.com/p/{code}/"})
    return out


def live_capture_via_posts(handle: str, *, max_posts: int = 12,
                           profile_id: str | None = None) -> list:
    """More reliable than scrolling the grid (see playbook 2026-06-14 finding #2):
    read post links from the profile's rendered HTML, then visit each post so IG
    fetches its caption via api/v1, which we capture. Needs a WARMED account."""
    pid = profile_id or os.environ.get("ADSPOWER_IG_PROFILE_ID")
    bodies: list[str] = []

    def handler(resp):
        try:
            u = resp.url
            if ("graphql" in u or "/api/v1/" in u) and \
               "json" in resp.headers.get("content-type", ""):
                b = resp.text()
                if any(m in b for m in _CAP_MARKERS):
                    bodies.append(b)
        except Exception:
            pass

    with open_browser(profile_id=pid) as page:
        page.context.on("response", handler)
        page.goto(f"https://www.instagram.com/{handle}/", wait_until="domcontentloaded", timeout=60_000)
        page.wait_for_timeout(3000)
        codes = extract_shortcodes(page.content())[:max_posts]
        if not codes:
            print(f"      (no post links in @{handle}'s grid HTML — account likely cold/"
                  f"restricted; warm it up. See playbook.)", file=sys.stderr)
        for c in codes:
            try:
                page.goto(c["url"], wait_until="domcontentloaded", timeout=60_000)
                page.wait_for_timeout(random.randint(1500, 2600))
            except Exception:
                pass
    return bodies


def _load_handles(cfg: Path) -> list[dict]:
    import yaml
    data = yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}
    accts = data.get("instagram_accounts") or []
    out = []
    for a in accts:
        if isinstance(a, str):
            out.append({"handle": a, "company": ""})
        elif isinstance(a, dict):
            out.append({"handle": a.get("handle", ""), "company": a.get("company", "")})
    return [a for a in out if a["handle"]]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--handle", help="single IG handle (no @)")
    ap.add_argument("--company", default="", help="studio name for --handle (else uses owner)")
    ap.add_argument("--config", action="store_true", help="scrape all config/search.yaml instagram_accounts")
    ap.add_argument("--since", help="YYYY-MM-DD; drop posts older than this")
    ap.add_argument("--mode", choices=["posts", "scroll"], default="posts",
                    help="posts = read grid links then visit each post (more reliable); "
                         "scroll = lazy-load the grid (original)")
    ap.add_argument("--max-posts", type=int, default=12, help="posts mode: posts per handle")
    ap.add_argument("--max-scrolls", type=int, default=6)
    ap.add_argument("--max-handles", type=int, default=15, help="rate-limit: cap handles per run")
    ap.add_argument("--all-posts", action="store_true", help="emit all posts, not just hiring ones")
    ap.add_argument("--json-file", type=Path, help="offline: parse a captured JSON body/list instead of fetching")
    ap.add_argument("--output", type=Path)
    args = ap.parse_args()

    since = None
    if args.since:
        try:
            since = datetime.strptime(args.since, "%Y-%m-%d").date()
        except ValueError:
            print(f"  error: bad --since {args.since!r} (want YYYY-MM-DD)", file=sys.stderr)
            return 2

    # Offline parser test.
    if args.json_file:
        raw = json.loads(args.json_file.read_text(encoding="utf-8"))
        posts = find_posts(raw if isinstance(raw, list) else [raw])
        jobs = [post_to_job(p, company=args.company) for p in posts
                if (args.all_posts or is_hiring(p["caption"]))]
        print(f"  Instagram (offline): {len(posts)} post(s) -> {len(jobs)} hiring stub(s)")
        print(json.dumps(jobs[:5], indent=2))
        return 0

    if args.config:
        if not _DEFAULT_CONFIG.exists():
            print(f"  error: {_DEFAULT_CONFIG} not found — "
                  f"cp config/search.sample.yaml config/search.yaml", file=sys.stderr)
            return 2
        targets = _load_handles(_DEFAULT_CONFIG)[: args.max_handles]
    elif args.handle:
        targets = [{"handle": args.handle.lstrip("@"), "company": args.company}]
    else:
        print("  error: pass --handle or --config", file=sys.stderr)
        return 2

    all_jobs: list[dict] = []
    for i, t in enumerate(targets, 1):
        handle = t["handle"]
        try:
            if args.mode == "posts":
                bodies = live_capture_via_posts(handle, max_posts=args.max_posts)
            else:
                bodies = live_capture(handle, max_scrolls=args.max_scrolls)
            posts = find_posts(bodies)
            # IG also loads suggested/feed/ad posts on a profile page; keep only the
            # target's own posts (owner == handle, or owner missing on timeline nodes).
            posts = [p for p in posts
                     if not p["owner"] or p["owner"].lower() == handle.lower()]
            if not posts:
                print(f"      (no own-timeline posts captured for @{handle} — IG may not have "
                      f"lazy-loaded the grid; see instagram-scraping-playbook.md re-debug recipe)",
                      file=sys.stderr)
            if since:
                posts = [p for p in posts if (p["taken_at"] and p["taken_at"] >= since.isoformat()) or not p["taken_at"]]
            jobs = [post_to_job(p, company=t["company"]) for p in posts
                    if (args.all_posts or is_hiring(p["caption"]))]
            all_jobs.extend(jobs)
            print(f"  [{i}/{len(targets)}] @{handle}: {len(posts)} post(s) -> {len(jobs)} hiring", flush=True)
        except Exception as e:
            print(f"  [{i}/{len(targets)}] @{handle}: FAILED {e}", file=sys.stderr, flush=True)
        if i < len(targets):
            polite_delay(8, 18)  # IG is ToS-sensitive: pace handles generously

    # dedup by link
    seen, deduped = set(), []
    for j in all_jobs:
        if j["link"] not in seen:
            seen.add(j["link"])
            deduped.append(j)
    print(f"\n  Instagram: {len(deduped)} hiring stub(s)" + (f" since {since}" if since else ""), flush=True)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps({"jobs": deduped}, indent=2), encoding="utf-8")
    else:
        print(json.dumps(deduped[:5], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
