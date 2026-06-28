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
- **Letter** (`render_letter_pdf.py`): NO name letterhead, NO date. Recipient
  block (company + city on separate lines) / `Dear ...,` / a bold `**Re: <role>**`
  subject line / one paragraph per line / `Yours sincerely,` / NAME (Helvetica
  Neue) / email and phone on separate lines below the name (no city). Aim ~one
  full page, 5 paragraphs addressing the JD's specific asks.

## Steps
1. Read the JD + master profile. Pick the track framing (tech vs architecture) and
   the real bullets that hit the JD's asks; list any honest gaps (don't fill them).
2. Write `output/<Company>_<Role>/CV.md` and `CoverLetter.md` per the rules.
3. Render: `python tools/render_cv_pdf.py output/<...>/CV.md` and the letter tool.
4. Hand the folder to the user. They review + submit. Optionally `track_application`
   records it.

## Hard rules
- Never auto-submit. Never invent skills/dates/metrics/employers. Surface gaps.

## Status
Built. First run produced tailored CV + cover-letter packages for the initial
scored set across the tech/data and architecture tracks.
