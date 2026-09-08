# JobApp (WAT)

An autonomous job-application engine — scrape job boards through an anti-detect
browser, match listings to the user's real profile, prepare a targeted cover
letter + ATS-optimised CV per role, and auto-fill the employer's application form
(never submitting) — driven by the **WAT framework** (Workflows, Agents, Tools).

- **Workflows** (`workflows/`) — markdown SOPs describing each process end-to-end.
- **Agents** — Claude Code, reading workflows and orchestrating execution. All
  judgment (which jobs fit, cover-letter prose, which real CV bullets to surface)
  lives here, never inside a tool.
- **Tools** (`tools/`) — Python scripts that scrape, parse, score, render, and
  write to Google Sheets. Deterministic, testable, no LLM calls.

**New here? Start at [`SETUP.md`](SETUP.md)**, then run `python tools/doctor.py`
to verify your setup. See [`CLAUDE.md`](CLAUDE.md) for the full architecture and
conventions, [`workflows/README.md`](workflows/README.md) for the routing table,
pipeline chain, and anti-patterns, and [`HANDOFF.md`](HANDOFF.md) for the
system changelog: what broke in the framework and what was changed. See
[`docs/landscape.md`](docs/landscape.md) for how this repo compares to the AI
job-application products on the market and the design principles that follow.

## Operating principle — prepare, never auto-submit

The agent finds jobs and prepares materials for the user's review. It **never
submits an application**. This keeps account-ban and error risk low and the human
in the loop on every send.

## Hard rule — no fabrication

CV/cover-letter generation only re-frames, re-orders, and surfaces keywords for
experience the user **actually has** (from `profile/master_profile.json`). It
never invents skills, titles, dates, or achievements. ATS keyword matching =
truthful presentation, not invention. Gaps are surfaced to the user, never filled.

## First-time setup

Full, step-by-step onboarding (Google service-account creation, AdsPower profile,
profile build, search config, troubleshooting) is in **[`SETUP.md`](SETUP.md)**.
The short version:

1. `python3 -m venv .venv && source .venv/bin/activate`
2. `pip install -r requirements.txt && playwright install chromium`
3. `cp .env.example .env`, then fill AdsPower + Google Sheets values (SETUP.md §1–3).
4. Drop your CVs in `data/profile/` and build your profile (SETUP.md §4).
5. **Verify everything:** `python tools/doctor.py` — it checks each step and prints
   the exact fix for anything missing. For the live-scrape leg, also run
   `python tools/scraping/preflight_check.py --check-linkedin`.

## Repo layout

```
config/         # search.yaml — what jobs to look for
data/profile/   # YOUR past CVs / applications (gitignored) — input to the profile builder
profile/        # master_profile.json — agent-synthesised source-of-truth (gitignored;
                #   master_profile.sample.json is the committed redacted example)
                #   application_answers.json — form-fill PII (gitignored; .sample committed)
templates/      # CV template(s)
tools/          # Python scripts (deterministic execution); _*.py are shared helpers
  _schemas/     # JSON shapes for job / profile / match / form_map / answers
  apply/        # auto-apply: form_extract_fields.py (scrape form) + form_fill_fields.py (fill+upload)
workflows/      # Markdown SOPs (the instructions agents read). Start at README.md
output/         # Prepared CV + cover letter per job (gitignored). Masters at the
                #   root; pending/ = not yet applied (the folder you browse),
                #   sent/ = everything else. Placement follows the tracker Status.
tests/          # pytest, mirrors tools/ layout
.tmp/           # Disposable intermediates (scraped HTML/JSON)
CLAUDE.md       # Agent instructions — read first
SETUP.md        # New-user onboarding — wire the repo to your own accounts/profile
HANDOFF.md      # De-identified system changelog — read before changes
```

Health check: `python tools/doctor.py` validates the whole setup (deps, secrets,
sheet access, profile) and names the next fix.

Deliverables live in the cloud: the **job tracker** is a Google Sheet
(`Tracker v2` tab). Prepared CV/cover-letter files live locally under `output/`.
Everything in `.tmp/` is disposable.
