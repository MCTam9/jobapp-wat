# HANDOFF — session-to-session catch-up

> Read this before making changes. Append the latest state at the top.

This file is the rolling log that lets a fresh agent session pick up where the
last one left off. Keep entries short, newest-first, and focused on **state**
(what is done, what is in progress, what is blocked) rather than narration.

**New here? This is not the onboarding doc** — see [`SETUP.md`](SETUP.md) to wire
the repo to your own accounts/profile, then `python tools/doctor.py` to verify.
This file is for ongoing session state only.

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
