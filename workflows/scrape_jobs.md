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

## Pre-flight (live runs) — run the gate, don't eyeball it
Step 0 of any live run. Replaces the old manual checklist with a deterministic
tool that exits non-zero until the environment is actually ready:
```bash
python tools/scraping/preflight_check.py                  # core gate
python tools/scraping/preflight_check.py --check-linkedin # + live session probe (heavier)
```
It verifies: (1) AdsPower Local API reachable, (2) `.env` has `ADSPOWER_API_KEY`
+ `ADSPOWER_JOBAPP_PROFILE_ID`, (3) the profile id resolves in AdsPower, and
(with `--check-linkedin`) that the profile is still logged into LinkedIn. Sheets
config is reported warn-only (tracker phase, not scraping). Do NOT proceed to the
searches until this prints `READY`.

Without the AdsPower creds the tools fall back to direct headless Chromium — fine
for offline `--html-file` parser testing, NOT for live LinkedIn/Indeed (they block
datacenter IPs), which is exactly what the gate stops you from doing blind.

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

## Recovery
- **Empty results / CAPTCHA / login wall** → the board changed its DOM or the
  proxy/profile got flagged. Capture the live HTML (`--save-html`), inspect, and
  update the parser's selector ladder. Don't increase volume to compensate.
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
