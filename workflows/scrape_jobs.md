# Workflow: scrape_jobs

## Objective
Search the configured job sources for roles matching `config/search.yaml`, and produce
a deduped list of job stubs (and, on demand, full job descriptions) for downstream
matching. There are TWO classes of source, and a complete sweep uses both:

1. **Aggregators** (LinkedIn, Indeed, Dezeen) — scraped through a real browser on a
   residential proxy, because they actively block automation.
2. **Company ATS boards** (Workable, Ashby, Greenhouse, Lever, SmartRecruiters, Gem) —
   public JSON APIs, no browser and no proxy. Added 2026-07-30 (see below).

**Why class 2 exists (do not skip it).** The pipeline was aggregator-only until an
audit of seven roles the user found themselves: FOUR of them (including both
AECOM AI roles) appeared NOWHERE in 2,960 scraped stubs, because they live only on
company ATS boards. Two of those four were the best-fitting roles in the batch. An
aggregator-only sweep systematically misses ATS-hosted startups and scale-ups, which
is exactly the user's best-converting segment.

**And class 2 has its own blind spot: it can only re-check slugs someone typed in
by hand.** Only Workable has a global search; Ashby, Greenhouse, Lever,
SmartRecruiters and Gem are per-company, so a firm nobody has met is invisible no matter
how well it matches. On 2026-09-12 the user found four roles the 2026-09-08 sweep
never saw. The dropped audit held none of them, so nothing filtered them out; they
never entered the pipeline. Two sat on one Ashby board and one on another, and
**the tracker already held links to both boards**: it carried 14 distinct Ashby
slugs while the config watched 3. The slugs were not missing, they were
unharvested. Run `harvest_ats_boards.py` FIRST, every sweep, so a company met once
becomes a board watched permanently.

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
| `tools/scraping/ats_search.py` | **Company ATS boards → stubs WITH full JDs.** Workable (global search), Ashby / Greenhouse / Lever / SmartRecruiters / Gem (per-company). Public APIs: no browser, no proxy. | Built |
| `config/ats_boards.yaml` | Workable query list + per-platform company slugs | Built |
| `tools/scraping/harvest_ats_boards.py` | **Mine ATS board slugs out of links the pipeline has already seen** (tracker links, plus any scraped-jobs JSON) and add the live ones to `config/ats_boards.yaml`. Dry-run by default; every candidate is probed before it is written. Run it BEFORE `ats_search.py` on every sweep. | Built |
| `tools/scraping/consider_search.py` | VC-portfolio boards (a16z, Battery) → stubs | Built |
| `tools/scraping/instagram_search.py` | Open-call captions from Instagram (see `instagram-scraping-playbook.md`) | Built |
| `tools/scraping/combine_jobs.py` | Merge every source → dedup, filter, `--dropped-output` audit | Built |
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
  - `JOBAPP_HEADFUL=1`: run headful. On 2026-07-03 this did NOT clear Indeed's
    challenge on its own (patchright was what did, see below). But it isn't
    universally inert: on 2026-09-08, `JOBAPP_HEADFUL=1` cleared Dezeen's Cloudflare
    managed challenge on a run where headless + patchright alone could not. Board-
    and day-dependent, so if patchright alone stalls, try headful before assuming the
    board is unreachable.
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
       --location "London" --pages 2 --max-age-days 7 --output .tmp/in_ds.json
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

   **When the proxy is down, run Dezeen from the home network (measured 2026-11-12).**
   The residential proxy started answering `407 Proxy Authentication Required`, which
   Playwright reports only as `net::ERR_HTTP_RESPONSE_CODE_FAILURE` on every site.
   That error looks like a board blocking you, so check the proxy first:
   `preflight_check.py --live` prints BLOCKED on the ipinfo probe when the proxy is
   at fault. `JOBAPP_BROWSER_DRIVER=direct JOBAPP_UNDETECTED=1 JOBAPP_HEADFUL=1`
   on the user's own machine (a residential IP, not a datacenter one) cleared
   Dezeen's challenge and fetched the listing and 7 JDs with no blocks. Same-day
   LinkedIn JD fetches that failed with that error were the proxy, not a LinkedIn
   rate limit.

   **AEC Tech Jobs (aectechjobs.com, added 2026-11-12) is a recency monitor, not a
   search.** It lists roles at AEC / construction-technology software firms, the
   small product companies an AEC-tech adviser recommended over practices, which
   LinkedIn sweeps mostly miss. Run it once per sweep:
   ```bash
   python tools/scraping/aectechjobs_search.py --output .tmp/aectj.json
   ```
   It applies the Europe region filter and returns what an anonymous visitor sees:
   the **13 most recent** of that region's matches (135 on the day it was built),
   with no pagination. Measured limits: scrolling loads nothing more, the keyword
   box does not apply from automation, and the Country dropdown stays empty, so do
   not spend time re-trying those. Coverage comes from cadence: run it every sweep
   and each new European posting is caught while it is among the newest 13. London
   filtering happens in `combine_jobs.py`; Europe-remote roles (the adviser's other
   suggestion) are dropped there by the London-only `location_allow`, so read the
   raw file by eye if EU-remote is in scope. Each stub carries a `role_type`
   (Software, Product, Customer Success...) from the card. It exits 1 on zero cards,
   which means the page did not render, never "no jobs".

**Present the shortlist WITH each row's tracker history, never without it.**
`cross_reference.py` annotates every `same_company_new_role` row with `_tracker`:
the prior role, its status and the date. That annotation now survives `--output`
and `score_match.py`, so it reaches the shortlist. Read it before presenting. On
2026-09-12 four roles went in front of the user with no hint that three of those
companies had already rejected him and he had applied to the fourth; the history
was sitting in the buckets file, and `--output` was deleting it on the way past.
A fit score with no history attached is half the decision.

1b. **Sweep the company ATS boards** (cheap — run this EVERY sweep, and run it FIRST
   if you are short on time, because it costs no proxy bandwidth and returns JDs):
   ```bash
   python tools/scraping/ats_search.py --all-boards --max-age-days 14 \
       --output .tmp/ats_all.json
   ```
   Or one platform at a time:
   ```bash
   python tools/scraping/ats_search.py --platform workable \
       --query "AI Engineer" --location London --pages 2 --output .tmp/ats_wk.json
   python tools/scraping/ats_search.py --platform ashby --company calder \
       --output .tmp/ats_ashby.json
   ```
   Two things make this path different from the aggregators:
   - **No browser, no proxy, no Cloudflare.** Plain HTTPS + JSON. Nothing to challenge,
     no metered residential bandwidth, and it does not break when a DOM changes.
   - **JDs come back INLINE** (Workable / Ashby / Greenhouse / Lever / Gem), so results
     are scorable with NO second fetch — the expensive, block-prone `job_scrape_listing`
     step is skipped entirely. Verified live: 31/31 shortlisted roles scored with real
     JDs and zero extra fetches. **Exception: SmartRecruiters'** list endpoint returns
     no description, so those still need a per-posting fetch before scoring.

   **Gem is the one platform here that is not a REST GET** (added 2026-09-15). It is
   GraphQL over POST at `jobs.gem.com/api/public/graphql`, and there is no JSON
   endpoint to guess at: the board page is an SPA whose HTML is a 4KB shell, and the
   two public operations had to be read out of the board's own client bundle. Three
   consequences worth knowing before touching it:
   - **A JD is a second call per posting.** `JobBoardList` returns every posting with
     no description; `ExternalJobPosting` returns one posting with `descriptionHtml`,
     the first-published timestamp and `requisitionId`. So `fetch_board` takes
     `with_jd`: a sweep wants the descriptions, and `harvest_ats_boards.py` probes with
     `with_jd=False`, because a board resolving is one boolean and paying a request per
     posting to learn it is waste. Capped at `GEM_MAX_JD` postings per board.
   - **An unknown slug answers HTTP 200** with a null `jobBoardExternal`, so liveness
     is that null and never the status code. GraphQL also reports real errors in the
     body under 200, which is why `_post_json` fails the call on an `errors` key.
   - **The company display name is not the slug.** The API says `BoardCo` for a board
     served at `/boardco`, and the link must be built from the slug; the display name
     produced a URL that would not have deduped against the tracker row.
   Gem is also the only adapter whose API states `employmentType` outright, so a
   part-time or internship posting arrives as a fact instead of being inferred from
   the advert's prose downstream (see memory `full-time-only`).

   **Coverage is only as good as the slug list.** Only Workable has a GLOBAL search;
   Ashby/Greenhouse/Lever/SmartRecruiters/Gem are per-company, so they find nothing for a
   company not in `config/ats_boards.yaml`. Whenever a company turns up that uses one
   of these platforms, add its slug (the path segment of its board URL) — that converts
   a one-off find into a permanently monitored board. A wrong slug just 404s, is
   reported, and is skipped, so guessing costs nothing.
2. **Combine + filter**: merge the per-search JSONs (aggregator stubs AND
   `.tmp/ats_*.json` from step 1b — they share one schema, so they merge directly),
   apply `config/search.yaml` `filters` (exclude_title, location_allow, max_age_days),
   dedup by link → `.tmp/jobs_raw.json`.
   ```bash
   python tools/scraping/combine_jobs.py --inputs .tmp/li_ai_engineer.json ... \
       .tmp/ats_all.json --dropped-output .tmp/dropped_audit.json \
       --output .tmp/jobs_raw.json
   ```
   **NEVER pass a bare `.tmp/li_*.json` glob.** `.tmp/` accumulates files across
   sessions, so a glob silently merges STALE scrapes from previous runs into today's
   result (hit 2026-07-30: a glob pulled ~80 old files and inflated a 326-stub run to
   2,205). List today's files explicitly, and in bash use an ARRAY (`"${FILES[@]}"`) —
   an unquoted string variable arrives at argparse as one path.
   - `--max-age-days N` overrides `filters.max_age_days` for a one-off window without
     editing the checked-in config. It prints which window it used.

   ⚠️ **Do not tighten the age window without a reason you can state.** This example
   said `--max-age-days 14` for months, against a config of 30, and the habit stuck.
   On 2026-09-02 that override deleted **171 roles the configured policy would have
   kept**, among them Mace's *Applied AI Developer* (which the user found themselves two
   days later and which tailored into a real application), Ashby's *Design Engineer*
   and Luma's *Creative Technologist*. The run printed `age:286` and looked healthy;
   nothing distinguished a stale posting from an in-policy one. `combine_jobs.py` now
   **refuses** (exit 3) when the CLI window is tighter than the config's, naming how
   many in-policy roles the tightening would delete, and needs `--tighten-age` to
   proceed. Guarded by `tests/scraping/test_combine.py`.

   **Board `posted` dates are not reliable, which is why the window must be generous.**
   LinkedIn reported the Mace role as posted 2026-08-14; Mace's own careers page says
   2026-08-25. An eleven-day error means an age filter tuned tightly is throwing away
   fresh roles on bad data. Treat `max_age_days` as a coarse anti-archive guard, not
   a freshness signal.
   - `--since <previous merged json>` turns on daily-delta mode: after the normal
     merge, rows whose `link` was absent from that previous file are "new". They're
     written to `--new-output` (default: `--output` with a `_new` suffix, e.g.
     `jobs_raw.json` → `jobs_raw_new.json`) and printed as a one-screen digest
     (title, company, posted date, salary if present, link) with a count, e.g.:
     ```bash
     python tools/scraping/combine_jobs.py --inputs .tmp/ats_all.json .tmp/dezeen_london.json \
         --output .tmp/jobs_raw.json --since .tmp/jobs_raw_prev.json
     ```
     Point `--since` at yesterday's `--output` (keep a dated or `_prev` copy around
     between sweeps; this tool doesn't manage that rotation). Without `--since`
     nothing changes: same output, same exit code, no digest. `--since` on a link-only
     diff over the merged, filtered output, not a tracker cross-reference; it does not
     know about applied/closed history, so step 4 (cross-reference) still runs on
     whichever file (full merge or the `_new` delta) you hand it next.
   - `--dropped-output` writes every filtered-out job annotated with `_dropped_by`
     (title/location/age). **Audit it.** Counts alone hide FALSE drops: this is how the
     `location_allow: ["london"]` bug surfaced, which was silently binning genuinely
     London roles whose location string never says "London" ("Camden", "Bromley BR1",
     "Putney", "Shepherd's Bush") — 13 of 45 location drops, ~29%. `location_allow`
     now lists the 32 boroughs + common districts.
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
3. **Fetch a JD for EVERY stub that survived the filters**, not for a shortlist.
   The pre-rank decides the ORDER, never the membership: it has four possible
   values over a title, and on 2026-09-12 it left 290 of 368 survivors unread
   (see "Why the pre-rank may not pick the shortlist" in `match_and_score.md`).
   ```bash
   python tools/matching/score_match.py --input .tmp/jobs_raw.json --output .tmp/prerank.json
   python tools/scraping/job_scrape_listing.py --input .tmp/prerank.json \
       --max-fetch 150 --output .tmp/jobs_jd.json
   ```
   Stubs that came from step 1b already carry their JD (Workable/Ashby/Greenhouse/
   Lever/Gem), and `job_scrape_listing` now skips them itself instead of relying on
   you to filter them out first: re-fetching one through the browser re-exposes it
   to Cloudflare for no gain. SmartRecruiters is the exception and does need a
   fetch. Anything past `--max-fetch` is returned flagged `_jd_unfetched` and
   named in the output; a single advert still fetches with `--url`.
4. **Cross-reference against the tracker — ALWAYS, before presenting anything.**
   Standing rule: never show or upsert a scraped batch without first filtering
   out what the user has already applied to / already has logged. Link-dedup
   is not enough (a firm applied to via LinkedIn won't share a link with the same
   firm on Dezeen), so this matches by normalised COMPANY too:
   ```bash
   python tools/tracker/cross_reference.py --input .tmp/jobs_raw.json \
       --output .tmp/jobs_new.json
   ```
   It buckets each job as already-applied / closed / in-tracker / **same-company-new-
   role** / new, and writes the genuinely-new ones (including same-company-new-role)
   to --output.
   - **`same_company_new_role` (added 2026-07-30)**: a COMPANY-only match says nothing
     about the ROLE. Distyl's live "AI Engineer" was binned as closed purely because an
     "AI Strategist" application there had been rejected — a real miss, of a real fit.
     The tool now compares titles and keeps a different role, annotated with the prior
     history. Recovered +45 roles across one sweep. Read the history before applying:
     a firm that has rejected them once may still be worth a different role, but it is a
     judgement call, not an automatic yes.
   - Caveat: company match can't resolve ACRONYMS (e.g. RSHP vs "Rogers Stirk Harbour")
     — spot-check marquee names by full name before trusting "new".
   - **No silent caps when presenting.** Score/present from the new buckets, and if you
     show a top-N, SAY it is a top-N. Goodlord (a genuinely strong fit) was lost once by
     presenting "top 18" of 281 without saying so — it ranked #81 on the title-only
     pre-rank and scored 60 on the real JD. That role is now fetched by step 3 rather
     than relying on the presenter to notice it, and `score_match --require-jd` refuses
     a set that still contains title-only rows.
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

## Indeed now needs the OWN driver, headful (2026-08-08) — READ BEFORE SCRAPING IT

Indeed escalated: the challenge that used to hit only *detail* pages now hits
**search** pages, and even `uk.indeed.com` itself. The residential-proxy path is
dead for this board — it returns a 39k `Just a moment...` / `Blocked - Indeed.com`
interstitial whose Turnstile widget never even renders an iframe, so there is
nothing to click or wait out. Measured matrix, patchright active throughout:

| | headless | headful |
|---|---|---|
| **proxy** | blocked | blocked |
| **own** (home IP, real Chrome) | `Blocked - Indeed.com` | **CLEARED, 1.4 MB, job cards** |

`indeed_search.py` now **pins itself** to `own` + headful (like the apply tools
pin theirs), leaving the global `JOBAPP_BROWSER_DRIVER` untouched for LinkedIn and
Dezeen. Nothing to remember; just run it. Override with `JOBAPP_INDEED_DRIVER` /
`JOBAPP_INDEED_HEADFUL=0` when Indeed's posture changes again.

**Two costs, and tell the user before a big sweep:** it uses the HOME IP, not the
proxy, and a visible Chrome window opens for every fetch.

### Indeed is TWO walls, and only one of them was known (2026-09-15)

The section above is about the SEARCH wall. There is a second one, on JOB pages,
and it went undetected for weeks because it does not look like a block:

| | what it serves | detected before today |
|---|---|---|
| **search** pages | Cloudflare `Just a moment` / `Additional Verification` | yes, loudly, exit 1 |
| **job** pages (`/viewjob?jk=…`) | Indeed's own `Ready to take the next step? Create an account or sign in.` | **no** |

The sign-in wall returns HTTP 200 with real HTML, so `cleared` was True and the
extractor did its job on the wall: a 590-character "JD" whose title was *"Ready to
take the next step?"*, written out as if it were the advert. Same shape as the
2026-08-08 silent zero, wearing a different wall. Those three phrases are now in
`_CHALLENGE_MARKERS`, so it is caught everywhere a challenge is.

**The account stays out of it, deliberately.** Reaching a job page needs an
authenticated session. That would put the user's own Indeed account behind
automation its terms forbid, and that account carries live applications and
employer messages, so the realistic penalty (suspension) costs something real.
The 2026-08-09 measurement says it probably would not even work: detail pages
rate-limited after roughly ONE request per session, and a login does not
obviously lift that. So `job_scrape_listing.py` REFUSES an Indeed job URL with
`EXIT_REFUSED` and prints the manual route, and a batch skips them without
spending a fetch:

```bash
# refused, with the exact commands to do it by hand:
python tools/scraping/job_scrape_listing.py --url "https://uk.indeed.com/viewjob?jk=…"
# after saving the page from your own signed-in browser:
python tools/scraping/job_scrape_listing.py --html-file .tmp/indeed_<jk>.html \
    --url "https://uk.indeed.com/viewjob?jk=…" --output .tmp/indeed_jd.json
```

**What replaces the job page: Indeed's own results JSON.** The SERP carries
`window.mosaic.providerData["mosaic-provider-jobcards"]`, and
`parse_provider_data` reads it in preference to the rendered cards. It carries
three things the DOM does not, each of which had cost something:

- **`snippet`**, ~160 characters of the advert. This is the only description
  obtainable for the board without an account. It is scored as a SNIPPET and
  never as a JD: it counts toward the pre-rank, `has_jd` stays false, and
  `--require-jd` still refuses the row (see `match_and_score.md`).
- **`pubDate`**, an exact epoch. The card DOM has no date at all, which is the
  2026-07-30 finding that forced `fromage=N`, and the relative text tops out at
  "30+ days ago".
- **`jobTypes`**, stated outright. He applies for full-time roles only, and
  inferring that from advert prose downstream has misread it before.

The card parser remains as a fallback, so a layout that drops the blob degrades
and does not break.

**When the search challenge survives the automatic path**, the adapter now holds
the headful window open for `JOBAPP_INDEED_HUMAN_WAIT` seconds (default 45) and
asks the user to click the box. It is already a real Chrome window in front of a
real person. Set `JOBAPP_INDEED_HUMAN_WAIT=0` for an unattended run, where the
wait is dead time.

### The silent zero that hid it (the real lesson)
All 20 queries in the 2026-08-08 sweep printed `parsed 0 unique job(s)` — identical
to "no jobs match". It read as a dead market for a whole run. Root cause:
`indeed_search.py` used a bare `page.goto()` while `job_scrape_listing.py` had used
`goto_resilient()` since 2026-07-03; the search adapter was never updated when the
detail-page fix landed. It now uses `goto_resilient`, prints
`BLOCKED ... This is NOT 'no matching jobs'`, and **exits 1**, so a sweep loop can
never record a walled board as an empty one.

**Generalise this:** when one adapter gets a resilience fix, check the others for
the same bare call.

**It happened again on 2026-10-24, one call further down.** `linkedin_search.py`
read the page with a bare `page.content()` straight after `goto`, and a late
redirect made it raise `the page is navigating and changing the content`. Six of
21 queries died that way, every fourth one, and their results were simply absent
from the merge. All four scraping adapters now read through
`_browser.settled_content()`, which waits for the load and retries only that
error. `tests/scraping/test_settled_content.py` fails if any of them goes back to a
bare `.content()`. Check the per-query log for a traceback before trusting a
sweep's totals: a crashed query and an empty one both add zero rows. And a scraper that cannot distinguish *blocked* from *empty* is
worse than one that crashes.

### patchright was installed but misconfigured (fixed same day)
`JOBAPP_UNDETECTED=1` was set and `patchright` present, yet `_open_proxy` ran it in
three configurations patchright explicitly warns against: bundled Chromium instead
of real Chrome, an ephemeral context, and a spoofed UA/viewport/device-scale from
`_context_kwargs()`. The patched CDP layer was doing its job while the context
around it advertised automation. Undetected mode now uses real Chrome + a dedicated
persistent profile (`.tmp/pw_profile_undetected`, kept separate so it never inherits
the flagged history of the stock profile) with no fingerprint spoof. This did NOT
fix Indeed, but it is correct — regression-tested on LinkedIn (30 jobs) since it
touches every board.

## Cloudflare on Indeed JD pages — root cause + fix (2026-07-03; superseded above)
At the time, Indeed *search* scraped fine and only per-listing **detail** pages threw
the "Additional Verification Required" managed challenge. Root cause (proven by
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

## Indeed has NO post-date on its search cards (fixed 2026-07-30)
Indeed's result cards carry title/salary/type/benefits but **no "Posted N days ago"**
text, so every Indeed stub arrived with an empty `posted` and sailed through the age
filter (which never drops on doubt). A date window therefore did not apply to Indeed at
all — 69/69 stubs were kept as "unknown age". There is no selector to fix; the data is
not in the card. Fixed at the source instead: `indeed_search.py --max-age-days N` sets
Indeed's own `fromage=N` query param, filtering SERVER-SIDE. Always pass it when a run
is date-scoped.

## Query set is TUNED FROM MEASURED YIELD, not intuition (2026-07-30)
`config/search.yaml`'s `searches` was retuned by running every query and counting how
many results survived filtering AND pre-ranked >= 60. Findings worth preserving:
- **"Full Stack Engineer" was the highest-yield query of the whole sweep** (7 high
  scorers, 24 new roles) and was MISSING. The user's strongest shipped artifact is a
  production Next.js/TypeScript/Stripe storefront, so full-stack/product-engineer is a
  CORE track, not an adjacent one.
- `DfMA` / `Modern Methods of Construction` / `Design for Manufacture and Assembly`
  returned ZERO usable rows: they were pinned to location "United Kingdom" and the
  london-only filter then deleted every hit. Pure wasted bandwidth; repointed at London.
- Literal Part II titles ("Part 2 Architectural Assistant", "Junior Architect") each
  yielded fits and were all absent; the AEC side had only abstract titles.
Re-measure periodically. A query that stops yielding is a candidate for removal.

## Daily sweep (scheduling; 2026-09-08)
First-day applications convert better, and a role has already been binned once
between sweeps because it sat unreviewed for two days. The fix is cadence, not a
faster agent; the agent does not schedule itself. **The user installs the schedule**
with `launchd` (macOS); the agent's job is limited to naming the exact commands to
run and reading the resulting digest afterwards.

The scheduled job runs the SAME steps this workflow already names (1b, then 1, then
2 with `--since`), writing everything under `.tmp/` so the sweep is disposable and
reviewable, never a silent write to the tracker:
```bash
#!/bin/zsh
# .tmp/daily_sweep.sh: run by the launchd job below. Adjust the query/company
# lists to match config/search.yaml; this is the cheap, no-proxy step 1b plus
# a combine against yesterday's merge. Add step 1 (aggregators) only if you also
# want proxy-bandwidth coverage on the same cadence.
cd "$(dirname "$0")/.."   # the repo checkout (this script lives in its .tmp/)
python tools/scraping/ats_search.py --all-boards --max-age-days 14 \
    --output .tmp/ats_all.json
python tools/scraping/combine_jobs.py --inputs .tmp/ats_all.json \
    --output .tmp/jobs_raw.json --since .tmp/jobs_raw_prev.json \
    > .tmp/daily_sweep_digest.txt 2>&1
cp .tmp/jobs_raw.json .tmp/jobs_raw_prev.json   # today's merge becomes tomorrow's --since
```
`~/Library/LaunchAgents/com.jobapp.dailysweep.plist` (the user loads this, not the
agent; fill in the absolute repo path, which is local operating detail and does not
belong checked in):
```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.jobapp.dailysweep</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/zsh</string>
    <string>/ABSOLUTE/PATH/TO/JobApp/.tmp/daily_sweep.sh</string>
  </array>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key><integer>8</integer>
    <key>Minute</key><integer>0</integer>
  </dict>
  <key>StandardOutPath</key><string>/tmp/jobapp_dailysweep.log</string>
  <key>StandardErrorPath</key><string>/tmp/jobapp_dailysweep.err</string>
</dict>
</plist>
```
Install / manage (run by the user, in Terminal, not by the agent):
```bash
launchctl load ~/Library/LaunchAgents/com.jobapp.dailysweep.plist
launchctl unload ~/Library/LaunchAgents/com.jobapp.dailysweep.plist   # to stop it
launchctl start com.jobapp.dailysweep                                # to test now
```
The agent's role after a scheduled run: read `.tmp/daily_sweep_digest.txt` (or ask
the user to paste it), then continue from step 4 (cross-reference against the
tracker) as normal; the sweep only merges and diffs, it never scores or writes to
the tracker itself.

## Status (2026-06-12)
**Selectors verified live** against the JobApp-LinkedIn AdsPower profile (MPP UK
residential proxy). First full run: 5 searches × 2 boards × 2 pages → 194 stubs →
**122 unique** jobs after filter+dedup in `.tmp/jobs_raw.json`. Indeed had dropped
`h2.jobTitle` (every title came back empty → 0 parsed); fixed by reading the job
link's `span[title]`. Live fixtures captured (`tests/scraping/fixtures/*_live.html`)
with regression tests in `tests/scraping/test_parsers.py` (5 passing). Step 2
combine/filter/dedup is now a real tool (`combine_jobs.py`), not ad-hoc.
Pre-flight is a gate (`preflight_check.py`); profile setup is `create_profile.py`.

## Status update (2026-07-30) — ATS boards added
`ats_search.py` closes the aggregator-only coverage gap. Verified live across all five
platforms: a Workable global search for "AI Engineer"/London returns **a target company on page
one** (a role absent from 2,960 aggregator stubs), and the Ashby adapter returns
another's Applied AI Engineer. Full `--all-boards` sweep: 1,788 postings → 682 unique
in-window → 34 after London/title filters → 31 new after cross-reference, all scored
from inline JDs with zero extra fetches. 11 unit tests in
`tests/scraping/test_ats_search.py` cover every parser plus HTML stripping, date
normalisation, the never-drop-on-doubt age rule and dedup, so a platform changing its
JSON shape fails in tests, and never silently returns zero jobs.

**Recommended order for a full sweep:** ATS boards (step 1b, cheap) → aggregators
(step 1) → combine with explicit file list → cross-reference → score.
