# HANDOFF — session-to-session catch-up

> Read this before making changes. Append the latest state at the top.

This file is the rolling log that lets a fresh agent session pick up where the
last one left off. Keep entries short, newest-first, and focused on **state**
(what is done, what is in progress, what is blocked) rather than narration.

**New here? This is not the onboarding doc** — see [`SETUP.md`](SETUP.md) to wire
the repo to your own accounts/profile, then `python tools/doctor.py` to verify.
This file is for ongoing session state only.

---

## 2026-07-31 (later): tool + workflow hardening; the docs are now bound to the CLIs by a test

**Done:** 14 commits on `improve/fabrication-gate-and-ats`. 151 → 259 tests, doctor 10/10.

The through-line: nothing mechanically connected `workflows/*.md` to `tools/*.py`,
so SOPs drifted and invariants became fiction. Three meta-tests in `tests/meta/`
now hold the line, and they earned their keep on arrival (the `--help` test caught
four tools broken by an earlier commit in the same series).

- **`tools/tracker/migrate_sheet1_to_v2.py` was a loaded gun.** No `main()`, no
  `__name__` guard, so its four destructive `batchUpdate` calls ran at IMPORT
  time: `--help` rebuilt the tracker and discarded manual edits. Archived to
  `tools/_archive/`, gated behind `--confirm MIGRATE`.
- **The prescribed enrich-upsert was destroying data.** `track_application.md`
  said "build a small JSON with the same link plus the fields to update", and an
  update rewrote all 17 cells, blanking Sector/Salary/Notes AND resetting an
  `Applied` row to `New` (which repainted it white). Updates now patch only the
  keys supplied. Verified on live data: row 19 now writes only `['Salary', 'Link']`.
- **New `tools/tracker/query.py`** — read-only filters plus `--audit`. This kills
  the inline-Python-against-the-sheet habit (a WAT-gate violation done four times
  in one session). On the real tracker the audit found 28 non-canonical
  `cv_version` values, 17 packages with no row, 12 tailored rows with no score,
  5 duplicate links and the stale `SOM_Intermediate_Designer` twin.
- **The gate now covers every document**, not just `CV*`/`CoverLetter*`. Zero100's
  `ScreenerAnswers.md` was SENT to an employer having never been checked.
- **`--confirm` is real.** README claimed destructive ops were gated by it; no
  tool had the flag. `delete_row`/`delete_column` now require the target's own
  data (the Company, the header) as printed by `--dry-run`.
- Also: three divergent row matchers unified (company matching was a naked
  substring, so `--company SOM` matched "Thomson"); three status taxonomies
  unified (Applied was a different yellow depending on which tool painted it);
  the three renderers converted to argparse (`--help` crashed on all of them);
  tri-state `title_relation` so a terse tracker title no longer bins a live
  vacancy; `_cli.py` for env/errors/exit codes.

**Open / for you:**
- **`pandas` in `output/Zero100_AIEngineer/CV.md`** is unevidenced anywhere
  (not in `master_profile.json`, not in either master CV, not in
  `requirements.txt`). The phrasing is hedged, "pandas-style cleaning", but that
  package is already SUBMITTED, so it is reported rather than rewritten. Decide
  whether to correct the record.
- `tools/profile/pathway_finder.py` pins `MODEL = "claude-opus-4-8"`, which is
  stale. Not touched: it is a live API call and out of scope for this pass.
- The `--audit` findings above are a work list, not a crisis; `blank` (176) is
  historical rows and can be worked down with `--category`.

**Retro / system-health:** the meta-tests are the actual deliverable. Every
individual fix here was re-introducible; `pytest -q tests/meta` is now the
3-second answer to "did I just break a CLI or a doc?".

---

## 2026-07-31: three fabrications reached submitted applications; writing gate is now a TOOL; ATS board scrapers added

**Done:**
- **FABRICATION INCIDENT (the important one).** Three invented claims reached SUBMITTED
  applications: "I use Cursor daily" (he uses **Claude Code and Gemini**), "Currently
  extending: Cloud platform certification (AWS)" (no such certification), and "OpenAI and
  Claude APIs" (he uses **Anthropic and Google Gemini**; no `openai` dependency or import
  exists in any repo). Affected live applications: Yoto, CI&T, Dentons, Salesforce, Zero100,
  ClearRoute. All corrected on file; the Zero100 screener log is ANNOTATED rather than
  rewritten because it records what was actually sent.
  **Root cause: `master_profile.json` was thin**, so gaps got filled with plausible guesses.
  Every one was wrong BECAUSE it sounded right for his profile.
- **Fix 1, the gate is a tool now:** `tools/quality/lint_application.py` enforces TRUTH (every
  tech name must appear in master_profile / application_answers / master CVs), AI-NESS
  (em-dashes, aphoristic closers, mirror-the-JD openers, intensifier + tricolon density),
  CONFIDENCE (gap confessions, hedges in the LETTER) and FIT (renders to a temp PDF and reads
  the ACTUAL auto-fit scale; fails under 0.95). Optional `--jd` reports measured JD coverage.
  15 tests in `tests/quality/`. **It caught "OpenAI" in 20 files on its first run**, after two
  rounds of careful manual checking had missed it.
- **Fix 2, profile rebuilt from a full repo sweep.** Added, all VERIFIED IN SOURCE: GitHub
  Actions (4 production workflows), Google Cloud API integration, PostgreSQL via Supabase
  (9-table schema, FK constraints, indexes, idempotent DDL) and Neon + Drizzle, a deployed
  **FastAPI** service (authenticated endpoints, pydantic validation) plus Flask, **138 test
  files** (pytest), Playwright, Cloudflare R2 via the S3-compatible API, Vercel AI SDK, Gemini
  API, Three.js/React Three Fiber, Clerk, Notion API. Plus `key_metrics` on each experience
  entry holding the hard numbers (24,600 m² / 37,700 m² / 111,800 m² GFA / 12 properties
  £600k-950k / 2-3 days to ~20 min), which previously lived ONLY in the master CVs.
- **Nuances recorded so they cannot be re-flattened into overclaims:** the AWS SDK and boto3
  point at **Cloudflare R2**, not AWS (he has S3-API + presigned-URL experience, NOT AWS
  infrastructure). There is **no standalone Node service** anywhere (no Express/Fastify/Koa);
  server-side TypeScript lives in Next.js API routes, and his real services are Python.
  **Make.com**: he architected the fallback channel and built the Python integration; his
  partner Alex owns the scenarios, so hands-on Zapier/n8n scenario-building is NOT claimed.
  `google-ads` and `pytrends` are installed but unused: do not claim.
- **ATS board scrapers:** `tools/scraping/ats_search.py` covers Workable (GLOBAL search),
  Ashby, Greenhouse, Lever and SmartRecruiters over public JSON APIs. No browser, no proxy,
  no Cloudflare, and JDs arrive INLINE so most results are scorable with no second fetch.
  Config in `config/ats_boards.yaml`; 11 tests. Built because an audit showed four of seven
  roles Vincent found himself appeared in ZERO of 2,960 aggregator stubs, including the two
  best fits (Seamflow, Zero100).
- **cross_reference.py**: new `same_company_new_role` bucket. A company-only match said nothing
  about the ROLE, so Distyl's live AI Engineer was binned purely because an AI Strategist
  application there had been rejected. Recovered +45 roles in one sweep.
- **combine_jobs.py**: `--max-age-days` and `--dropped-output` (auditing the dropped list is how
  the `location_allow: ["london"]` bug surfaced, which was silently binning Camden, Bromley,
  Putney, Shepherd's Bush; ~29% of location drops). `indeed_search.py --max-age-days` uses
  Indeed's own `fromage=N`, because Indeed cards carry NO post date at all.
- **search.yaml query set retuned from MEASURED yield**: "Full Stack Engineer" was the single
  highest-yield query of the sweep and was MISSING entirely; DfMA/MMC returned zero usable rows
  because they were pinned to "United Kingdom" then deleted by the London filter.
- **Apply tooling:** `--fast` is now IGNORED on adapters flagged `bot_protection: true`
  (workable/ashby/workday/smartrecruiters/teamtailor) after a `--fast` fill got the Zero100
  Workable submission flagged by Turnstile. New adapters: now_remote, teamtailor, workable.
  Fixed a stale-marker bug in `_select_radio_live` that silently lost EVERY radio group after
  the first while reporting success, and a `_haystack` bug where a leading "*" on a required
  label defeated ^-anchored patterns.
- **Applications submitted this week:** Xelix, Pixel Systems, Aukett Swanke, Hunter Dunning,
  ClearRoute, Yoto, Zero100, Goodlord. Zero100 ran a 7-question AI screener; answers and the
  reasoning behind each are logged in `output/Zero100_AIEngineer/ScreenerAnswers.md`.
- `CV_Master_Tech.md` now renders at scale 1.0 (was 0.925, failing its test). Full suite: 143 pass.

**In progress:** none.

**Blocked:** none.

**Next:**
- **Run the linter on every package before rendering.** It is wired into
  `workflows/tailor_application.md` step 3. A FIT failure means CUT A BLOCK, not rephrase:
  measured, rephrasing recovered 5 words and moved the scale 0.000.
- Older packages (Abound, WSP, Anaplan, AECOM, Deloitte, Foxtons) still carry invented cloud
  and vector-DB claims ("GCP Vertex AI, AWS Bedrock", "Azure AI Foundry", "pgvector, Pinecone",
  "Docker / AWS, Fly.io"). Mostly closed roles, but they will mislead if reused. Strip them.
- Unapplied and ready: Plinth (£90k+), ADLIB Climate Tech (£75-110k), HUG (£80-100k, a reach:
  advertised Senior, asks 3+ yrs), SOLR AI (hard gap: requires a deep-learning model taken to
  production, which he has NOT done), Lyst, Seamflow, SQLI, Distyl, Finalto (VERIFY the Playtech
  divestment first), The AA, plus the Part II packages.
- Dezeen has not been swept since 2026-07-16.

---

## 2026-07-20 — apply flow moved off the proxy onto the OWN home IP (root-cause fix for submit-blocking)

**Done:**
- **Root cause found:** submissions on reCAPTCHA/Turnstile ATSs (Ashby/Workday/Workable/OpenAI)
  were flagged because the apply flow ran through the residential PROXY — reCAPTCHA lists
  "using a VPN or proxy" as its #1 spam reason. Fingerprint (patchright) + behaviour
  (human-typing) were already mitigated; the IP was the unsolved layer. The configured
  `JOBAPP_PROXY` is a single static IP (no rotation), the worst case for reputation flagging.
- **Fix — new `own` driver** in `tools/_browser.py`: real Chrome (`channel="chrome"`, falls back
  to Chromium) on Vincent's OWN home IP, NO proxy, genuine fingerprint (no UA/tz spoof,
  `no_viewport`). This removes the proxy flag at the source. Applying is authenticated + tied to
  his real identity, so his own network is the correct — and most robust — path. Rotating
  residential proxies were considered and rejected (still flagged as proxy; break the session-IP
  binding; help only scraping).
- **Apply ≠ scrape network, independently:** `apply_driver_default()`/`use_apply_driver()` force
  the apply tools onto `own` (override `JOBAPP_APPLY_DRIVER`) without touching scraping's global
  `JOBAPP_BROWSER_DRIVER=proxy`; both run at once. `apply_session.py` defaults to `own` (`--proxy`
  opts back); two-pass `form_fill_fields.py`/`form_extract_fields.py` call `use_apply_driver()`;
  `login_session.py` banks apply-portal logins on the own IP (LinkedIn/scraping stays on proxy).
- **Human-submit gate preserved** (invariant #1) — the clean own IP removes the flag; the human's
  real click further raises the score. Isolation: use a DEDICATED `.sessions/<portal>` profile,
  never Vincent's everyday Chrome, so his daily identity stays out of automation.
- Docs updated (`workflows/fill_application.md`, `.env.example`, `doctor.py` `own` branch). Tests:
  44/44 apply pass incl. 8 new in `tests/apply/test_browser_driver.py`. Smoke-tested live: `own`
  driver egresses on the home IP (not the proxy) with real Chrome 150.

**In progress:** none.

**Blocked:** none.

**Next:**
- Live end-to-end confirm on a real Ashby/Workable posting: fill on `own`, human submits, verify
  NOT flagged (the exact failure this fixes). Bank each apply-portal login with
  `login_session.py --portal <name>` (now on the own IP) before first use.

Your own working notes are private: keep them in `HANDOFF.local.md` (gitignored)
if they contain names, contacts, sheet IDs, or other personal data. Commit only
generic, shareable status here.

---

## 2026-07-10 — Word `.docx` CV + agency-form tooling; tracker dedup delete; conversion gotchas documented

**Done:**
- New `tools/render_cv_docx.py`: renders the CV-markdown dialect (same as
  `render_cv_pdf.py`) to a native Word `.docx`, for recruiters/agencies that ask
  for Word rather than PDF. Name/heading face defaults to the portable Helvetica
  Neue; `CV_DISPLAY_FONT_NAME` opts into a display face (a `.docx` renders on the
  recipient's machine, so a custom font would otherwise just fall back).
- New `tools/tracker/delete_row.py`: safe single-row delete by `--link` (or
  `--row`/`--company`), `--dry-run` first. Sole sanctioned use is removing an
  accidental DUPLICATE; the tracker otherwise never deletes rows.
- Filled an agency "profile summary" form on the recruiter's OWN template with
  the table preserved (answers dropped into the existing cells, no rebuild).
- Both new tools committed to `master`.

**Gotchas learned (documented so we don't re-hit):**
- `textutil -convert docx` SILENTLY FLATTENS Word tables into paragraphs. To
  convert a legacy `.doc` → `.docx` with tables intact, drive Microsoft Word via
  AppleScript (`osascript`: open + `save as … file format format document`);
  `textutil -convert html` also preserves tables (fallback). Then fill cells with
  python-docx.
- python-docx table `tblPr` has a REQUIRED child order (CT_TblPr): `tblBorders`
  must precede `tblLook` — appending it last yields a file Word refuses to open.
  Insert before the first of shd/tblLayout/tblCellMar/tblLook.
- A recruiter-sourced role may already be logged under the AGENCY name while you
  log it under the CLIENT name, with different links — this defeats BOTH link and
  company dedup and creates a duplicate. Search agency + client + role title
  before logging; merge with `set_fields.py` onto the keeper, then `delete_row.py`
  the surplus.

**Memory updated:** em-dash ban now covers ALL output (chat prose + email drafts,
not just rendered CV/letter); the cross-reference memory gained the
agency-vs-client dedup trap.

**In progress:** none.
**Blocked:** none.
**Next:** none pending on tooling.
**Retro / system-health:** the `.doc`→`.docx` table loss cost a couple of rebuild
rounds before the Word/AppleScript route was found — now documented. A duplicate
tracker row slipped past dedup because agency ≠ client naming; `delete_row.py`
plus the search-both-names rule closes that loop.

---

## 2026-07-04 — live SuccessFactors/SPA autofill shipped; scraping + onboarding hardened; merged to master

**Done:**
- **Live attach-and-fill** for SAP SuccessFactors (EY/Dentons) and other SPA/shadow-DOM
  forms — the root-cause fix for the two-pass filler going stale on regenerated ids/iframe
  URLs. New `tools/apply/form_autofill_live.py` (one CDP attach: scan piercing open shadow
  roots + iframes via `data-jobapp-fid`, map, fill — no file handoff) + `apply_session.py`
  (long-lived headful CDP browser the human drives) + `_browser.launch/attach_apply_session`
  + `config/site_adapters.yaml` (per-portal quirks; `detect_ats` SuccessFactors branch;
  `field_overrides`). Reuses `form_fill_fields` cores; still never submits/navigates.
- **Human-like typing by default** (per-char + mouse + delays) to pass reCAPTCHA-v3 anti-spam
  (`--fast` opts out); `check_radio` selects custom (uuid-valued) radios by visible text;
  new `legal_name` canonical key; anchored `preferred_name` (parenthetical mis-map fix).
- **Two live-only bugs caught + fixed:** `attach_apply_session` was calling `browser.close()`,
  which over CDP destroyed the human's window; and "Full legal name (…preferred name)" mis-mapped
  to preferred_name. Neither was catchable offline.
- **Scraping** (prior branch WIP, now committed): full-depth pagination (LinkedIn 20→59 unique),
  Cloudflare `goto_resilient` two-pass JD fetch, driver-aware `preflight_check.py --live`,
  broadened `search.yaml`.
- **Onboarding rewrite:** `SETUP.md` layman-friendly + proxy-first (AdsPower demoted to paid
  backup), `doctor.py` driver-aware `check_browser_driver()`, `.env.example` reorganised,
  `patchright` declared, `.sessions/` gitignored.
- 67 tests pass (8 new, incl. a headless shadow-DOM+iframe piercing fixture); `doctor.py` 10/10
  READY. Verified live end-to-end (EY, Dentons, a real Ashby application submitted).
- 7 commits merged to `master` via PR #1; `feature/pathway-finder` branch deleted.

**In progress:** none.

**Blocked:** none. (AdsPower Local API is paid-only — the proxy driver is the standing path.)

**Next:**
- New portals: add a block to `config/site_adapters.yaml` as encountered — record the
  `unmatched[]` fields from `.tmp/autofill_report.json` (the self-improvement loop).
- Cosmetic: radio-GROUP label detection currently uses the first option's text, not the
  question — improve if it becomes annoying.
- Bot-protected ATSs (Ashby/Workday): assisted fills can still be flagged; human interaction
  before submit is the mitigation, manual fill the fallback.

**Retro / system-health:** two real bugs surfaced ONLY via live testing (window-close on
attach; name mis-map) — the lesson is to exercise the live browser flow, not just unit tests,
for browser features. Onboarding docs had drifted AdsPower-centric while the repo defaulted to
the proxy driver — a layman would have stranded at the paywall; now driver-aware end to end
(SETUP + doctor + .env.example + preflight).

---

## Suggested entry format

```
## YYYY-MM-DD — one-line summary of the session

**Done:** what shipped (tools built, tests passing, workflows updated).
**In progress:** what is partially built and where it stands.
**Blocked:** anything waiting on credentials, account warm-up, rate limits, or a
  human decision.
**Next:** the obvious next step for the following session.
**Retro / system-health:** what broke or felt manual this session, and the
  workflow/tool change it implies (or "none"). This is the self-improvement hook
  — run `workflows/self_improve.md` to turn a recurring snag into a committed
  fix instead of re-hitting it next session.
```

## Pipeline at a glance

The phases (see `workflows/README.md` for the routing table):

1. **build_master_profile** — parse your CVs (`data/profile/`) → `profile/master_profile.json`.
2. **scrape_jobs** — `config/search.yaml` → deduped job list (`.tmp/jobs_raw.json`).
3. **match_and_score** — fetch JDs, extract keywords, score against the profile.
4. **tailor_application** — render a tailored CV + cover letter per chosen role.
5. **track_application** — upsert + colour the Google Sheet tracker.
6. **fill_application** *(optional)* — fill the employer form + attach the PDFs. Static
   forms: two-pass (`form_extract_fields` → `form_fill_fields`). SPA/SuccessFactors: live
   attach-and-fill (`apply_session` → `form_autofill_live`). Never submits — the human does.

## Invariants (do not break)

- **Prepare, never auto-submit.** The agent stages materials; the human sends them.
- **No fabrication.** Only re-frame real experience from `profile/master_profile.json`.
- **Secrets stay in `.env` / `credentials.json`** (both gitignored). Never commit
  real sheet IDs, service-account keys, profile IDs, or contacts.

Onboarding (wiring the repo to your own accounts and profile) lives in
[`SETUP.md`](SETUP.md); the rolling session log is private in `HANDOFF.local.md`.
