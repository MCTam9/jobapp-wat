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
`raw = 2·(profile keywords in title) + 1·(profile keywords in description-only)`.
Title-weighted because the title is the strongest role signal.

- **Full JD:** `score = round(100 · (1 − e^(−raw/11)))` — asymptotic, so it
  approaches 100 but never reaches it.
- **Title-only pre-rank:** still the coarse clip, `min(1, raw/6)`. A title carries
  too few keywords for a curve to mean anything. **Never compare a title-only score
  with a full-JD one.**

`gaps` = salient JD terms not evidenced by the profile — surfaced, never
fabricated away.

### The curve replaced a hard clip (2026-08-08) — third calibration, read all three
`min(1, raw/TARGET)` was the defect, not TARGET's value. Measured over 137 real JDs
from one day's scrape: **TARGET=10 clipped 24% of roles to exactly 100**. A "jobs
similar to X" batch is homogeneous by construction, so 26 roles tied at the ceiling
and the number ranked nothing. Raising TARGET only buys back the July failure below.
The curve cannot saturate, so more evidence always scores strictly higher. K=11
keeps raw 10 ≈ 60, the July anchor. Largest tie: 26 → 14, and the survivors are at
the BOTTOM, where ties are harmless. Re-measure K if the profile keyword list grows
a lot.

### `fit_score` — density is blind to LEVEL, which is what actually filters them
Keyword density measures TOPIC overlap. On 2026-08-08 a £120–150k "AI Product
Engineer" matched the stack almost perfectly and was unreachable; ~40% of the
top-scoring band demanded 4+ years. `score_job` now also emits `min_years`,
`senior_title`, `senior_body`, `junior`, `max_salary` and `level_adjust`, and
`fit_score = score + level_adjust` (clamped 0–100). **Rank on `fit_score`; read
`score` to see the topical match underneath it.** Adjustments:

| Signal | Adjustment | Why |
|---|---|---|
| years demanded above 2 | −8/yr, cap −24 | 2 is the bar they clears (Torq, Aug 2024–) |
| senior/staff/principal/lead in title **or self-declared in body** | −15 | aggregators rewrite titles: LinkedIn listed Geomiq's "**Senior** AI Automation Engineer" as plain "AI Automation Engineer" |
| senior only loosely in body | −5 | weak; "work alongside senior engineers" is excluded outright |
| junior/graduate/Part II/entry | +10 | the employer expects to hire at their level |
| **band FLOOR** ≥ £70k / ≥ £90k | −12 / −20 | Cuvva's "Full Stack Engineer" names no seniority and pays £72–82.5k |

This is deterministic PARSING, not judgment — which to apply for stays the agent's
call, and every component is emitted separately so a number traces to its cause.

**Judge a salary band by its FLOOR, not its ceiling** (fixed 2026-09-05). The rule
read the largest figure, which is the wrong end of a band that spans levels: a
Design Engineer advert covering Junior through Staff paid £56k–£149k and took the
full −20 for its Staff ceiling, on a posting whose entry rung is comfortably in
range. A ceiling says what the role could pay somebody else; the floor says whether
the employer will hire at this level at all. `min_salary` and `max_salary` are both
emitted; only the floor scores. Figures under £20k are ignored, so a "£1000 setup
budget" never becomes the floor.

**...but a range too wide to be one level is not scored AT ALL** (added 2026-09-05,
the same day, after the employer's real posting was seen). That £56k–£149k was never
one band: the employer publishes **four** (L3 senior in the capital £123–149k, L3
elsewhere £114–138k, L2 mid in the capital £72–88k, L2 mid elsewhere £56–69k) and
the aggregator flattens them into a single range. **The floor of a flattened range
belongs to a different level in a different place from the ceiling** — the rung this
candidate would actually be offered starts £16k above the advertised "floor".
Reading the ceiling over-penalised; reading the floor under-penalises. So when
`ceiling / floor ≥ 2.0`, `salary_spans_levels` is true and the salary contributes
nothing: refuse to score rather than guess, and read `min_salary`/`max_salary` by
hand. A narrow band still scores, which is the point (£110k–£200k → −20;
£72k–£82.5k → −12).

**Aggregator ranges are a summary, not the posting.** Always open the employer's own
compensation section before trusting a band, exactly as with `posted` dates.

**A level LADDER in the body is not a statement about this posting** (added
2026-09-05). "We've posted levels from Junior to Staff", "covers both Mid and
Senior levels", "hiring across all levels", "both Consultant and Senior Consultant
level", and a compensation table tagged `L3 (Senior)` / `L2 (Mid)` (two or more
tags required, since a single `L3 (Senior)` band is a real statement that the
posting is senior). The same advert was charged −5 for "Senior" and credited +10 for "Junior"
from two lines of one list. Where `level_ladder` is true, body seniority and junior
framing both score 0, because neither is knowable. A senior **title** still counts:
a title is unambiguous about its own posting.

**Never parse a bare `\d+ years` as a hiring bar.** Monzo's "grown a lot in the last
10 years" and "accounts for 16-17 year olds" were read as a 10-year requirement and
demoted three real roles by up to 41 points. A year figure now needs an experience
cue within the same clause. That corrected 15 of 137 roles.

**Old scores are not comparable to new ones.** A tracker `match_score` written
before 2026-08-08 used the clip; re-score with the fetched JD before trusting it.

### Role profiling — density is also blind to what KIND OF PERSON the role wants
Added 2026-09-05. Density measures whether a JD *talks about* things they know, so
an advert written in behaviour rather than technology scores near zero however well
it fits. Measured: a Forward Deployed Engineer role named **three** technologies in
2,986 characters and scored 24, while a structurally identical role elsewhere
scored 63 purely because its writer listed LLM vocabulary. The score was honest
arithmetic about the wrong axis.

`score_job` now also emits `traits_wanted`, `traits_covered`, `role_coverage`,
`jd_tech_named`, `low_signal_jd` and `role_adjust`, and
**`fit_score = score + level_adjust + role_adjust`**.

Ten traits, matched by regex on BOTH sides: the JD (what it asks for) and the
master profile (what it evidences). Two design rules make it a signal rather than
a constant:

1. **The taxonomy includes traits this profile does NOT evidence** —
   `team_leadership`, `scale_reliability`, `research_depth`. A dimension the
   candidate always scores 100% on adds the same number to every role and ranks
   nothing. These are what separate "wants a builder-generalist" from "wants a
   team lead or a researcher".
2. **The weight depends on how technically specified the advert is.** Under
   `jd_tech_named` < 4 distinct technologies (from a candidate-independent
   vocabulary) the JD is `low_signal_jd` and traits carry the weight (W=30);
   otherwise density already means something and traits modify it (W=12).
   `role_adjust = round(W · (coverage − 0.35))`, so 35% coverage is neutral.
   Fewer than **two** demanded traits yields no adjustment at all: one regex hit
   is a coin toss, not a profile of the role.

**Product copy is not a requirement on the candidate.** "engage experts at scale"
and "millions of candidates per week" describe the *product*; matching them fired
`scale_reliability` on 11 of 19 adverts in one batch and dragged coverage down
everywhere for nothing. Same failure shape as reading "60+ senior executives" as a
seniority bar. Bare "at scale", "high-volume" and "millions of users" are therefore
excluded; on-call, incident response, SLOs, distributed systems and observability
are not.

**AEC phrasing was added on 2026-09-05**, because the taxonomy started tech-role
shaped and an architecture practice advert in the same batch matched **zero**
traits, falling back to bare density. The same six traits now also read "concept to
completion", "ownership of project work", "RIBA stages 4 and 5", "liaise with
clients", "point of contact", "coordination meetings", "eye for detail", "design
ability", "working independently" and "guidance to less experienced members". That
moved the Part II advert from 34 to 54 and a design consultancy from 19 to 36.
Extend the same way when a new register under-matches: add surface forms to the
existing traits rather than inventing traits, so the taxonomy stays comparable.

`profile_traits(profile)` derives the evidenced set from the profile TEXT, so a
profile that stops evidencing a trait stops scoring it. Passing `evidenced=None`
to `score_job` opts out of the dimension entirely.

**Matching (fixed 2026-07-29):** keywords match on WORD BOUNDARIES over a
normalised string, so short tokens (`ai`, `sql`, `css`) no longer false-match
inside "detail"/"email"/"success", and spacing/punctuation variants align
(`next.js`==`nextjs`==`next js`, `full-stack`==`full stack`). A small,
high-precision `_SYNONYMS` map lets real JD surface forms count for a keyword the
candidate genuinely has (bare `ai`/`artificial intelligence` → their `ai agents`;
`reactjs` → `react`; `commercial real estate` → `real estate investment`). Synonyms
only add true coverage, never a skill they lacks.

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
