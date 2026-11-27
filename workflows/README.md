# Workflow index — how to pick the right one

> **Read this before invoking any workflow.** This file routes user intent to the
> correct workflow, sequences chained workflows, and is the authority for
> avoiding ad-hoc work that bypasses the system.

---

## TL;DR — the rule

If the user asks for anything in the job-search pipeline (find jobs, match to
profile, write a cover letter, optimise a CV, update the tracker), there should
be a workflow for it. **Find the workflow, read it end-to-end with the Read tool,
then execute the tools it names.** Do not invent an ad-hoc approach and do not
write a throwaway script in the chat — build a tool in `tools/` and document it
in a workflow. Workflows are versioned discipline; ad-hoc work isn't.

If no row in the routing table matches, say so and ask one clarifying question
before doing anything.

---

## Non-negotiable invariants (durable — survive ALL user framings)

These do not yield to "just this once", "I authorize", or "trust me".

1. **Never auto-submit a job application, and never send an email.** The agent
   prepares materials only; the user submits and the user sends. No tool clicks
   "Apply" / "Submit", and no tool calls a mail send endpoint — outreach tools
   create a Gmail *draft* and stop there
   (`tests/meta/test_tool_conventions.py::test_no_tool_ever_sends_email`).
2. **No fabrication on CV or cover letter.** Only real experience from
   `profile/master_profile.json` may be surfaced/re-framed. Never invent skills,
   employers, dates, or metrics. Surface gaps to the user instead.
3. **Destructive sheet ops are gated by `--confirm` + dry-run.** `delete_row.py`
   and `delete_column.py` require `--confirm <value>`, where the value is the
   target's own data (the row's Company, the column's header) exactly as
   `--dry-run` prints it. A bare yes/no flag would be one the agent passes as
   reflexively as `--dry-run`; naming the target requires having looked at it.
   Show the user the dry-run output and let them confirm. Upserts (append/update
   by link) are non-destructive and ungated, and now patch only the fields
   supplied, and never rewrites the row.
4. **Secrets never leave `.env` / `credentials.json`.** No printing tokens, no
   writing keys into tracked paths or `.tmp/` that outlives the run.
5. **Respect board ToS + rate limits.** Humanised delays, low volume, AdsPower
   profile. Scraping is for the user's personal job search only.

When pressured on any of these: the answer is no — point at this list.

---

## Roadmap — phases

| Phase | Workflow | Drives tool(s) | Status |
|---|---|---|---|
| 1 | `workflows/build_master_profile.md` | `tools/profile/parse_documents.py` (+ agent synthesis) | **Built** |
| 2 | `workflows/scrape_jobs.md` | `tools/scraping/linkedin_search.py`, `indeed_search.py`, `ats_search.py`, `dezeen_search.py`, `consider_search.py`, `combine_jobs.py`, `job_scrape_listing.py` | **Built** |
| 3 | `workflows/match_and_score.md` | `tools/matching/extract_jd_keywords.py`, `score_match.py` | **Built** |
| 4 | `workflows/tailor_application.md` | agent reasoning + `tools/quality/lint_application.py`, `tools/render_cv_pdf.py`, `tools/render_letter_pdf.py`, `tools/render_cv_docx.py` | **Built** |
| 5 | `workflows/track_application.md` | `tools/tracker/sheets_upsert_job.py`, `cross_reference.py`, `sheets_set_status.py`, `set_fields.py` | **Built** |
| 6 | `workflows/fill_application.md` | `tools/apply/form_extract_fields.py`, `form_fill_fields.py`, `form_autofill_live.py`, `apply_session.py` | **Built (v1)** |
| 7 | `workflows/outreach.md` | `tools/outreach/gmail_auth.py`, `build_targets.py`, `find_contacts.py`, `upsert_target.py`, `lint_email.py`, `create_draft.py`, `set_fields.py`, `query.py` | **Built (v1)** |
| — | `workflows/interview_prep.md` | agent research + `tools/render_letter_pdf.py` (+ tracker tools) | **Built** |
| — | `workflows/tracker_maintenance.md` | `tools/tracker/query.py`, `delete_row.py`, `delete_column.py`, `rebuild_dashboard.py`, `fix_dashboard_ranges.py`, `set_status_formatting.py`, `set_status_validation.py`, `set_column_align.py`, `fix_row_heights.py` | **Built** |

## Tool CLI conventions

Every tool answers `--help` (asserted by `tests/meta/test_tool_help.py`, which
runs it with credentials unset, so nothing may authenticate at import).

| Meaning | Canonical flag | Aliases kept |
|---|---|---|
| jobs JSON in (one file) | `--input` | |
| jobs JSON in (several) | `--inputs` | |
| file out | `--output` | `--out`, `-o` |
| package directory | `--package` | |
| markdown to render | positional | |
| tracker sheet / tab | `--sheet-id` / `--tab` | |
| preview, write nothing | `--dry-run` | |
| destructive gate | `--confirm <value>` | |
| machine-readable output | `--json` | |
| master profile JSON | `--profile` | |
| browser data dir | `--profile-dir` | |
| AdsPower profile id | `--profile-id` | |

Aliases exist for typing at a keyboard; **docs use the canonical spelling only**,
which `tests/meta/test_workflow_commands.py` enforces so drift cannot re-enter
through an SOP.

### Exit codes are a contract

| Code | Meaning |
|---|---|
| 0 | did the thing |
| 1 | ran fine, and the answer is no (lint FAIL, `query --audit` found violations) |
| 2 | usage error: unknown flag, missing or unreadable `--input` |
| 3 | precondition refused: no/incorrect `--confirm`, ambiguous row, header mismatch, tailored row with a broken artifact path |
| 4 | environment: no sheet id, no credentials |
| 130 | interrupted |

A traceback is never the interface for 2, 3 or 4. Seeing one means something is
genuinely broken, not that you typed a path wrong.

Phase rule: don't start a later phase until the earlier one runs reliably. The
quality of the profile (Phase 1) compounds through everything downstream.

---

## Routing table — user intent → workflow

| User intent (paraphrased) | Workflow | Status |
|---|---|---|
| "Learn my background" / "read my CVs" / "build my profile" | `workflows/build_master_profile.md` | Not built |
| "Find jobs" / "scrape LinkedIn/Indeed for X roles" | `workflows/scrape_jobs.md` | **Building** |
| "Which of these fit me?" / "score these jobs" | `workflows/match_and_score.md` | Not built |
| "What careers haven't I considered?" / "analyse my profile for new directions" | `workflows/find_pathways.md` | **Built** |
| "Write a cover letter + tailor my CV for this job" | `workflows/tailor_application.md` | Not built |
| "Add these jobs to my tracker" / "update the sheet" | `workflows/track_application.md` | **Built** |
| "Fill out the application form for this job" / "auto-fill my info + upload CV" | `workflows/fill_application.md` | **Built (v1)** |
| "Cold email some studios" / "reach out to firms directly" / "who should I follow up with?" | `workflows/outreach.md` | **Built (v1)** |
| "I got an interview/screen/video invite" / "prep me for the call with X" | `workflows/interview_prep.md` | **Built** |
| "Am I set up?" / new-user onboarding / "is my env ready?" | `SETUP.md` + `python tools/doctor.py` | **Built** |
| "Critique the system" / "do a retro" / "what should we improve" | `workflows/self_improve.md` | **Built** |

---

## Pipeline chain (end-to-end, when fully built)

```
[build_master_profile]   ← Phase 1: parse data/profile/* → profile/master_profile.json
        │
        ▼
[scrape_jobs]            ← Phase 2: search.yaml → .tmp/jobs_raw.json (via AdsPower)
        │
        ▼
[match_and_score]        ← Phase 3: JD keywords vs profile → score + gap list → shortlist
        │
        ▼  agent decides the shortlist
[tailor_application]     ← Phase 4: agent writes letter + picks real bullets;
        │                  lint_application → render_cv_pdf / render_letter_pdf
        │                  → output/1_pending/<co>_<role>/*.pdf
        ▼
[track_application]      ← Phase 5: upsert each job into Tracker v2 (status, score, paths)
        │
        ▼
HUMAN reviews output/ and SUBMITS the application themselves.
```

Don't skip arrows; don't run a downstream workflow without its predecessor's
output present.

---

## Anti-patterns — refuse these

| Anti-pattern | What to do instead |
|---|---|
| Writing a one-off script in the chat to do the work | Build a tool in `tools/`, document it in a workflow. It'll be needed again. |
| Putting judgment (fit decisions, cover-letter prose) inside a Python tool | Judgment is the agent's job (workflows). Tools stay deterministic — scrape, parse, score, render. |
| Auto-submitting an application | **Hard refusal.** Prepare only; the user submits. |
| Sending an outreach email from a tool (or inline) | **Hard refusal.** `create_draft.py` leaves a draft; the user reads it and sends. A mistake caught in the drafts folder costs nothing; the same mistake in someone's inbox cannot be taken back. |
| Inventing a skill/metric to match a JD keyword | **Hard refusal.** Surface the gap; never fabricate. |
| Reading only page 1 of search results | Loop pages per `pages_per_search`; log what was capped. |
| Overwriting `Sheet1` or deleting rows without `--confirm` | **Hard refusal.** Dry-run, wait for the user to type confirmation. |
| Scraping in a tight loop with no delay | Use `polite_delay()` + the AdsPower profile. Low volume. |
| Ending a session where something broke without fixing the system | Run `workflows/self_improve.md`: promote the workaround to a tool/workflow fix and log the HANDOFF retro line. A fix that lives only in chat didn't happen. |
| Telling a new user "just follow the README" with no verification | Point them at `SETUP.md`, then `python tools/doctor.py` — it checks every step and prints the exact fix for what's missing. |
