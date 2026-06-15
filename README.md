# JobApp (WAT)

An autonomous job-application engine — scrape job boards through an anti-detect
browser, match listings to the user's real profile, and prepare a targeted cover
letter + ATS-optimised CV per role — driven by the **WAT framework** (Workflows,
Agents, Tools).

- **Workflows** (`workflows/`) — markdown SOPs describing each process end-to-end.
- **Agents** — Claude Code, reading workflows and orchestrating execution. All
  judgment (which jobs fit, cover-letter prose, which real CV bullets to surface)
  lives here, never inside a tool.
- **Tools** (`tools/`) — Python scripts that scrape, parse, score, render, and
  write to Google Sheets. Deterministic, testable, no LLM calls.

See [`CLAUDE.md`](CLAUDE.md) for the full architecture and conventions. See
[`workflows/README.md`](workflows/README.md) for the routing table, the pipeline
chain, and anti-patterns. See [`HANDOFF.md`](HANDOFF.md) before making changes.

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

1. **Create a virtualenv**: `python3 -m venv .venv && source .venv/bin/activate`
2. **Install deps**: `pip install -r requirements.txt && playwright install chromium`
3. **AdsPower**: enable Local API (desktop app → Settings → Local API). Note the
   API key and the profile id (`user_id`) of the proxy-backed, LinkedIn-logged-in
   profile.
4. **Google Sheets**: a service-account JSON key at `credentials.json`; share the
   tracker sheet with its `client_email` (Editor).
5. **Copy `.env.example` to `.env`** and fill in the AdsPower + Sheets values.
6. **Drop your CVs / past applications** into `data/profile/` (gitignored), then
   build your profile (see `workflows/build_master_profile.md`). Your real
   `profile/master_profile.json` is gitignored; a redacted
   `profile/master_profile.sample.json` shows the expected shape — copy it to
   `profile/master_profile.json` and fill it in if you prefer to write it by hand.

## Repo layout

```
config/         # search.yaml — what jobs to look for
data/profile/   # YOUR past CVs / applications (gitignored) — input to the profile builder
profile/        # master_profile.json — agent-synthesised source-of-truth (gitignored;
                #   master_profile.sample.json is the committed redacted example)
templates/      # CV template(s)
tools/          # Python scripts (deterministic execution); _*.py are shared helpers
  _schemas/     # JSON shapes for job / profile / match
workflows/      # Markdown SOPs (the instructions agents read). Start at README.md
output/         # Prepared CV + cover letter per job (gitignored)
tests/          # pytest, mirrors tools/ layout
.tmp/           # Disposable intermediates (scraped HTML/JSON)
CLAUDE.md       # Agent instructions — read first
HANDOFF.md      # Session-to-session catch-up — read before changes
```

Deliverables live in the cloud: the **job tracker** is a Google Sheet
(`Tracker v2` tab). Prepared CV/cover-letter files live locally under `output/`.
Everything in `.tmp/` is disposable.
