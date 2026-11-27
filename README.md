# JobApp (WAT)

A harness for running an LLM agent against a real, messy, long-running task, and
for deciding when to refuse its output.

The task here is preparing job applications, chosen because it is unforgiving:
every claim is checkable, a single invented fact is disqualifying, and the work
runs for months rather than a session. **By hard rule the system never submits
anything.** It prepares, it gates, and a human sends.

The interesting problem is not the applications. It is what it takes to make an
agent's work trustworthy enough to send under your own name: 65 deterministic
Python tools behind a documented flag-and-exit-code contract, 9 shared library
modules, 12 markdown SOPs, over 860 tests, and a set of gates that refuse the agent's
output when it fails one.

That separation is the **WAT framework** (Workflows, Agents, Tools):

- **Workflows** (`workflows/`) — markdown SOPs describing each process end-to-end.
- **Agents** — Claude Code, reading workflows and orchestrating execution. All
  judgment (which jobs fit, cover-letter prose, which real CV bullets to surface)
  lives here, never inside a tool.
- **Tools** (`tools/`) — Python scripts that parse, score, render, and write to
  Google Sheets. Deterministic, testable, no LLM calls.

Probabilistic reasoning and deterministic execution are kept apart on purpose. If
each step of a five-step chain is 90% reliable, the chain is 59% reliable; moving
execution into code that either works or raises is what makes a long task
survivable.

## The gates, which are the point

The agent cannot talk its way past any of these. Each is a tool that exits
non-zero:

- A **truth gate** refuses any claim in a CV or letter that is not evidenced in
  the source profile. It is never satisfied by editing the profile to match.
- A **`PreToolUse` hook** blocks the agent from doing execution inline instead of
  through a tool, so the deterministic path cannot be quietly bypassed.
- A **leak gate** scans every tracked file against a denylist held outside the
  repository, and runs again in `pre-commit` and `commit-msg`.
- Nine further checks on each generated document (fit, placeholders, tone,
  specificity, job-description match), with hard failures separated from advisory
  ones so the distinction cannot erode.

Recurring mistakes get a test or a tool that refuses, never a note in a prompt.
[`HANDOFF.md`](HANDOFF.md) is the changelog of what broke and what was built in
response.

**New here? Start at [`SETUP.md`](SETUP.md)**, then run `python tools/doctor.py`
to verify your setup. See [`CLAUDE.md`](CLAUDE.md) for the full architecture and
conventions, and [`workflows/README.md`](workflows/README.md) for the routing
table, pipeline chain, and anti-patterns.
[`docs/landscape.md`](docs/landscape.md) sets this against the AI
job-application products on the market and argues for the design principles
above, chiefly that a tool which cannot show you what it sent is a liability.

## Why it never submits

Mass submission is the thing this repo is built against, not toward. The
auto-apply products it is measured against in
[`docs/landscape.md`](docs/landscape.md) report 1-6% callback rates, send the
same CV regardless of geography or seniority, and cannot show the applicant what
went out in their name. Volume is not the constraint worth optimising: employers
now average 254 applications per posting, and the scarce thing is an application
that is true and specific.

So the pipeline stops one step short. It finds roles, scores them against a real
profile, prepares the documents, fills the employer's form, and then hands over.
A human reads it and sends it. That also keeps account-ban and error risk near
zero, but the reason is the first one.

## Hard rule — no fabrication

CV/cover-letter generation only re-frames, re-orders, and surfaces keywords for
experience the user **actually has** (from `profile/master_profile.json`). It
never invents skills, titles, dates, or achievements. Truthful presentation, not
invention. Gaps are surfaced to the user, never filled, and a truth failure is
never resolved by editing the profile to match the document.

## First-time setup

Full, step-by-step onboarding (Google service-account creation, browser driver,
profile build, search config, troubleshooting) is in **[`SETUP.md`](SETUP.md)**.
The short version:

1. `python3 -m venv .venv && source .venv/bin/activate`
2. `pip install -r requirements.txt && playwright install chromium`
3. `cp .env.example .env`, then fill the browser-driver + Google Sheets values
   (SETUP.md §1-3). The default driver is proxy-Playwright.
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
                #   root; 1_pending/ = not yet applied, 2_active/ = applied and live,
                #   3_closed/ = finished. Placement follows the tracker Status.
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
