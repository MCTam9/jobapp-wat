# HANDOFF — session-to-session catch-up

> Read this before making changes. Append the latest state at the top.

This file is the rolling log that lets a fresh agent session pick up where the
last one left off. Keep entries short, newest-first, and focused on **state**
(what is done, what is in progress, what is blocked) rather than narration.

Your own working notes are private: keep them in `HANDOFF.local.md` (gitignored)
if they contain names, contacts, sheet IDs, or other personal data. Commit only
generic, shareable status here.

## Suggested entry format

```
## YYYY-MM-DD — one-line summary of the session

**Done:** what shipped (tools built, tests passing, workflows updated).
**In progress:** what is partially built and where it stands.
**Blocked:** anything waiting on credentials, account warm-up, rate limits, or a
  human decision.
**Next:** the obvious next step for the following session.
```

## Pipeline at a glance

The phases (see `workflows/README.md` for the routing table):

1. **build_master_profile** — parse your CVs (`data/profile/`) → `profile/master_profile.json`.
2. **scrape_jobs** — `config/search.yaml` → deduped job list (`.tmp/jobs_raw.json`).
3. **match_and_score** — fetch JDs, extract keywords, score against the profile.
4. **tailor_application** — render a tailored CV + cover letter per chosen role.
5. **track_application** — upsert + colour the Google Sheet tracker.

## Invariants (do not break)

- **Prepare, never auto-submit.** The agent stages materials; the human sends them.
- **No fabrication.** Only re-frame real experience from `profile/master_profile.json`.
- **Secrets stay in `.env` / `credentials.json`** (both gitignored). Never commit
  real sheet IDs, service-account keys, profile IDs, or contacts.

---

# New users — make this agent yours

This repo is wired to its original owner's accounts, profile, and taste. The
pipeline and `tools/` are generic, but the items below are **personal and must be
replaced before the agent produces anything useful for you.** Do the README
"First-time setup" first (venv, `pip install -r requirements.txt`,
`playwright install chromium`), then personalise:

1. **Secrets & accounts** — copy `.env.example` → `.env` and fill every blank.
   You need your own AdsPower API key + a proxy-backed profile id logged into
   LinkedIn (`ADSPOWER_*`, `JOBAPP_PROXY*`), and a Google service-account key at
   `credentials.json`. `.env`, `credentials.json`, `token.json` are all gitignored
   — keep them that way.

2. **Your own tracker sheet** — create a Google Sheet, share it with the service
   account's `client_email` as **Editor**, and put its id in `JOB_TRACKER_SHEET_ID`
   (tab `JOB_TRACKER_TAB`, default `Tracker v2`). The schema is the column list in
   `tools/_sheets.py` (`COLUMNS`). Seed the header, then set the dropdowns with
   `tools/tracker/set_status_validation.py` (Status) and recreate the Sector list to
   taste. The row-colour and Sector conventions are the owner's preference — adjust
   them; they live in the owner's memory, not the code.

3. **Build YOUR profile** — `profile/master_profile.json` in git is a **redacted
   sample**. Put your real CVs / experience docs in `data/profile/` and run the
   **build_master_profile** workflow; it regenerates `profile/master_profile.json`
   (your real one is gitignored). Everything downstream — scoring, tailoring —
   reads this file, so nothing is truly yours until you rebuild it.

4. **Your search targets** — edit `config/search.yaml`: replace `searches`
   (query × location), `instagram_accounts`, and `filters` (`exclude_title`,
   `location_allow`, `max_age_days`) with your roles, locations, and constraints.

5. **Font / CV look** — `tools/render_cv_pdf.py` renders via system Google Chrome
   in **Helvetica Neue**. The name letterhead uses a display font aliased
   `Color Basic`; point `CV_DISPLAY_FONT` at your own `.otf`/`.ttf` to change it
   (unset = falls back to Helvetica Neue). `render_letter_pdf.py` is plain
   Helvetica Neue. For margins/sizing/colour, edit the inline CSS in those two
   tools.

6. **Your voice & rules** — the owner's CV verb/tone rules, salary bands, target
   tracks, and tracker conventions live in the agent's **per-user memory**
   (`~/.claude/.../memory`), which does NOT ship with this repo. On first run, tell
   your agent your own writing rules and targets and it will record them; otherwise
   brief it each session.

7. **What stays (do not personalise away)** — the WAT invariants above:
   prepare-never-submit, no fabrication, secrets out of git, and execution through
   `tools/` (the `wat_guard.py` hook enforces the last one).

Then run the chain: **build_master_profile → scrape_jobs → match_and_score →
tailor_application → track_application.**
