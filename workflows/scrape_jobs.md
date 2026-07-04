# Workflow: scrape_jobs

## Objective
Search the configured job boards for roles matching `config/search.yaml`, through
the AdsPower anti-detect browser + residential proxy, and produce a deduped list
of job stubs (and, on demand, full job descriptions) for downstream matching.

## When to use
- "Find jobs", "scrape LinkedIn/Indeed for X roles", "what's open for Part II /
  Data Scientist in London".

## Do NOT use for
- Deciding which jobs fit (that's `match_and_score` + agent judgment).
- Submitting anything. This workflow only reads listings.

## Tools
| Tool | Role | Status |
|---|---|---|
| `tools/scraping/linkedin_search.py` | LinkedIn guest job search → stubs | Built |
| `tools/scraping/indeed_search.py` | Indeed search → stubs | Built |
| `tools/scraping/dezeen_search.py` | Dezeen Jobs (dezeenjobs.com) location feed → stubs | Built |
| `tools/scraping/job_scrape_listing.py` | One listing URL → full JD JSON | Built |
| `tools/scraping/preflight_check.py` | Gate: AdsPower + .env + profile (+ LinkedIn session) | Built |
| `tools/scraping/create_profile.py` | One-time: create/update the AdsPower profile + proxy | Built |
| `tools/_browser.py` | AdsPower CDP + Playwright (shared) | Built |

Each search adapter shares one output shape (`tools/_schemas/job.json`), so adding
a board later = a new `<board>_search.py`, nothing else changes.

## Required inputs
| Input | Source | Notes |
|---|---|---|
| search criteria | `config/search.yaml` | queries × locations, filters, pages |
| AdsPower running | desktop app + `.env` | `ADSPOWER_JOBAPP_PROFILE_ID` set, proxy attached, logged into LinkedIn |

## Browser driver — proxy (default) vs AdsPower (backup)
`tools/_browser.py` has three selectable drivers, set by `JOBAPP_BROWSER_DRIVER`
in `.env` (`proxy` | `adspower` | `direct`):

- **`proxy` (current default)** — launches a local Playwright/patchright Chromium
  bound to the residential proxy in `JOBAPP_PROXY` (`host:port:user:pass`). This is
  the **AdsPower-free** live-scrape path; no logged-in session (guest search only,
  not the apply flow). Env knobs (all optional):
  - `JOBAPP_UNDETECTED=1` *(default on)* — use `patchright` to clear Cloudflare
    managed challenges (see the Cloudflare section below). Falls back to stock
    playwright if patchright isn't installed.
  - `JOBAPP_BLOCK_ASSETS=1` *(default on)* — abort image/media/font requests; cuts
    residential-proxy bandwidth (the metered cost) ~70%. Safe: JDs are HTML.
  - `JOBAPP_HEADFUL=1` — run headful (rarely needed now; does NOT by itself beat a
    managed challenge — patchright is what does).
  - `JOBAPP_BROWSER_PROFILE_DIR=<path>` — opt-in persistent profile. OFF by default
    because an unsolved-challenge profile accrues a flagged fingerprint; only point
    it at a dir to reuse a `cf_clearance` you solved manually on this same proxy IP.
- **`adspower` (backup)** — the original AdsPower CDP path (logged-in profile +
  proxy). **DEAD on a free AdsPower plan**: as of 2026-07, AdsPower's Local API
  (`browser/start`, `user/list`) returns *"This feature is only available in paid
  subscriptions"* — the `local-api-mcp-typescript` MCP hits the same paywall, and
  an API key can't override it (it's the account tier, not the key). The CLI /
  headless build uses the same Local API, so it's gated too. To restore: put the
  profile on a **paid** AdsPower account, set `JOBAPP_BROWSER_DRIVER=adspower`,
  refresh `ADSPOWER_API_KEY` + `ADSPOWER_JOBAPP_PROFILE_ID`.
- **`direct`** — plain headless Chromium, no proxy. Offline `--html-file` parser
  testing only; datacenter IP is blocked by the live boards.

## Pre-flight (live runs) — run the gate, don't eyeball it
Step 0 of any live run. The gate is **driver-aware** (prints the active driver)
and exits non-zero until the environment is actually ready:
```bash
python tools/scraping/preflight_check.py          # core gate
python tools/scraping/preflight_check.py --live   # + live browser probe (heavier)
```
- **proxy driver**: verifies (1) `JOBAPP_PROXY` parses, (2) Playwright importable,
  and (with `--live`) launches Chromium on the proxy to confirm the **egress IP +
  country** (via ipinfo.io) and that LinkedIn guest search isn't hard-walled.
  A healthy live run shows e.g. `egress 81.161.52.115 (GB) via BT` + `guest search
  rendered`.
- **adspower driver**: verifies Local API reachable, `.env` creds, profile
  resolves, and (with `--live`) the LinkedIn session.

Sheets config is reported warn-only (tracker phase, not scraping). Do NOT proceed
to the searches until this prints `READY`. (`--check-linkedin` is kept as an alias
for `--live`.)

## Steps
1. **Search each board** for each `searches` entry, writing stubs to `.tmp/`:
   ```bash
   python tools/scraping/linkedin_search.py --query "Computational Designer" \
       --location "London, United Kingdom" --pages 2 --output .tmp/li_compdes.json
   python tools/scraping/indeed_search.py --query "Data Scientist" \
       --location "London" --pages 2 --output .tmp/in_ds.json
   ```
   Use `polite_delay()` between fetches (built into the tools). Keep volume low.

   **Dezeen Jobs is different — location-driven, not query-driven, and behind
   Cloudflare.** It lists all architecture/design roles for a location, so run it
   once per location with a date cutoff instead of per query:
   ```bash
   python tools/scraping/dezeen_search.py --location london \
       --since 2026-06-01 --pages 6 --output .tmp/dezeen_london.json
   ```
   `--since` (always the 1st of the current month — earlier postings already
   reviewed) makes it page until it crosses the cutoff, then stop. It MUST go
   through AdsPower: a plain fetch returns 403 (`cf-mitigated: challenge`,
   "Just a moment"). The real-browser profile runs the challenge JS and clears it;
   `dezeen_search.py` aborts with a clear message if the challenge survives.
2. **Combine + filter**: merge the per-search JSONs, apply `config/search.yaml`
   `filters` (exclude_title, location_allow, max_age_days), dedup by link →
   `.tmp/jobs_raw.json`.
   **`keep_title_override` (Part II rescue)**: a seniority word in `exclude_title`
   (notably `lead `) was silently dropping legitimate Part II / junior roles like
   "Part 2 project lead or recently qualified architect" (Jan Kattein, 2026-06-25).
   `keep_title_override` is an allowlist (`part 2`, `part ii`, `architectural
   assistant`, `recently qualified`, `graduate`, `junior`) that KEEPS such a title
   even when it also hits `exclude_title`. It lifts the title drop ONLY — location
   and age still apply, so it can't admit non-London/stale roles. Keep the override
   terms unambiguously junior so a genuine "Senior …" post is never rescued.
   `combine_jobs.py` prints a "Part II rescued from title block: N" line (no silent
   behaviour); regression tests in `tests/scraping/test_combine.py`.
3. **Fetch full JDs** for the shortlist only (not every stub — saves volume):
   ```bash
   python tools/scraping/job_scrape_listing.py --url "<listing-url>" \
       --output .tmp/jd_<slug>.json
   ```
4. **Cross-reference against the tracker — ALWAYS, before presenting anything.**
   Standing rule: never show or upsert a scraped batch without first filtering
   out what the user has already applied to / already has logged. Link-dedup
   is not enough (a firm applied to via LinkedIn won't share a link with the same
   firm on Dezeen), so this matches by normalised COMPANY too:
   ```bash
   python tools/tracker/cross_reference.py --input .tmp/jobs_raw.json \
       --output .tmp/jobs_new.json
   ```
   It buckets each job as already-applied / closed / in-tracker / new and writes
   only the genuinely new ones to --output. Caveat: company match can't resolve
   ACRONYMS (e.g. RSHP vs "Rogers Stirk Harbour") — spot-check marquee names by
   full name before trusting "new". Present/score from the `new` bucket only.
5. Hand off: `match_and_score` consumes the JDs; `track_application` records the
   finds as `New` in the tracker.

## Offline testing (no network / no AdsPower)
Every parser accepts cached HTML so selectors can be fixed without hitting the
boards:
```bash
python tools/scraping/linkedin_search.py --html-file tests/scraping/fixtures/linkedin_search.html
```

## One-time profile setup
Create the proxy-backed AdsPower profile with `create_profile.py` (reads the
proxy from `.env` as `JOBAPP_PROXY=host:port:user:pass`, never the CLI):
```bash
python tools/scraping/create_profile.py --dry-run   # confirm masked payload
python tools/scraping/create_profile.py             # create + write profile id to .env
python tools/scraping/create_profile.py --update <user_id>   # fix an existing profile
```
**Gotcha (learned 2026-06-12):** AdsPower randomises the fingerprint on create. If
the OS/UA isn't pinned it can land on **mobile/iOS**, which serves a different DOM
and breaks the desktop parsers. The tool now pins a macOS desktop UA +
1440×900; if you ever see a mobile layout, re-run with `--update`.

## Cloudflare on Indeed JD pages — root cause + fix (RESOLVED 2026-07-03)
Indeed *search* scrapes fine, but per-listing **detail** pages throw a Cloudflare
"Additional Verification Required" managed challenge. Root cause (proven by
A/B/C testing, not guessed):
- **It's CDP automation detection, not headless-ness.** Headful (`JOBAPP_HEADFUL=1`)
  did NOT clear it — vanilla Playwright leaks the `Runtime.enable` CDP call that
  Cloudflare fingerprints. This is exactly what AdsPower's patched kernel hid.
- **A persistent profile made it WORSE.** After repeated failed challenges the
  profile accrues a flagged fingerprint and gets *harder*-challenged than a fresh
  ephemeral context — so persistence is now opt-in/off by default.
- **Over-injected JS stealth is itself a tell** (a `navigator.webdriver`-undefined
  getter, a non-native WebGL override, a Mac-UA browser claiming an Intel GPU).

**Fix: `patchright`** (undetected Playwright fork) via `JOBAPP_UNDETECTED=1`
(now the default; falls back to stock playwright if not installed —
`pip install patchright && patchright install chromium`). It hides the CDP tells,
so the challenge returns "Verification successful…" and issues `cf_clearance`;
`goto_resilient()` then polls + does one reload to load the real page. Verified:
BCG/Barclays/etc. Indeed JDs that returned a 354-char interstitial now return the
full JD. `job_scrape_listing.py` still marks any *un*-cleared page `_jd_blocked`
(empty description) so a stray interstitial never pollutes YAKE keywords.

## Pagination — page the full depth, not a strided sample (fixed 2026-07-03)
Both search adapters used to advance the `start` offset by a fixed stride (LinkedIn
+25, Indeed +10) for `--pages` iterations. The guest endpoints return ~10–15 cards
per call, so a +25 stride SKIPPED results (LinkedIn fetched jobs 0–9 then 25–34,
missing 10–24) and 2 iterations capped each query at ~16–20. That buried real fits
(EY, Dentons "Applied AI Engineer" ranked past the top 20). Fixed: advance `start`
by the actual batch size and page until a target (`pages × ~25` LinkedIn / `× ~15`
Indeed) or an empty/all-duplicate page, capped at 40 requests. Verified: LinkedIn
"AI Engineer" London went 20 → **59** unique.

**Coverage vs volume:** deeper paging × the broadened `search.yaml` (13 queries incl.
`Applied AI Engineer`, `Machine Learning Engineer`, `Data Scientist`, `AI Consultant`)
means a full run now pulls **~3× more** per query across more queries — much better
coverage, but longer wall-clock + more residential-proxy bandwidth. Trim `--pages`
or the query list for a quick pass; use the full set for a thorough sweep.

## Recovery
- **Empty results / CAPTCHA / login wall** → the board changed its DOM or the
  proxy/profile got flagged. Capture the live HTML (`--save-html`), inspect, and
  update the parser's selector ladder. Don't increase volume to compensate.
  On the proxy driver a managed challenge often just needs `JOBAPP_HEADFUL=1`.
- **Selectors drifted** → boards rev their class names often. Fix against a fresh
  `--save-html` capture; add it as a fixture + test.
- **AdsPower unreachable** → desktop app closed or Local API off (see `_browser.py`
  error text). Open the app, enable Local API.

## What this does NOT do
No fit scoring, no application, no writing to the tracker. It scrapes and parses,
nothing more — judgment stays with the agent in later workflows.

## Status (2026-06-12)
**Selectors verified live** against the JobApp-LinkedIn AdsPower profile (MPP UK
residential proxy). First full run: 5 searches × 2 boards × 2 pages → 194 stubs →
**122 unique** jobs after filter+dedup in `.tmp/jobs_raw.json`. Indeed had dropped
`h2.jobTitle` (every title came back empty → 0 parsed); fixed by reading the job
link's `span[title]`. Live fixtures captured (`tests/scraping/fixtures/*_live.html`)
with regression tests in `tests/scraping/test_parsers.py` (5 passing). Step 2
combine/filter/dedup is now a real tool (`combine_jobs.py`), not ad-hoc.
Pre-flight is a gate (`preflight_check.py`); profile setup is `create_profile.py`.
