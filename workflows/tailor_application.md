# Workflow: tailor_application

## Objective
For a chosen job, prepare a tailored CV + cover letter that re-frames the user's
REAL experience (`profile/master_profile.json`) toward the JD, render both to PDF,
and stage them under `output/<Company>_<Role>/` for their review. **Prepare only —
never submit** (README invariant #1). **No fabrication** (invariant #2).

## When to use
- "Tailor my CV / write a cover letter for <job>", after match_and_score picks fits.

## The WAT split
| Step | Who | Why |
|---|---|---|
| Choose real bullets, reframe to the JD, write prose | **Agent** | Judgment + voice |
| Markdown → styled PDF | **Tool** `render_cv_pdf.py`, `render_letter_pdf.py` | Deterministic |

## Tools
| Tool | Role | Status |
|---|---|---|
| `tools/render_cv_pdf.py` | CV markdown → A4 PDF (system Chrome) | Built |
| `tools/render_letter_pdf.py` | cover-letter markdown → A4 PDF | Built |

## Inputs
| Input | Source |
|---|---|
| Master profile | `profile/master_profile.json` |
| JD text + keywords | `.tmp/newset_kw.json` (or a single JD fetch) |
| Voice/verb/format rules | memory `cv-writing-rules` (below) |

## Writing rules (from cv-writing-rules — non-negotiable)
- **No em-dashes** in sentences (look AI-written). Commas/colons/periods instead.
  En-dash only for numeric ranges (`2024–Present`, `£600k–950k`).
- **`/` as the field separator** (contact, job meta, education, certs, languages),
  never middots.
- **Authority verbs** (Led, Managed, Directed, Founded) = the user's own
  ventures / leadership roles only. **Execution verbs** (Scripted, Engineered,
  Built, Audited, Automated, Simulated, Appraised, Resolved, Optimised) for
  employed placements. Upgrade the *verb*, not the *activity* (e.g. a site-QA
  placement: "Audited live construction" is true; "Audited BIM models" is not).
- Pair heavy verbs with **hard numbers** (m², £, counts), never invented scope.
  Cut adjectives/intensifiers ~40%.
- Pull only real metrics from `profile/master_profile.json`; never invent figures.
- **Cover letters: NEVER confess an Essential / required-criteria gap.** A sifter
  quotes the confession straight back as the rejection reason. Do not write "I have
  not done X", "my Y is not yet at production scale", "I am not a chartered Z", or
  otherwise list what the candidate lacks. Fold any gap into a forward-looking
  strength (what he owns, what he brings, how fast he closes distance) without
  claiming the missing skill. Learnable JD skills belong on the CV as flagged
  to-dos (a "Currently building" line) and in the tracker notes, NOT in the letter.
  See memory `no-gap-confessions` + `cv-jd-learnable-skills`. (Added 2026-07-10:
  batch-tailoring subagents kept inserting a "here is what I lack" paragraph into
  every letter; this rule is the fix. If you spawn a subagent to draft, put this
  rule in its prompt explicitly, do not rely on it reading this file alone.)

## Markdown formats
- **CV** (`render_cv_pdf.py`): `# Name` (renders uppercase Color Basic) / `**Title**` /
  contact line / `---` / `## Section` / `### Job Title` + meta line / `- bullets`.
  Experience bullets are PLAIN (`- Lead-in: text`, no bold); only Skills bullets
  use `**bold:**` lead-ins. Merge Languages into the last Skills line. Aim one page.
  EDUCATION entries follow `**{institution}** / {qualification} / {year}`, each a
  standalone line. A Levels is its OWN entry (`**A Levels** / A*A*A*A`) at the
  bottom of Education — NEVER appended to the degree line above it. (Root cause of
  the 2026-06 mis-placement: the profile stored A Levels with an empty
  `institution`, so it didn't fit the entry pattern and got tacked onto the RCA
  line; profile now carries `institution: "A Levels"` and both master CVs show the
  canonical line.)
- **Letter** (`render_letter_pdf.py`): contact appears ONCE, in a TOP letterhead
  (`# NAME` / `London, UK / email / phone` / `---`), exactly as `CoverLetter_Master.md`
  ships it. Then: recipient block (company + city on separate lines) / `Dear ...,` /
  a bold `**Re: <role>**` subject line / one paragraph per line / `Yours sincerely,`
  / NAME only (Helvetica Neue — do NOT repeat email/phone under the sign-off; that
  duplicate block previously pushed letters onto a 2nd page). No date. Aim ~one full
  page, 4-5 paragraphs addressing the JD's specific asks. The renderer prints a ⚠ if
  a letter overflows one page and suppresses a bottom contact block that duplicates
  the letterhead, but keep the source markdown clean regardless.

## Steps
1. Read the JD + master profile. Pick the track framing (tech vs architecture) and
   the real bullets that hit the JD's asks; list any honest gaps (don't fill them).
2. Write `output/<Company>_<Role>/CV.md` and `CoverLetter.md` per the rules.
3. Render: `python tools/render_cv_pdf.py output/<...>/CV.md` and the letter tool.
4. **Log it to the tracker — ALWAYS, tailoring and logging are one flow (not
   optional).** Every tailored package MUST get a Tracker v2 row (and, conversely,
   no role is tailored without being logged). Hand off to `track_application` with
   the artifact paths so the row and the folder point at each other:
   ```bash
   python tools/tracker/sheets_upsert_job.py --input .tmp/<batch>.json  # dry-run first
   ```
   The upsert JSON for a tailored role carries: `sector`, `salary` (never blank),
   `match_score`, `cv_version=output/<dir>/CV.pdf`,
   `cover_letter=output/<dir>/CoverLetter.pdf`, and `notes` (honest gaps + any
   portfolio/start-date flags). Status stays `New` (white) until the user actually
   submits — tailoring prepares, it does not apply. If the row already exists
   (found the role earlier), upsert by the same `link` to enrich it in place.
5. Hand the folder to the user. They review + submit; on submit, flip the row with
   `sheets_set_status.py --status Applied` (yellow).

## Connected to track_application (bidirectional invariant)
Tailor ⇄ Log are two ends of one action: **log those you have tailored, and tailor
only what you will log.** A tailored `output/<Company>_<Role>/` folder without a
tracker row (or a row whose CV Version / Cover Letter cells are empty despite a
staged package) is an inconsistency to fix, not a normal state. See
`track_application.md` for the reciprocal rule.

## Hard rules
- Never auto-submit. Never invent skills/dates/metrics/employers. Surface gaps to
  the user in tracker notes, NEVER confess Essential-criteria gaps in the cover
  letter (see the cover-letter rule under Writing rules).
- Never leave a tailored package unlogged, or a logged tailored role without its
  `cv_version` / `cover_letter` paths.

## Status
Built. First run produced tailored CV + cover-letter packages for the initial
scored set across the tech/data and architecture tracks.
