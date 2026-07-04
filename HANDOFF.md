# HANDOFF — session-to-session catch-up

> Read this before making changes. Append the latest state at the top.

This file is the rolling log that lets a fresh agent session pick up where the
last one left off. Keep entries short, newest-first, and focused on **state**
(what is done, what is in progress, what is blocked) rather than narration.

**New here? This is not the onboarding doc** — see [`SETUP.md`](SETUP.md) to wire
the repo to your own accounts/profile, then `python tools/doctor.py` to verify.
This file is for ongoing session state only.

Your own working notes are private: keep them in `HANDOFF.local.md` (gitignored)
if they contain names, contacts, sheet IDs, or other personal data. Commit only
generic, shareable status here.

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
