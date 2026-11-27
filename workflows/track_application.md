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
- Rebuilding the tracker structure. That was a one-off, now archived at
  `tools/_archive/migrate_sheet1_to_v2.py` and gated behind `--confirm MIGRATE`.
- Deleting rows: use `tools/tracker/delete_row.py` (see
  `workflows/tracker_maintenance.md`), never a bare edit. Never edit `Sheet1`,
  the untouched source of record.

## Tools
| Tool | Role |
|---|---|
| `tools/tracker/cross_reference.py` | **Dedup a scraped/new batch vs the tracker by link AND normalised company**; buckets applied/closed/in_tracker/new. Run this BEFORE presenting or upserting. |
| `tools/tracker/sheets_upsert_job.py` | Insert new (at TOP, newest-first) / update existing rows by link |
| `tools/tracker/sheets_set_status.py` | Set one row's Status + Applied date + fill COLOUR by link |
| `tools/tracker/set_fields.py` | Patch arbitrary cells on an existing row (sector, salary, notes…) by link/row |
| `tools/tracker/set_status_validation.py` | Tidy the Status dropdown list (Table column type) to the canonical set |
| `tools/tracker/set_status_formatting.py` | **Install/repair the native conditional-formatting rules that colour each row by its Status text.** This is what makes the colour follow Status *automatically* (dropdown edit, upsert, or `sheets_set_status`) — run it once, or re-run to self-heal missing statuses / clipped ranges. Idempotent. |
| `tools/tracker/set_column_align.py` | Force consistent horizontal alignment on a column (e.g. Salary → LEFT) |
| `tools/tracker/fix_dashboard_ranges.py` | **Self-heal the Dashboard** — re-point funnel/pivot formulas to the full `Tracker v2` data region if they've drifted. Run if the Dashboard looks stale. |
| `tools/tracker/rebuild_dashboard.py` | **Rebuild the whole Dashboard** (funnel with ALL statuses + rates + BY SOURCE/BY SECTOR pivots + legend), idempotent. Use if the layout is broken (e.g. a QUERY pivot shows `#REF!` because its spill collided with the legend). Legend lives in col D so the source pivot in col A can grow unbounded. |
| `tools/_sheets.py` | Shared service-account client + pure row/plan helpers |

## Required inputs
| Input | Source | Notes |
|---|---|---|
| jobs JSON | `.tmp/jobs_raw.json` (scraper) or a hand-built file | List of jobs or `{"jobs": [...]}`; see `tools/_schemas/job.json` |
| `JOB_TRACKER_SHEET_ID` | `.env` | Already defaulted to the live tracker |
| `credentials.json` | service-account key | Shared with the sheet as Editor |

## Steps
1. Confirm the input JSON exists and is shaped per `tools/_schemas/job.json`.
1b. **Dedup against the tracker FIRST (standing rule — never skip, never hand-roll).**
   For any scraped/new batch, run `cross_reference.py` before presenting or
   upserting. Link-dedup in `sheets_upsert_job.py` alone misses the same firm found
   via a different board (different link), so this also matches by company:
   ```bash
   python tools/tracker/cross_reference.py --input .tmp/jobs_raw.json --output .tmp/jobs_new.json
   ```
   Present / score / upsert the `new` (and any chosen `in_tracker`) bucket, not the
   raw batch. Spot-check marquee names by full name (it can't resolve acronyms, e.g.
   RSHP vs "Rogers Stirk Harbour"). **Do NOT reimplement this in an inline heredoc**
   — that reimplements tool logic and violates the WAT tool-vs-inline gate.
2. **Dry-run first** to preview append/update counts:
   ```bash
   python tools/tracker/sheets_upsert_job.py --input .tmp/jobs_raw.json --dry-run
   ```
3. If the plan looks right, run for real (drop `--dry-run`). New finds default to
   `Status = New`; pass `--status` to override.

   **STANDARD: every new row must have Sector + Salary populated — never blank.**
   Set them in the same logging pass (include `sector`/`salary` in the upsert JSON,
   or patch immediately after with `set_fields.py --link <url> sector=<code> salary=<value>`).
   - **Sector** (drop-down codes, judgment from the employer, NOT the role title):
     `A` architecture practice / `D` property developer / `I` real-estate
     investment & finance / `Tech` tech company (incl. proptech/fintech) /
     `Engineer` engineering consultancy / `Contractor` construction contractor /
     `Civil Service` government. Hybrids: `A/D`, `A/C`, `A/P`, `D/I`. (Full list in
     memory `tracker-sector-taxonomy`.)
   - **Salary**: use the JD's stated figure if present; if the JD gives none, write
     a London market estimate marked `(est.)` (e.g. `£30–35k (est.)`), or
     `Undisclosed`. Never leave blank.
   - **Alignment**: the Salary column is held LEFT-aligned so text estimates and
     bare figures line up. After a bulk log, run
     `set_column_align.py --header Salary --align LEFT` if any cell reverted.
4. To enrich an existing row after preparing an application, build a small JSON
   with the same `link` plus only the fields to update (`status`, `match_score`,
   `cv_version`, `cover_letter`, `applied`) and upsert again: matching links
   update in place, and an update PATCHES only the keys present. A key you omit
   is left alone; a key set to `""` is an explicit clear. (Until 2026-07-31 an
   update rewrote all 17 cells, so this exact instruction blanked Sector, Salary
   and Notes, and reset an `Applied` row to `New`, which repainted it white.)
   Pass `--replace-row` only when you deliberately want the whole row rewritten.

   **Artifact paths are validated.** `cv_version` / `cover_letter` must be
   `output/<1_pending|2_active|3_closed>/<Package>/<file>.pdf` (the state folder the row's Status implies) and must resolve to a real file. A tailored row
   that breaks this, or carries no `match_score`, is a HARD abort (exit 3); the
   escape hatch is `--allow-incomplete`. Blank Sector/Salary on a raw scraped row
   only warns, since the agent fills those in at triage; `--require-complete`
   promotes them to an abort.

   **A title-only score is never written.** If `has_jd` is false the score is
   dropped and never logged, so every Match Score in the tracker is JD-backed
   by construction. Re-score with the fetched JD (`match_and_score` step 3) to
   populate it; `--allow-title-only-score` overrides.

   **Tailor ⇄ Log are connected (bidirectional invariant).** Every role that has a
   tailored package under `output/1_pending/<Company>_<Role>/` MUST have a tracker row
   carrying its `cv_version` + `cover_letter` paths + `match_score`; and every
   tailored package must be logged (log those you tailored, and vice versa). When
   logging a tailored role, always populate those artifact cells so the row and the
   output folder reference each other. A staged package with no row, or a row whose
   CV Version / Cover Letter cells are blank despite a staged folder, is an
   inconsistency to reconcile. See `tailor_application.md` (step 4).
5. **To change Status + row colour** (e.g. the user applied, or a role closed), use
   the dedicated tool — NOT ad-hoc Sheets API calls:
   ```bash
   python tools/tracker/sheets_set_status.py --company AECOM \
       --position "AI Solution Engineer" --status Applied --applied 2026-06-12
   ```
   Colour follows Status by convention (see memory `tracker-color-convention`):
   **new = white, applied = yellow, rejected = red, closed/withdrawn = grey.**
   As of 2026-07-29 the row fill is enforced **automatically** by native
   conditional-formatting rules on the tab (`set_status_formatting.py`), so colour
   tracks Status no matter how it changes — including hand-edits to the dropdown and
   `sheets_upsert_job.py` writes, which the imperative fill in `sheets_set_status.py`
   never touched. That imperative fill still runs and is harmless (the CF rule wins on
   display for any matched status). If a status ever stops colouring, re-run
   `set_status_formatting.py` to reinstall the rules.
   `rejected` is its OWN setting — use it when *they* turn us down; it is NOT the
   same as `closed` (role no longer open) or `withdrawn` (we pulled out), which
   stay neutral grey. Dead rows are always kept, never deleted. Pass `--link`
   instead of company/position for an unambiguous match; `--dry-run` to preview.

   **A role the user reads and decides against is `Withdrawn`, never `Closed`.**
   The user's instruction, 2026-09-12, after three skips had been logged as Closed.
   The distinction is who ended it: `Closed` is the listing dying on its own (the
   advert pulled, the headcount gone), and `Withdrawn` is a decision we made.
   Logging a skip as Closed loses the only fact worth keeping, which is that he
   looked at it and said no, and it reads later as if the market closed the door.
   It also hides the decision from any count of what he turned down and why.
   Applies to every skip, including one with a finished package on disk.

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
- **Dashboard funnel/pivots look stale** (don't reflect newly-added rows) → a
  Dashboard formula's range start drifted below row 2. Because new jobs insert at
  the TOP of `Tracker v2`, any COUNTIF/COUNTA/QUERY starting below row 2 silently
  drops the newest rows. Fix: `python tools/tracker/fix_dashboard_ranges.py`
  (normalises every `'Tracker v2'!` reference back to row 2; `--dry-run` to preview).

## What this does NOT do
No status judgment, no scoring, no submitting. It only writes rows the agent/user
decided on. Upserts are non-destructive (append/update only).

## Status (2026-06-12)
Built. Pure helpers unit-tested in `tests/`. Live writes verified against the
tracker via the service account.
