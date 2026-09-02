# Workflow: build_master_profile

## Objective
Turn the user's real CVs / experience documents in `data/profile/` into a single
source-of-truth `profile/master_profile.json` that every downstream phase
(match_and_score, tailor_application) reads. Deterministic extraction + agent
synthesis — **no fabrication** (README invariant #2).

## When to use
- "Build/refresh my profile", "read my CVs", "learn my background".
- Before any scoring or tailoring — Phase 3+ depend on this file existing.

## The WAT split (critical)
| Step | Who | Why |
|---|---|---|
| Extract text from .docx/.pdf | **Tool** `parse_documents.py` | Deterministic, testable |
| Synthesise the structured profile | **Agent** | Judgment: dedupe, resolve conflicts, stay truthful |

Do NOT put synthesis logic in a tool — picking which framing is honest, resolving
conflicting titles/dates across tailored CVs, and what counts as a real skill is
agent judgment.

## Tools
| Tool | Role | Status |
|---|---|---|
| `tools/profile/parse_documents.py` | .docx/.pdf → `.tmp/profile_extract.json` | Built |
| `tools/_schemas/profile.json` | shape of `master_profile.json` | Built |
| `tools/quality/audit_skill_drift.py` | tools named in `output/` but missing from the profile | Built |

## Steps
1. **Extract** the high-signal docs (the master CVs + the `Description_*` docs —
   not every past letter, which is noise):
   ```bash
   python tools/profile/parse_documents.py --only \
     "Description_Work Experience.docx" "Description_Education .docx" \
     "TAM_CV.pdf" "TAM_CV_Arup Data Scientist.pdf" "TAM_CV_Autodesk.pdf" \
     "TAM_CV_Foster Partners.pdf" "TAM_CV_PLP.pdf" "CV_HawkinsBrown.pdf"
   ```
   Portfolios (>8MB, image-heavy) are skipped and logged; raise `--max-mb` to include.
2. **Read** `.tmp/profile_extract.json` (agent) and **synthesise**
   `profile/master_profile.json` per `_schemas/profile.json`:
   - Only facts present in the source text. Where tailored CVs embellish (inflated
     titles, "native" vs "fluent", conflicting dates), take the **conservative,
     honest** version — this file is truth, not a pitch.
   - Populate `keywords` (flat, lower-cased) from the structured fields — this is
     the surface `score_match.py` overlaps JDs against.
   - Record `sources` (provenance).
3. **Validate**: JSON loads and all `required` schema fields are present.
4. **Audit the drift** — the profile is supposed to be a SUPERSET of every
   document, and it silently stopped being one:
   ```bash
   python tools/quality/audit_skill_drift.py          # exit 1 = flat claims found
   ```
   `lint_application.py` gates a package at write time against the profile; this
   asks the inverse question, has the profile fallen BEHIND `output/`. Run it
   after any tailoring batch, and whenever a JD introduces a stack.
   - **DRIFT** (claimed flat) → resolve **in the profile**: add it to `skills` if
     it is real, or treat it as a fabrication to never repeat. Never resolve it by
     editing the sent document.
   - **LEARNING** (hedged behind "Currently building:" or an honest negation) →
     add the term to `currently_learning`, which is the list `lint_application.py`
     checks that framing against.
   - Underscore-prefixed profile keys are **excluded** from the evidence corpus on
     purpose: `_ai_tooling_note` names OpenAI in order to FORBID it, so counting a
     note as evidence would let "never claim X" license claiming X.

## Required inputs
| Input | Source | Notes |
|---|---|---|
| CVs / experience docs | `data/profile/` (gitignored) | .docx + .pdf; user drops these in |

## What this does NOT do
No scoring, no scraping, no tailoring. It produces the profile only.

## Recovery
- **Empty extraction** → wrong `--only` names or unreadable files; check the
  SKIPPED log the tool prints (it never drops silently).
- **PDF yields no text** → it's image-only (scanned/portfolio); that content can't
  be parsed as text — note the gap, don't invent.

## Status (2026-06-12)
Built and run. `profile/master_profile.json` synthesised from 10 docs (master +
tech/architecture CV variants + the two Description docs): 5 real roles, RCA Part
II + Bath Part 1, 8 certifications, 70 keywords, tracks = tech/data (primary),
computational/architecture, property analytics. Portfolios skipped (image-heavy).
