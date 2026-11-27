# Workflow: tracker_maintenance

## Objective
Read the tracker, keep it internally consistent, and repair its structure when it
drifts. This is the home for every tracker tool that is not part of the
scrape → score → tailor → log pipeline.

## When to use
- "What's in the tracker?", "which roles haven't I applied to?", "find the row for X".
- Before presenting any shortlist (the standing cross-reference rule).
- A duplicate row needs removing, or the Dashboard/formatting has drifted.
- Periodically, to catch tracker↔`output/` drift before it misleads.

## Reading it (start here, always read-only)

```bash
python tools/tracker/query.py --status New --sector Tech
python tools/tracker/query.py --company "Smith & Newton" --json
python tools/tracker/query.py --missing sector,salary --columns company,position
```

**Never hand-roll inline Python against the sheet.** That bypasses the tool layer
CLAUDE.md requires, and piped through stdin it also loses `.env` resolution, so it
silently finds no sheet id unless run from the repo root. If `query.py` cannot
answer the question, extend it.

A query matching nothing exits 0: it ran correctly and the answer is "none".
`--require-match` turns an empty result into exit 1 when you are asserting.

## Auditing it

```bash
python tools/tracker/query.py --audit
python tools/tracker/query.py --audit --category artifact-format,artifact-missing
```

Categories:

| Category | Meaning |
|---|---|
| `artifact-format` | `cv_version`/`cover_letter` is not `output/<1_pending|2_active|3_closed>/<Package>/<file>.pdf` |
| `artifact-missing` | canonical path, but no such file on disk |
| `orphan-package` | a package in `output/` that no tracker row points at |
| `duplicate-package` | two near-identical package dirs; one is probably stale |
| `duplicate` | two rows sharing a link |
| `score` | a tailored row with no `match_score` |
| `status` | a status outside the canonical set |
| `blank` | Sector or Salary blank (see the standard in `track_application.md`) |

Exits 1 when anything is found, so it can gate a session-end check. `blank`
dominates the count on historical rows; use `--category` to see the rest.

## Keeping output/ in step with the tracker

Packages live in one of three folders, and the tracker's Status column decides
which. The filesystem is a projection of it, never a second source of truth.

| Folder | Statuses | Who reads it |
|---|---|---|
| `output/1_pending/` | New, Interested | the user: what to send next |
| `output/2_active/` | Applied, Interview, Offer | the user and the agent: what is live |
| `output/3_closed/` | Rejected, Ghosted, Withdrawn, Closed | the agent, via the tracker: the archive |

**Why three, not two (2026-11-25).** The old split was `pending/` and `sent/`,
and `sent/` meant "an employer received this". It grew to 174 packages, half of
them dead, so the live applications were buried in it. Worse, a role withdrawn
before sending had to stay in the pending folder, the one the user browses,
because it had never been sent. Whether an employer received a package is now the
`furthest_stage` column's job, so the folders only answer one question: is this
still live? `3_closed/` takes every finished role, sent or not.

The number prefixes are there for the file browser, which sorts alphabetically:
unnumbered, `active/` came first and the worklist came last. Numbered, the
folders read in the order a role moves through them.

```bash
python tools/tracker/sync_packages.py              # dry-run: the default
python tools/tracker/sync_packages.py --apply
```

Dry-run is the DEFAULT here, unlike the other tracker tools, because this is the
only one that moves ~100 directories per call. `--apply` is required to touch
anything. It is idempotent: the plan is recomputed from (disk, sheet) every run,
so a half-finished run just needs running again.

**Never move a package with `mv`.** That is an execution action under the WAT
gate, and `.claude/hooks/wat_guard.py` does not catch it, so the only thing
standing between a stray `mv` and a stranded tracker pointer is this instruction.

`query.py --audit` reports the drift this fixes: `misplaced-package` (folder state
disagrees with the row's Status) and `stray-package` (a package sitting directly
under `output/`, the old flat layout). A package still under the retired
`sent/` folder is moved by `sync_packages.py`, which is also the migration.

## Checking whether listings are still live

```bash
python tools/tracker/check_listings.py                        # New,Interested
python tools/tracker/check_listings.py --row 44 --apply       # close the dead ones
python tools/tracker/check_listings.py --status Applied --output .tmp/live.json
```

Fetches each row's Link through the shared browser and classifies it `live` /
`closed` / `blocked` / `unknown`. Read-only by default; `--apply` sets
Status=Closed, grey fill, and stamps Notes with the check date, for `closed`
rows ONLY.

**`blocked` and `unknown` are never written.** An anti-bot wall is not evidence a
role is dead, and burying a live application under a proxy failure is the one
mistake this sweep must not make. On the 2026-08-08 run, 5 of 20 came back
`blocked` (all Indeed, Cloudflare) and were correctly left alone.

Scope it deliberately:
- **New / Interested** is the default and the normal case: a dead advert means drop it.
- **Applied rows are NOT swept by default.** An advert coming down does not mean an
  application in flight is dead, and `Closed` would overwrite the Applied history.
  If a stale-application triage is wanted, that is a different question (`Ghosted`
  by age-since-applied), not this one.
- Rows with no link or no position are skipped: a prospect lead with notes "No
  opening" is a research entry, not a posting. That skipped 45 rows on 2026-08-08.

A status change moves the package, so run `sync_packages.py --apply` afterwards.

## Watching a long-running tool

```bash
python tools/bg_status.py            # snapshot
python tools/bg_status.py --watch    # refresh until Ctrl-C
```

Reads the OS process table and the `.tmp/*.log` files, so it works in any UI.
Exists because Claude Code's **VS Code extension has no background-task panel**
(verified 2026-08-08: that is Desktop-only, and `/tasks` is CLI-only), which left
no supported way to tell a scrape that is progressing from one that has hung.
Flags a log untouched for 3 minutes while its tool is still alive as `STALLED?` —
the signature of a fetch stuck on a challenge page.

## Repairing it

Fix values with `set_fields.py` (patches only the named cells):

```bash
python tools/tracker/set_fields.py --link "<url>" cv_version=output/2_active/Northgate_PartII/CV.pdf
python tools/tracker/set_fields.py --company "Northgate" --position "Part 2" sector=A salary="£32,000"
```

Deleting is gated, deliberately:

```bash
python tools/tracker/delete_row.py --link "<url>" --dry-run     # prints the --confirm value
python tools/tracker/delete_row.py --link "<url>" --confirm "Northgate Architects"
```

`--confirm` takes the row's **Company**, exactly as `--dry-run` prints it (the
column's **header** for `delete_column.py`). Show the user the dry-run output and
let them decide. **The agent never picks the confirm value without showing the
target first** — that is the whole point of making it data and not a boolean.

The sole sanctioned use of `delete_row.py` is removing an accidental DUPLICATE.
The tracker otherwise never deletes rows: a dead role becomes `Closed`, a
withdrawn one `Withdrawn`.

## Stage reached (what actually got through the sift)

`Status` is where a row is NOW, so a role that interviewed and was then rejected
reads `Rejected`. Counting Status scored the interview rate at 2/180 while ten
roles had in fact reached interview, which made the one number worth steering on
useless. The `Furthest Stage` column (R) holds the HIGH-WATER MARK instead, and
the Dashboard's REACHED block and all three rates read it.

```bash
python tools/tracker/backfill_furthest_stage.py            # dry-run, prints every inference
python tools/tracker/backfill_furthest_stage.py --apply
```

It derives the mark from three sources and prints the reason for each row it
infers beyond the status: the status itself (`Rejected`/`Ghosted` imply `Applied`;
`Withdrawn`/`Closed` imply nothing), a curated evidence phrase in Notes, or an
InterviewPrep/CallPrep file in the row's package. Two traps are already encoded,
both of which fired on the first run: notes saying an interview never happened,
and notes describing the employer's ADVERTISED process ("Interview process 3-4
rounds"), and not a round that took place. That second class inflated the
count by three before it was caught, so re-read the printed inferences rather
than trusting the total.

`sheets_set_status.py` advances the mark automatically on every status write, so
the backfill is a one-off repair, not a routine step.

## Structure and formatting

```bash
python tools/tracker/rebuild_dashboard.py --dry-run
python tools/tracker/fix_dashboard_ranges.py
python tools/tracker/set_status_formatting.py     # row fill by status
python tools/tracker/set_status_validation.py     # the Status dropdown
python tools/tracker/set_column_align.py --header "Match Score" --align CENTER
python tools/tracker/fix_row_heights.py --confirm     # re-run if rows go ragged again
```

Row heights: no tool sets a row height or wrap strategy, so it only ever drifts
two ways — long Notes text auto-expanding a wrapped row, or a freshly-inserted
job row (`execute_sheet_writes`, `tools/_sheets.py`) landing at a different
height than hand-resized older rows. `fix_row_heights.py` clips wrap on the
whole data region and forces one fixed height (30px, the user's setting); the
Notes text is unchanged, just no longer wrapped, so open the cell to read a
long entry. `--dry-run` to preview, `--confirm` to write.

The row-fill convention: white = not applied, yellow = applied, grey = closed or
withdrawn, red = rejected, green = interview/offer. Turn a row yellow when the user
says they applied (`sheets_set_status.py --status Applied --applied YYYY-MM-DD`).

## Hard rules
- `Sheet1` is the untouched source of record. Never write to it.
- The archived migration (`tools/_archive/migrate_sheet1_to_v2.py`) deletes and
  recreates both tabs. It ran once, on 2026-06-12. Do not re-run it.
- A header mismatch is a STOP, not a repair: every tool addresses cells
  positionally, so relabelling row 1 over drifted data writes into the wrong
  columns from then on. `ensure_header` refuses and prints a column diff.

## What this does NOT do
No scraping, scoring, tailoring or applying. Upserting scraped jobs is
`track_application`.

## Follow-up and ghosting worklist

`next_followup` is a tracker column and, until now, nothing read it back. 74
rows have no `furthest_stage` and 186 sit Applied-and-silent. Huntr's reminder
loop is the borrowed idea; this is the local, read-only version of it.

```bash
python tools/tracker/worklist.py
python tools/tracker/worklist.py --json
python tools/tracker/worklist.py --today 2026-09-08 --followup-days 14 --close-days 45
```

Three groups, sorted by urgency, each printed as a table:

| Group | Rule | Suggested action |
|---|---|---|
| due | `next_followup` <= today | follow up now |
| stale-contact | Applied more than `--followup-days` ago (default 14), `last_contact` blank | send a follow-up |
| suggest-closed | Applied more than `--close-days` ago (default 45), still `Status=Applied`, `last_contact` blank | mark `Closed` |

A row whose Notes contain `PRIORITY` (the "dream job" convention -- see
`tailor_application.md`) sorts first within its group. A row that has crossed
both age thresholds appears in both lists; the tool does not collapse them.

**Read-only, always.** `worklist.py` never writes the sheet. For the third
group it prints the exact `sheets_set_status.py` command as a dry-run plan --
review it, then run it yourself:

```bash
python tools/tracker/sheets_set_status.py --link "<url>" --status Closed
```

Dates are parsed strictly against the tracker's two known formats --
`next_followup` is ISO (`YYYY-MM-DD`), `Applied`/`Last Contact` are UK
(`DD/MM/YYYY`), matching the sheet's own date formatting (see memory:
verify-dates-deterministically). Anything blank or in another format is
skipped and counted in `skipped_dates`, and never crashes the run.

`--today` overrides the default of today's date, for a reproducible run.
`--input <rows.json>` reads tracker rows from a file (the same shape
`query.py`/`_sheets.read_existing_rows` produce) instead of the live sheet, for
offline testing with no credentials.

Exits 0 even when every group is empty: an empty worklist is a correct answer,
not a failure.
