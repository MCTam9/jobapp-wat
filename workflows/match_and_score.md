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
1. **Pre-rank (title only)** the full scrape. This decides the ORDER of the JD
   fetch and NOTHING else. It is not a shortlist.
   ```bash
   python tools/matching/score_match.py --input .tmp/jobs_raw.json --output .tmp/prerank.json
   ```
2. **Fetch a JD for EVERY stub that survived the filters**, highest pre-rank
   first, capped. One browser session; the tool skips anything that already
   carries a description (ATS rows embed theirs) and never re-fetches it.
   ```bash
   python tools/scraping/job_scrape_listing.py --input .tmp/prerank.json \
       --max-fetch 150 --output .tmp/jobs_jd.json
   ```
   Anything past the cap comes back flagged `_jd_unfetched` and is NAMED in the
   output. Read that list; do not treat it as scored.
3. **Extract JD keywords**, then **score with the real JDs**. `--require-jd` at
   this step, so a shortlist can never contain a row nobody looked at:
   ```bash
   python tools/matching/extract_jd_keywords.py --input .tmp/jobs_jd.json --output .tmp/jobs_kw.json
   python tools/matching/score_match.py --input .tmp/jobs_kw.json --require-jd --output .tmp/scored.json
   ```
4. **Agent review**: read `.tmp/scored.json`, rank by fit (score + judgment),
   write a short rationale + the honest gaps per top job. This is the deliverable.
   Hand strong fits to `tailor_application`; record with `track_application`.

### Why the pre-rank may not pick the shortlist (measured 2026-09-15)

The title-only score is `100·min(1, raw/6)` over a title of a few words, so in
practice it takes **four values: 0, 33, 67, 100**. It cannot rank 37 roles, let
alone 368. What it did instead was decide which adverts were ever read:

| sweep | survivors after date/location/title filters | got a JD | never fetched |
|---|---|---|---|
| 2026-09-12 | 368 | 78 | **290** |
| 2026-09-15 (tech) | 37 (one at 100, one at 67, 21 at 33, 14 at 0) | 15 | **22** |
| 2026-09-15 (design) | 38 (8 at 33, 30 at 0) | 12 | **26** |

Among the never-fetched: *Software Engineer, Agents*, three *Product Engineer*
roles, and a *Member of Technical Staff, Machine Learning*. Each scored 0 because
its title carries no profile keyword, which is a fact about the title and not
about the job. The 2026-09-15 tech cut also fell inside a **21-way tie at 33**, so
eight roles were dropped by input order.

The "volume discipline, don't fetch all" instruction this replaces was written for
a 2,960-stub raw scrape. After `combine_jobs` applies the date, location and title
filters a sweep is 37 to 368 stubs, a JD fetch is one page load plus a 2-5 second
delay, and ATS rows need no fetch at all. **The saving was never large and the cost
was the whole point of scoring.**

Two guards now enforce it. `--max-fetch` (default 150) spends its budget on the
highest pre-ranks and names what it skipped; `--require-jd` refuses to score a set
containing title-only rows. `score_match` also prints a `coverage:` line on every
run and warns when a `--top` cut lands inside a tie.

**A snippet is not a JD.** Some boards print ~160 characters of the advert under a
search result (Indeed embeds one per card). Where a stub carries `snippet`, it
counts toward the pre-rank so a generic title is not scored on its title alone,
and `has_jd` stays false: the row is still reported as title-only, still refused by
`--require-jd`, and still fetched. Level, role and AI dimensions never read it,
because 160 characters cannot state a years bar.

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

### The AI dimension (2026-09-08): how the work is done, and what the interview tests
`fit_score = score + level_adjust + role_adjust + ai_adjust`.

Density says the JD talks about the right subjects. Level says the seniority fits.
Neither says whether the job is BUILT the way the user builds, or whether the
interview is a classic CS gauntlet he would not clear. One sweep made the case:

- The **highest-density role in the batch (81)** advertised its own process as
  *"a whiteboard-style interview with one of our senior team members"* plus a
  one-hour technical challenge with a staff engineer.
- A role **fifteen points below it** carried a section headed *"Working with AI"*
  asking for repository-level instructions, reusable skills and tool use over MCP,
  which is a description of what the user had already built.

Both JDs use the same vocabulary, so no amount of keyword tuning would have
separated them. After the dimension: the first fell 81 → 59, the second rose to the
top of the batch.

**Positive** (`ai_signals`, +5 each, cap +15): `ai_tooling` (AI coding tools, Claude
Code, Cursor, Copilot), `agentic` (agentic, MCP, tool-calling), `evaluation` (evals,
evaluation framework), `context_eng` (context/prompt engineering, repository-level
instructions, reusable skills).

**Negative** (`trad_swe_signals`, WEIGHTED, cap −24): `whiteboard` −12,
`live_coding` −10, `algorithms` −10, `cs_gate` −8, `systems` −4. Weighted rather
than counted because **a stated interview FORMAT is decisive and a mention of
latency in a responsibilities list is a hint**; counting them equally rated an
advertised whiteboard round the same as a JD that merely says "distributed systems".

**Three guards, each of which was a real false positive caught by hand first:**

| Trap | Rule |
|---|---|
| *"you'll go from whiteboard to production"*, *"we meet to whiteboard and plan"* | `whiteboard` requires an interview noun after it (interview/round/session/exercise/test) |
| *"enjoys solving complex technical challenges"* | `technical challenge` counts only with a duration (`(1 hr)`) or an interviewer (`with one of our`) beside it |
| *"powered by smart matching algorithms"* | `algorithms` needs a bar phrase in front (understanding/knowledge/solid/strong), or to sit beside "data structures" |

Plus: **`cs_gate` does not fire when the JD says "or equivalent"**. Every
career-changer clears "or equivalent practical experience" and none clears a bare
degree requirement, so the two must not score alike. This one alone moved a role
from a cut to a tier-1 tailor.

A title-only stub gets `ai_adjust = 0`: there is no JD to read and the dimension
must not invent one.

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
nothing: refuse to score, never guess, and read `min_salary`/`max_salary` by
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
an advert written in behaviour, with no technology named, scores near zero however well
it fits. Measured: a Forward Deployed Engineer role named **three** technologies in
2,986 characters and scored 24, while a structurally identical role elsewhere
scored 63 purely because its writer listed LLM vocabulary. The score was honest
arithmetic about the wrong axis.

`score_job` now also emits `traits_wanted`, `traits_covered`, `role_coverage`,
`jd_tech_named`, `low_signal_jd` and `role_adjust`, and
**`fit_score = score + level_adjust + role_adjust`**.

Ten traits, matched by regex on BOTH sides: the JD (what it asks for) and the
master profile (what it evidences). Two design rules make it a signal and not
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
existing traits, never inventing new ones, so the taxonomy stays comparable.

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

## Calibrating fit against outcomes (2026-09-08)

The scorer had never read a result. `fit_score` is static regex over a JD, while
the tracker holds every outcome those scores were supposed to predict. The loop is
closed by a REPORT, deliberately not by an automatic re-weight.

```bash
python tools/matching/calibrate_fit.py
python tools/matching/calibrate_fit.py --dimension fit,source --dated-only --json
python tools/matching/calibrate_fit.py --input .tmp/rows.json --min-n 10
python tools/matching/calibrate_fit.py --dimension firm_size
python tools/matching/calibrate_fit.py --list-unclassified
```

Reads the tracker through the same row reader as `tools/tracker/query.py`, or a
JSON list of row dicts via `--input` (offline, no credentials, no network).
Buckets applied rows by fit band (0-49 / 50-69 / 70-84 / 85+), sector, source,
status, furthest stage, and whatever parseable signal the notes carry
(`trad_swe:none`, `trad_swe:flagged`, `firm_size:big`, `ai_signals`, `priority`),
then prints interview rate, rejection rate and silence with the n beside each.

Definitions, because each one is a way to get the number wrong:

- **Applied** = an `applied` date OR a status of Applied/Rejected/Interview/
  Closed/Withdrawn/Offer. `New` and `Interested` are pre-application and stay out
  of the denominator, or every rate halves for no reason.
- **Two denominators, and they differ by 48 rows.** The wide default also counts
  Closed and Withdrawn rows carrying no applied date, most of which are adverts
  that expired or were dropped before anything was sent (322 rows, 4.3%).
  `--dated-only` counts an applied date and nothing else (274 rows, 4.7%), and
  that is the baseline figure to track month on month. The header always prints
  both counts, so a rate cannot be quoted without its definition.
- **Interview** = `furthest_stage` OR `status` of Interview. Reading status alone
  finds 3 rows instead of 14, because a row that passed a screen and then lost
  keeps the stage and reverts to status Rejected.
- **Interview and rejection overlap**, so `silent` is counted directly (neither
  happened) and never subtracted, which would go negative on exactly the rows
  worth studying.
- Each dimension is an independent view, so per-dimension totals need not agree.
  The notes dimension is not a partition at all: a row can carry several signals
  or none.

**It reports, it never re-weights.** With 14 interviews in the whole corpus every
bucket is small, and `--min-n` (default 20) flags the ones that cannot support a
conclusion. Any prior that survives a human reading gets added by hand next to
`ai_adjust` in `score_job` (candidates: `size_adjust`, `source_adjust`) and written
down in this file. Nothing in the tool touches the sheet or the scorer.

**First live run, 2026-09-08 (411 rows; 274 dated applications, 13 of them
reaching interview = 4.7%; 14th interview came through an intro row with no
applied date):**

- **Fit band does not separate outcomes, and currently cannot.** 171 of 274 dated
  applications have a BLANK Match Score, and the 85+ band is 0 for 22 while 50-69
  is 2 for 19. That is not evidence that high scores fail; it is evidence that the
  scored subset is small, recent, and mostly still silent. Re-scoring old rows with
  the full JD is a precondition for this bucket ever meaning anything, and until
  then no `fit` prior should be read off this table.
- **Source is the one dimension with a visible spread**: the two highest-volume
  channels (a company-site channel at 81 applications, a sector job board at 80)
  return 2.5% and 3.8%, while the smaller channels sit higher. Every cell above
  the mean is still below `--min-n`, so this is a hypothesis to re-run in a month,
  not a `source_adjust` to ship today.
- **Sector**: Tech converts at 6.4% against 4.0% for architecture, on 78 and 125
  applications, and carries a far higher rejection rate (43.6% vs 16.8%). The
  architecture channel mostly does not reply at all: 103 of 125 silent.
- **Firm size is now measurable, and is not yet measured (2026-09-17).** The
  0-of-36 big-firm figure was counted by hand and lived only in prose, so this
  section used to record it as unverifiable. It now has a `firm_size` dimension
  backed by `config/firm_size.yaml` (gitignored; copy the tracked
  `config/firm_size.sample.yaml`), keyed through the tracker's own
  `normalise_company`. Four buckets: `big`, `mid`, `small`, and `agency` for rows
  where the Company cell names a recruiter and the employer is therefore unknown.

  Three things to know before reading that table.

  1. **It needs roughly full coverage, not a quick pass at the top.** Among applied
     rows there are about 304 distinct companies and the large majority appear
     exactly once, so the head of a frequency-ranked list buys very little and the
     tail IS the corpus. Worse, ranking by frequency is close to anti-correlated
     with the thing being measured: one applies to a mega-firm once. Below
     `FIRM_COVERAGE_FLOOR` (80%) the table prints counts but WITHHOLDS rates,
     because an unclassified big firm is a missing zero-interview row, which biases
     the big bucket upward and the prior downward. A half-filled list producing a
     plausible 0.0% is the single most likely way this feature says something
     false, since it confirms what the reader already believes.
  2. **A zero-interview bucket is marked `0`, and `0` is not a finding.** `?` only
     ever warns about the denominator, so a bucket that clears `--min-n` prints a
     clean 0.0% and reads like proof. At a corpus rate near 4.7%, zero out of 36
     happens about one time in six by chance, the 95% upper bound on that bucket's
     true rate is 8.3% (rule of three), and it would take about 62 at zero before
     the bucket alone cleared p<0.05. The strongest prior in this system, measured
     honestly, is a direction and not a result. `render()` prints that
     arithmetic next to the table so it cannot be quoted without it.
  3. **The marker is suppressed on `status` and `furthest_stage`**, which partition
     ON the outcome: a row whose status is `Applied` holds zero interviews by
     construction. The first live run marked four such buckets as findings, which
     is circular.

  The prose `firm_size:big` note signal is deliberately KEPT alongside the new
  dimension, never replaced. The two disagreeing (notes say big, the config
  says small) is a classification error worth seeing.

  This reports. It does not re-weight. A `size_adjust` in `score_job` is a separate
  and deliberate decision, and point 2 is a strong argument for not taking it yet.

## Salary benchmark from the corpus (2026-09-08)

46 `Interested` rows had no salary and every estimate so far was made by hand.
`tools/matching/salary_bench.py` derives one from what is already in the pipeline:

```bash
python tools/matching/salary_bench.py --inputs .tmp/*_all_*.json
python tools/matching/salary_bench.py --inputs .tmp/*_all_*.json --tracker-json .tmp/tracker.json --json
```

It clusters every scraped job (and any tracker export) by title FAMILY, where the
families are the `searches[].query` strings in `config/search.yaml` (falls back to
the sample; `--families` overrides), parses the band with `score_match._salary_band`
and refuses spanning bands with `_salary_spans_levels`, both imported and never
copied, and reports p25/p50/p75 with n per family. The string that fills a blank
cell is `£X-Yk (bench, n=N)`, tagged `bench` so it can never be confused with a
hand `(est.)`.

**Three guards, all from the first live run.** It put "AI Engineer" at
£130-155k, which is not a junior band in London. Every point behind it was a
senior or founding title, or a recruiter's "(up to £170k)" ceiling read as a band
of one. So: a title carrying senior / lead / staff / principal / founding / head
of / director / manager contributes nothing, because the bench fills a JUNIOR
row and a senior band is a different distribution; a single figure preceded by
"up to" is a ceiling, not a salary, and is skipped; and below `MIN_N = 3` points
the percentiles still print but the paste-string is withheld, so a gap stays
visible instead of being filled with one poster's number.

**What the corpus can and cannot say.** Only about 5% of scraped records carry a
parseable salary at all, so after the guards most families sit at n=0 to n=3.
That is the honest reading of UK adverts, not a defect. A `bench` figure at n=3
is a floor for a sanity check, not a substitute for reading the JD, and it goes
into a cell only when the agent has looked at the three postings behind it.
