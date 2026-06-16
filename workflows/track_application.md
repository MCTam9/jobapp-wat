# Workflow: track_application

## Objective
Write jobs into the **Tracker v2** tab of the Google Sheet, deduped by link, so
the tracker stays the single source of truth for the job search. Used at two
points: after scraping (record new finds as `New`) and after preparing an
application (update status + match score + file paths).

## When to use
- "Add these jobs to my tracker", "log this application", "update the sheet".
- As the final step of the pipeline chain (after `tailor_application`).

## Do NOT use for
- Rebuilding the tracker structure — that was a one-off
  (`tools/tracker/migrate_sheet1_to_v2.py`, run-once, do not re-run).
- Deleting rows or editing `Sheet1` (the untouched source of record).

## Tools
| Tool | Role |
|---|---|
| `tools/tracker/sheets_upsert_job.py` | Insert new (at TOP, newest-first) / update existing rows by link |
| `tools/tracker/sheets_set_status.py` | Set one row's Status + Applied date + fill COLOUR by link |
| `tools/_sheets.py` | Shared service-account client + pure row/plan helpers |

## Required inputs
| Input | Source | Notes |
|---|---|---|
| jobs JSON | `.tmp/jobs_raw.json` (scraper) or a hand-built file | List of jobs or `{"jobs": [...]}`; see `tools/_schemas/job.json` |
| `JOB_TRACKER_SHEET_ID` | `.env` | Already defaulted to the live tracker |
| `credentials.json` | service-account key | Shared with the sheet as Editor |

## Steps
1. Confirm the input JSON exists and is shaped per `tools/_schemas/job.json`.
2. **Dry-run first** to preview append/update counts:
   ```bash
   python tools/tracker/sheets_upsert_job.py --input .tmp/jobs_raw.json --dry-run
   ```
3. If the plan looks right, run for real (drop `--dry-run`). New finds default to
   `Status = New`; pass `--status` to override.
4. To enrich an existing row after preparing an application, build a small JSON
   with the same `link` plus the fields to update (`status`, `match_score`,
   `cv_version`, `cover_letter`, `applied`) and upsert again — matching links
   update in place.
5. **To change Status + row colour** (e.g. the user applied, or a role closed), use
   the dedicated tool — NOT ad-hoc Sheets API calls:
   ```bash
   python tools/tracker/sheets_set_status.py --company AECOM \
       --position "AI Solution Engineer" --status Applied --applied 2026-06-12
   ```
   Colour follows Status by convention (see memory `tracker-color-convention`):
   **new = white, applied = yellow, rejected = red, closed/withdrawn = grey.**
   `rejected` is its OWN setting — use it when *they* turn us down; it is NOT the
   same as `closed` (role no longer open) or `withdrawn` (we pulled out), which
   stay neutral grey. Dead rows are always kept, never deleted. Pass `--link`
   instead of company/position for an unambiguous match; `--dry-run` to preview.

   ```bash
   python tools/tracker/sheets_set_status.py --company WSP \
       --position "Digital Engineer" --status Rejected
   ```

## Recovery
- **403 / permission denied** → the sheet isn't shared with the service account's
  `client_email`, or the wrong `--sheet-id`. Re-share as Editor.
- **Everything appended as new (no updates)** → links don't match existing rows
  byte-for-byte (tracking params differ). Normalise the link upstream or accept
  the dup and merge manually.
- **Wrong tab** → pass `--tab "Tracker v2"`; default comes from `$JOB_TRACKER_TAB`.

## What this does NOT do
No status judgment, no scoring, no submitting. It only writes rows the agent/user
decided on. Upserts are non-destructive (append/update only).

## Status (2026-06-12)
Built. Pure helpers unit-tested in `tests/`. Live writes verified against the
tracker via the service account.
