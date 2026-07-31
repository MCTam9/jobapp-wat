# Workflow: match_and_score

## Objective
Rank scraped jobs by how well they fit `profile/master_profile.json`, surface the
real keyword gaps per job, and hand the agent a shortlist to apply for. Cheap
deterministic scoring + agent holistic judgment — the two never collapse into one.

## When to use
- "Score these jobs", "which of these fit me", "rank the scrape against my profile".
- After `scrape_jobs` (needs `.tmp/jobs_raw.json`) and `build_master_profile`
  (needs `profile/master_profile.json`). Do not run without both.

## The WAT split (critical)
| Step | Who | Why |
|---|---|---|
| Keyword extraction (YAKE) | **Tool** `extract_jd_keywords.py` | Deterministic |
| Compatibility score + gap list | **Tool** `score_match.py` | Deterministic, transparent formula |
| Which to actually apply for, why, ranking commentary | **Agent** | Judgment — never in a tool |

The score is a *signal*, not a verdict. A terse title or a JD stuffed with
generic terms can mis-score; the agent reads the top band and decides. Anti-
pattern: treating the number as the decision.

## Tools
| Tool | Role | Status |
|---|---|---|
| `tools/matching/extract_jd_keywords.py` | JD text → salient keywords (YAKE) | Built |
| `tools/matching/score_match.py` | job vs profile → 0-100 + matched/gaps | Built |
| `tools/scraping/job_scrape_listing.py --input` | batch-fetch full JDs for a shortlist | Built |

## Steps
1. **Pre-rank (title only)** the full scrape to pick a shortlist cheaply, before
   any JD fetching (volume discipline — don't fetch all):
   ```bash
   python tools/matching/score_match.py --input .tmp/jobs_raw.json --output .tmp/prerank.json
   ```
   Title scores cluster (titles are terse) — the **agent** curates the shortlist
   from the pre-rank, spanning the profile's tracks, not just the top numbers.
   Write the chosen stubs to `.tmp/shortlist.json`.
2. **Fetch full JDs** for the shortlist only (one browser session). SKIP this for
   anything sourced from `ats_search.py`: Workable/Ashby/Greenhouse/Lever/SmartRecruiters
   return the JD INLINE, so re-fetching only re-exposes them to Cloudflare for nothing
   (see `scrape_jobs.md`). Filter the shortlist to non-ATS rows first.
   ```bash
   python tools/scraping/job_scrape_listing.py --input .tmp/shortlist.json --output .tmp/shortlist_jd.json
   ```
3. **Extract JD keywords**, then **score with the real JDs**:
   ```bash
   python tools/matching/extract_jd_keywords.py --input .tmp/shortlist_jd.json --output .tmp/shortlist_kw.json
   python tools/matching/score_match.py --input .tmp/shortlist_kw.json --output .tmp/scored.json
   ```
4. **Agent review**: read `.tmp/scored.json`, rank by fit (score + judgment),
   write a short rationale + the honest gaps per top job. This is the deliverable.
   Hand strong fits to `tailor_application`; record with `track_application`.

## Scoring formula (score_match.py — deterministic, transparent)
`raw = 2·(profile keywords in title) + 1·(profile keywords in description-only)`;
`score = round(100 · min(1, raw/TARGET))`, TARGET=6 title-only, **10 with JD**.
Title-weighted because the title is the strongest role signal. `gaps` = salient
JD terms not evidenced by the profile — surfaced, never fabricated away.

**Matching (fixed 2026-07-29):** keywords match on WORD BOUNDARIES over a
normalised string, so short tokens (`ai`, `sql`, `css`) no longer false-match
inside "detail"/"email"/"success", and spacing/punctuation variants align
(`next.js`==`nextjs`==`next js`, `full-stack`==`full stack`). A small,
high-precision `_SYNONYMS` map lets real JD surface forms count for a keyword the
candidate genuinely has (bare `ai`/`artificial intelligence` → his `ai agents`;
`reactjs` → `react`; `commercial real estate` → `real estate investment`). Synonyms
only add true coverage, never a skill he lacks.

**Two calibration lessons (why the old numbers lied):**
- TARGET_WITH_JD was 24, so a near-perfect fit behind a generic title (Orbital
  "Product Engineer": stack + AI + real-estate all matched) scored ~12 and read like
  a reject. Lowered to 10 → the same role now scores ~50. Re-scored live: Orbital
  4→50, Mott MacDonald →60, Spacecraft →20.
- **A tracker `Match Score` can be a STALE title-only pre-rank** (Orbital's original
  "4" was a thin-snippet score never refreshed with the real JD). When a role gets
  tailored, re-score it with the fetched JD and write the full-JD number back.
- Tried and rejected: blending in YAKE `jd_keyword` **coverage**. YAKE emits noisy
  multi-word fragments (proper nouns, sentence slices), so coverage was ~0 even for
  strong fits (it deflated Mott to 18). Density with the fixed matcher is the
  reliable signal; `gaps` stay informational only.

## Hard rules
- **No fabrication to inflate a score.** Gaps are reported, not hidden (invariant #2).
- The score never auto-triggers an application. Agent shortlists; human submits.

## What this does NOT do
No CV/letter writing (that's `tailor_application`), no tracker writes (that's
`track_application`), no scraping beyond the shortlist JD fetch.

## Status (2026-06-12)
Built. First run scores the 109-job London scrape: title pre-rank → agent-curated
28-job shortlist across tracks → batch JD fetch → YAKE keywords → full score.
