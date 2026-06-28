# SETUP — make this agent yours

This repo is wired to its original owner's accounts, profile, and taste. The
pipeline and `tools/` are generic; the items below are **personal and must be
replaced before the agent produces anything useful for you.**

> **The fast path:** do steps 0–8 below, then run `python tools/doctor.py`. It
> checks every step deterministically and prints the exact fix for anything still
> missing. When `doctor` says READY, run the pipeline. (For the live-scrape leg,
> also run `python tools/scraping/preflight_check.py --check-linkedin`.)

This is onboarding only. Day-to-day session state lives in
[`HANDOFF.md`](HANDOFF.md); architecture and conventions in
[`CLAUDE.md`](CLAUDE.md); intent→workflow routing in
[`workflows/README.md`](workflows/README.md).

---

## 0. Environment

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && playwright install chromium
```

## 1. Secrets & accounts (`.env`)

```bash
cp .env.example .env       # .env is gitignored — never commit real values
```

Fill every blank. `.env`, `credentials.json`, `token.json` are all gitignored —
keep them that way. What each value is and where to get it is in steps 2–3.

## 2. Google service-account + tracker sheet

The tracker is a Google Sheet written by a **service account** (a robot Google
identity), not your personal login. One-time setup:

1. **Create the service account & key** (Google Cloud Console):
   - Go to <https://console.cloud.google.com> → create or pick a project.
   - **APIs & Services → Library →** enable **Google Sheets API**.
   - **APIs & Services → Credentials → Create credentials → Service account.**
     Name it anything; no roles needed.
   - Open the new service account → **Keys → Add key → Create new key → JSON.**
     A `.json` downloads. Save it as `credentials.json` in the repo root.
   - `GOOGLE_APPLICATION_CREDENTIALS` in `.env` already points at
     `credentials.json` (relative paths resolve from the repo root).
2. **Create the tracker sheet:** a new Google Sheet, tab named **`Tracker v2`**
   (matches `JOB_TRACKER_TAB`).
3. **Share it with the robot:** open `credentials.json`, copy the `client_email`
   (looks like `…@….iam.gserviceaccount.com`), and **Share** the sheet with that
   address as **Editor**. `python tools/doctor.py` prints this email for you.
4. **Put the sheet id in `.env`:** from the URL
   `…/spreadsheets/d/<THIS_IS_THE_ID>/edit` → `JOB_TRACKER_SHEET_ID=<id>`.
5. **Seed the header & dropdowns:** the column layout is `COLUMNS` in
   `tools/_sheets.py`. The first upsert seeds the header automatically
   (`ensure_header`); then set the Status dropdown with
   `python tools/tracker/set_status_validation.py` and recreate the Sector list
   to taste. Row-colour and Sector conventions are the owner's preference —
   adjust them; they live in agent memory, not the code.

## 3. AdsPower profile (only needed for scraping)

Scraping runs through **AdsPower**, an anti-detect browser, so a logged-in
LinkedIn session isn't run from a raw automated browser that boards flag.

1. Install AdsPower and **enable the Local API** (desktop app → **Settings →
   Local API**). Put the API URL (default `http://local.adspower.net:50325`) and
   the **API key** in `.env` (`ADSPOWER_LOCAL_API_URL`, `ADSPOWER_API_KEY`).
2. Create a browser profile, attach a **residential proxy** to it, and **log into
   LinkedIn** inside that profile by hand once (so there's a real session).
3. Copy the profile's **id** (`user_id`, shown next to the profile name) into
   `ADSPOWER_JOBAPP_PROFILE_ID`.
4. Verify the live leg: `python tools/scraping/preflight_check.py --check-linkedin`.

(The repo has `tools/scraping/create_profile.py` to script profile creation; see
`workflows/scrape_jobs.md` → "One-time profile setup".)

## 4. Build YOUR profile

`profile/master_profile.json` is the source of truth every downstream phase reads
— scoring and tailoring are only as honest as this file. The committed
`profile/master_profile.sample.json` is a **redacted placeholder**; nothing is
truly yours until you replace it.

1. Drop your real CVs / experience docs (`.pdf`, `.docx`) in `data/profile/`
   (gitignored).
2. Run the **build_master_profile** workflow — it extracts text deterministically
   (`tools/profile/parse_documents.py`) and the agent synthesises the JSON.
3. The real `profile/master_profile.json` is gitignored. If you'd rather write it
   by hand, `cp profile/master_profile.sample.json profile/master_profile.json`
   and edit. Required fields (see `tools/_schemas/profile.json`):
   `name`, `tracks`, `summary`, `skills`, `experience`, `keywords`. `keywords` is
   the flat, lower-cased surface `score_match.py` overlaps JDs against, so keep it
   honest and complete.

## 5. Your application-form answers (`profile/application_answers.json`)

Only needed for the **auto-apply** leg (`fill_application`), which fills employer
web forms and uploads your tailored CV/cover letter. This file holds the recurring
discrete answers the master profile doesn't carry — street address, LinkedIn /
portfolio URLs, notice period, default salary expectation, sponsorship = no, and
"prefer not to say" EEO defaults.

```bash
cp profile/application_answers.sample.json profile/application_answers.json
```

Then edit it with your real values. `application_answers.json` is **gitignored**
(it holds PII); only the redacted `application_answers.sample.json` is committed.
A blank field is never fabricated — the fill tool skips it and reports it, and you
complete it in the form yourself. Resolution order when filling a field:
per-application `overrides` > `application_answers.json` > `master_profile.json`.

## 6. Your search targets (`config/search.yaml`)

Replace the shipped (owner's) targets with your own:

- `searches` — a list of `{query, location}` pairs; keep each query tight (one
  role family) for cleaner results than a kitchen-sink OR query.
- `boards` — which adapters to run (`linkedin`, `indeed`, `dezeen`). LinkedIn /
  Indeed are query-driven; Dezeen is location-driven (ignores `searches`).
- `instagram_accounts` — handles of studios that post hiring only on IG; **verify
  each handle on instagram.com** (a wrong handle silently yields 0 posts).
- `filters` — `exclude_title` (drop titles containing these), `location_allow`
  (substring allow-list; empty = keep all), `max_age_days`.
- `pages_per_search` — pages per board per search (~25 jobs/page).

## 7. Your voice, rules & look

- **Writing rules, salary bands, target tracks, tracker conventions** live in the
  agent's **per-user memory** (`~/.claude/.../memory`), which does NOT ship with
  this repo. On first run, tell the agent your own rules and it will record them;
  otherwise brief it each session.
- **CV look:** `tools/render_cv_pdf.py` renders via system Google Chrome in
  Helvetica Neue; the name letterhead uses a display font aliased `Color Basic`.
  Point `CV_DISPLAY_FONT` at your own `.otf`/`.ttf` to change it (unset = falls
  back to Helvetica Neue). For margins/sizing/colour, edit the inline CSS in
  `render_cv_pdf.py` / `render_letter_pdf.py`.

## 8. What stays (do not personalise away)

The WAT invariants (full list in `workflows/README.md`):
**prepare-never-submit, no fabrication, secrets out of git, execution through
`tools/`** (the `.claude/hooks/wat_guard.py` hook enforces the last one).

---

## Run the pipeline

```
build_master_profile → scrape_jobs → match_and_score → tailor_application → track_application
                                                                          ↘ fill_application (optional)
```

Don't start a later phase before its predecessor's output exists. After
`tailor_application` produces the CV/cover-letter package, **fill_application** can
auto-fill the employer's web form and upload both PDFs — it fills and uploads only,
never submits. The human reviews `output/`, verifies the filled form, and submits
every application — the agent never does.

---

## Troubleshooting / FAQ

| Symptom | Cause → fix |
|---|---|
| `doctor.py`: **Python deps importable ❌** | venv not active or deps not installed → `source .venv/bin/activate && pip install -r requirements.txt && playwright install chromium` |
| `doctor.py`: **service-account key ❌ "not a service-account key"** | you downloaded an OAuth *client secret*, not a service-account key → redo step 2.1 (Service account → Keys → JSON) |
| Sheet check **403 / PERMISSION_DENIED** | the sheet isn't shared with the robot → Share it (Editor) with the `client_email` doctor printed |
| Sheet check **404** | wrong id → `JOB_TRACKER_SHEET_ID` must be the `/d/<ID>/edit` segment, not the whole URL |
| Tracker writes all append as new (no updates) | links don't match existing rows byte-for-byte (tracking params differ) → normalise links upstream, or merge the dup manually |
| `doctor.py`: **profile is the sample** | you haven't built your profile → drop CVs in `data/profile/` and run build_master_profile |
| `preflight_check.py`: **AdsPower Local API unreachable** | desktop app closed or Local API off → open AdsPower, Settings → Local API |
| `preflight_check.py`: **LinkedIn session** redirects to login/authwall | the profile got logged out → open the AdsPower profile and log into LinkedIn by hand again |
| `doctor.py`: **application_answers is yours ⚠️** | only needed for fill_application → `cp profile/application_answers.sample.json profile/application_answers.json` and fill your real values |
| `fill_application`: tool errors **"ADSPOWER_JOBAPP_PROFILE_ID required"** | a live fill needs the visible AdsPower window so you can verify + submit → set the profile id in `.env` (same one as scraping) |
| `fill_application`: many fields land in **SKIPPED** | unmapped/blank/custom-widget fields → add patterns to `config/form_field_map.yaml`, fill blanks in `application_answers.json`, or complete them by hand in the open form |
| Profile build: **empty extraction** | wrong `--only` filenames or unreadable files → check the SKIPPED log the parser prints |
| Profile build: **PDF yields no text** | it's image-only (scanned/portfolio) → can't be parsed as text; note the gap, don't invent |

When in doubt, run `python tools/doctor.py` — it re-checks the whole setup and
names the next fix.
