# Workflow: tailor_application

## Objective
For a chosen job, prepare a tailored CV + cover letter that re-frames the user's
REAL experience (`profile/master_profile.json`) toward the JD, render both to PDF,
and stage them under `output/1_pending/<Company>_<Role>/` for their review. **Prepare only —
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
| `tools/generate/save_jd.py` | capture the JD into the package as `JD.md`; also CREATES the package dir | Built |
| `tools/render_cv_pdf.py` | CV markdown → A4 PDF (system Chrome) | Built |
| `tools/render_letter_pdf.py` | cover-letter markdown → A4 PDF | Built |
| `tools/quality/verify_package_pdfs.py` | the rendered PDF really is THIS package's document (SWAPPED vs STALE). The only check that reads the artifact, not the markdown | Built |

## Inputs
| Input | Source |
|---|---|
| Master profile | `profile/master_profile.json` |
| JD text + keywords | `.tmp/shortlist_kw.json` from `match_and_score` (or a single JD fetch) |
| Voice/verb/format rules | memory `cv-writing-rules` (below) |

## Package contents
```
output/1_pending/<Company>_<Role>/
  JD.md          the captured job description (INTERNAL, never sent)
  CV.md / CV.pdf
  CoverLetter.md / CoverLetter.pdf
```
`JD.md` is written by `save_jd.py` and is what the linter's JD-MATCH check reads.
It is on the linter's internal deny-list, so the employer's own prose is never
gated for truth or AI-ness. Occasional extras (`ApplicationAnswers.md`,
`ScreenerAnswers.md`) ARE gated: they get sent.

## Writing rules (from cv-writing-rules — non-negotiable)
- **No em-dashes** in sentences (look AI-written). Commas/colons/periods instead.
  En-dash only for numeric ranges (`2024–Present`, `£600k–950k`).
- **`/` as the field separator** (contact, job meta, education, certs, languages),
  never middots.
- **Direct, concise, confident. This is the rule the user has given three times**
  (2026-09-10 on LinkedIn copy, 2026-09-12 twice on a cover letter), so it belongs
  here and not in a chat reply. Four specific failures, each with its fix:
  <!-- lint-allow-rather-than: the rule has to be able to quote the phrase it bans -->
  1. **Banned: "rather than".** Say the thing directly. The linter now HARD-fails on
     it (FORMAT), the same standing as the em-dash. The fix is never a synonym:
     "instead of" and "as opposed to" are the same move wearing a hat. Delete the
     contrast and keep the half carrying the meaning. "I own them in production
     rather than handing them over" is "I own them in production".
  <!-- /lint-allow-rather-than -->

     **This file used to break its own rule 15 times, and the repo 43 times.**
     Every workflow here is read into an agent's context each session, so a
     banned phrase sitting in the instructions is training data for the thing it
     forbids. Fixed 2026-09-20 and pinned by
     `tests/meta/test_workflows_follow_house_style.py`.
  2. **No delayed-negation flourishes.** "They would have enjoyed finding out six
     months later a good deal less" makes the reader hold a clause and then reverse
     it. Write "Finding out six months later would have been worse."
  3. **No throat-clearing before a claim.** Cut "the problem turned out to be that",
     "the principle is that", "what I found was that", "it is worth noting". State
     it. Cut inverted objects too: "The retry logic I wrote by hand" is "I wrote the
     retry logic by hand".
  4. **No metaphor where a verb will do.** "Python is where my agents live" is
     "my agents are written in Python". Do not personify a codebase: a harness does
     not "settle on" a principle.
  Use contractions. Prefer short sentences and full stops over connectives doing
  work they need not do: "68 Python tools. 13 written procedures. 673 tests."
- **Match the jargon to the READER, and check who that is before writing.** A letter
  addressed to a recruiter or talent partner is screened by a non-engineer, so every
  unglossed term is a line they skim past. Gloss or cut: "MCP servers, the standard
  way of plugging tools into a model"; "a documented interface that either succeeds
  or fails loudly" beats "a flag and exit-code contract"; drop implementation detail
  that impresses nobody ("over hosted HTTP and local stdio"). The CV is the opposite
  case: it is keyword-matched by software and read by the technical decider, so keep
  it dense. **The letter persuades, the CV indexes.** The user's own cue cards carry
  a "Say instead" table for this; reuse it.
- **One EXPERIENCE section. No projects or repositories section.** Repos belong as
  bullets under the venture that produced them, with the public URL inline. A
  separate "Selected public repositories" block splits the evidence away from the
  role and repeats what the bullets already said. See memory
  `cv-structure-no-projects-section`.
- **Authority verbs** (Led, Managed, Directed, Founded) = the user's own
  ventures / leadership roles only. **Execution verbs** (Scripted, Engineered,
  Built, Audited, Automated, Simulated, Appraised, Resolved, Optimised) for
  employed placements. Upgrade the *verb*, not the *activity* (e.g. a site-QA
  placement: "Audited live construction" is true; "Audited BIM models" is not).
- Pair heavy verbs with **hard numbers** (m², £, counts), never invented scope.
  Cut adjectives/intensifiers ~40%.
- Pull only real metrics from `profile/master_profile.json`; never invent figures.
- **ATS / JD-phrase mirroring (added 2026-07-29).** Employers scan CVs (and often
  letters) for the JD's own terms. Where they genuinely has the skill, use the JD's
  EXACT surface form, not a synonym: JD says "modern web applications" → write that,
  not "web builds"; "frontier AI models" not just "LLMs"; "React, TypeScript and
  Next.js" verbatim. The CV is the ATS-critical doc: keep standard headings
  (PROFILE / SKILLS / EXPERIENCE / EDUCATION), real dates, and a keyword-dense SKILLS
  block front-loaded with the JD's stack. Mirror only real skills — this is keyword
  alignment, never fabrication. Also be assertive: lead with the strongest hook, one
  hard number, an active close ("I'd like to show you…", not "I would welcome the
  chance to discuss"). Cut vague filler ("I close distance fast").
- **Cover letters: NEVER confess an Essential / required-criteria gap.** A sifter
  quotes the confession straight back as the rejection reason. Do not write "I have
  not done X", "my Y is not yet at production scale", "I am not a chartered Z", or
  otherwise list what the candidate lacks. Fold any gap into a forward-looking
  strength (what they owns, what they brings, how fast they closes distance) without
  claiming the missing skill. Learnable JD skills belong on the CV as flagged
  to-dos (a "Currently building" line) and in the tracker notes, NOT in the letter.
  See memory `no-gap-confessions` + `cv-jd-learnable-skills`. (Added 2026-07-10:
  batch-tailoring subagents kept inserting a "here is what I lack" paragraph into
  every letter; this rule is the fix. If you spawn a subagent to draft, put this
  rule in its prompt explicitly, do not rely on it reading this file alone.)

## Writing quality gate — RUN THE TOOL, don't eyeball it

```bash
python tools/quality/lint_application.py --package output/1_pending/<Company>_<Role> [--strict]
```
**This is a required step, not a review habit.** It was prose-only guidance until
2026-07-31, which meant it got run when there was time and skipped when there wasn't:
three fabrications ("Cursor", "Currently extending: Cloud platform certification (AWS)",
"OpenAI") reached SUBMITTED applications that way. The third was caught by this tool on
its very first run, in 20 files, after two rounds of careful manual checking had missed
it. Machines are better at this check than I am.

What it enforces, and why each exists:
| Check | Fails on | Origin |
|---|---|---|
| TRUTH | a tool/tech name not in master_profile / application_answers / master CVs | Cursor, AWS cert, OpenAI |
| TRUTH (learnable) | a `Currently building: X` line whose X is not in master_profile's `currently_learning` | honest framing used to fail while the flat claim passed |
| JD | the package has no `JD.md` (`--allow-missing-jd` for speculative) | JD lost by interview time |
| AI-NESS | em-dashes, aphoristic closers, mirror-the-JD openers, intensifier and tricolon density | a sent letter's review |
| CONFIDENCE | gap confessions and hedges in the LETTER | `no-gap-confessions` |
| FIT | renders to a temp PDF and reads the ACTUAL auto-fit scale; fails under 0.95 | shrunken letters |
| JD MATCH | (advisory) which JD requirement lines the package evidences; reads `JD.md` unless `--jd` overrides | measured, not assumed |
| PROOF | (advisory) a CV with no link a reader can open; a social profile alone counts as contact, not work | 169 of 176 CVs carried none |
| QUANTIFY | (advisory) a CV where more than half the experience bullets name no number, tool or project | SPECIFICITY was letter-only |
| OVER-ALIGNMENT | (advisory) one sentence leaning on the same JD word 4+ times | JD MATCH is monotonic, nothing capped it |

Two rules that matter when it fails:
- **A TRUTH failure is never fixed by editing the profile to match the CV.** Fix the
  source only when the evidence is real and verified in the repos; otherwise cut the claim.
  The one sanctioned edit is adding a genuinely-committed skill to
  `currently_learning` in `profile/master_profile.json`. That list is NOT part of the
  canonical corpus, so a term on it evidences a `Currently building:` line ONLY;
  stated flat ("I build models in PyTorch") it still fails. Add a term only when they
  has actually committed to learning it before that interview.
- **A FIT failure means CUT A BLOCK, not rephrase.** Rephrasing recovers ~5 words and
  leaves the scale where it was (measured: 466 words at 0.875, rephrased to 461 at 0.925,
  only a structural merge to 415 reached 0.975). Merge two blocks that cover one idea.

The detail behind each check is below; read it when deciding HOW to fix a failure.

## Writing quality gate — the reasoning behind each check

The user reviews for four things: **truth, AI-ness, confidence, JD match.** A letter that
passes the formatting rules above can still fail all four. Check them explicitly.

### 1. Truth — every claim evidenced (hard invariant)
Every factual claim MUST come from `profile/master_profile.json` (including the
`key_metrics` on each experience entry), `profile/application_answers.json`, or a
previous application. **If it is not there, ASK — never infer, never pick a
plausible-sounding option.** On 2026-07-30 "I use Claude and Cursor daily" was written
into several packages and a live form; the user uses **Claude Code and Gemini**, and four
applications had already been submitted. The trap is plausibility: it was wrong BECAUSE
it sounded right. Re-read the draft and ask of every concrete noun (tool, number, year,
employer, certification) "where is this evidenced?" — anything unanswerable is removed
or queried. A JD naming a tool is NOT permission to claim it.

### 2. AI-ness — the tells that actually give it away
- **Aphoristic paragraph-closers, repeated.** The strongest tell. One crafted closing
  line reads human; landing the same reflective shape on every paragraph or every answer
  reads machine. Real examples cut from one draft: "The broader lesson I took from
  it is that shipping is the start of the work, not the end", "The thing I care most
  about is the boundary…", "I document what I build so it outlives my attention."
  **Keep at most ONE per document; flatten the rest into plain statements.**
- **Mirror-the-JD openers.** "You are looking for someone who… That is exactly the work
  I have been doing" wastes the strongest position in the letter restating their advert.
  Open with what they have BUILT, then aim it at them.
<!-- lint-allow-rather-than: the list of tells has to contain the tell -->
- **Antithesis padding:** "…rather than what I assumed", "not just X but Y", "not a
  bolt-on". Cut or make concrete.
<!-- /lint-allow-rather-than -->
- **Tricolons at density.** "preparation, cleaning, transformation and validation".
  Natural once or twice; at 3+ per page the prose reads composed. Break some into short,
  uneven sentences — unevenness is what reads human.
- **Intensifiers:** genuinely, precisely, truly, deeply. Almost always deletable.
- Em-dashes are already banned above; that rule exists for the same reason.

### 3. Confidence — and never at truth's expense
- Active, present tense for ongoing work: "I build it and I keep it running", not
  "I built them, then kept them running".
- "I am at home in" > "I am comfortable with". "I'd like to walk you through" >
  "I would welcome the chance to discuss".
- **Never volunteer a deficit.** Real failure: "I am keen to work under the guidance of
  senior engineers on production systems *at a larger scale than I have run alone*, and
  I am *formalising* the cloud and CI/CD side" — two gap-confessions in one sentence.
  Rewritten: "I want to do this work on a bigger system with a stronger engineering team
  around me, and I am deepening the cloud and CI/CD side so the deployment layer matches
  the code." Same facts, no admission. See `no-gap-confessions`.
- Mirroring a JD's own junior framing ("under guidance") still reads as needing
  supervision. State what they will take off their plate instead.

### 4. JD match — evidenced, not asserted
Walk the JD's requirement list and mark each one covered / partial / absent. Every
covered item needs a concrete proof point (a system, a number, a named technology), not
an adjective. Partial items get the learnable-to-do treatment
(`cv-jd-learnable-skills`): a "Currently extending" CV line, never a letter confession.
Absent items stay absent — do not paper over them with a plausible claim (see §1).

**Order of work:** draft → §1 truth audit → §4 JD walk → §2/§3 line edit → **lint** → render.
Reviewing for AI-ness BEFORE checking truth wastes effort polishing sentences that may
have to be deleted, and the linter is the last gate before a PDF exists (step 3).

## Markdown formats
- **CV** (`render_cv_pdf.py`): `# Name` (renders uppercase Color Basic) / `**Title**` /
  contact line / `---` / `## Section` / `### Job Title` + meta line / `- bullets`.
  Experience bullets are PLAIN (`- Lead-in: text`, no bold); only Skills bullets
  use `**bold:**` lead-ins. Merge Languages into the last Skills line. Aim one page.
  EDUCATION entries follow `**{institution}** / {qualification} / {year}`, each a
  standalone line. A Levels is its OWN entry at the bottom of Education — NEVER
  appended to the degree line above it — and its canonical form is
  `**Clifton College** / A Levels A*A*A*A`, exactly as the master CVs and the
  profile (`institution: "Clifton College"`) carry it. (History: the 2026-06
  mis-placement happened because the profile once stored A Levels with an empty
  `institution`; a stale version of THIS paragraph then said the entry was
  `**A Levels** / A*A*A*A`, which dropped the school name from ten submitted CVs
  across the 2026-08-08/10 batches before the user caught it. The profile is the
  source of truth for the institution; this doc only fixes the LAYOUT.)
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
   **Certifications and skills lines come from the PROFILE and the master CVs, never
   from a precedent package** — a sent CV is a snapshot of what was true on its date,
   and copying it forwards ships yesterday's hedges (the linter's STALE check exists
   because "CS50 (in progress)" would have propagated past its Jul 2026 completion
   this way).
2. **Capture the JD FIRST.** This creates the package directory, so it comes before
   any writing. The JD is otherwise lost: `.tmp/` is disposable and the listing will
   close, which left every package before 2026-08-07 with nothing to prepare an
   interview against.
   ```bash
   python tools/generate/save_jd.py --input .tmp/shortlist_jd.json \
       --package output/1_pending/<Company>_<Role> --link <url>
   ```
   `--link` picks the job when the input holds several; omit it for a single-job
   file. It refuses (exit 3) if that job has no `description` — fetch the JD with
   `job_scrape_listing.py` first. For a genuinely speculative application with no
   advert, skip this and lint with `--allow-missing-jd`.
3. Write `output/1_pending/<Company>_<Role>/CV.md` and `CoverLetter.md` per the rules.
4. **Lint, then render.** The gate must PASS first; rendering a package that has
   not passed it is how a fabrication ships. The linter checks EVERY document in the
   package, not just CV.md and CoverLetter.md, so screener answers are covered too.
   It reads `JD.md` for the match report automatically.
   ```bash
   python tools/quality/lint_application.py --package output/1_pending/<Company>_<Role>
   python tools/render_cv_pdf.py output/1_pending/<Company>_<Role>/CV.md
   python tools/render_letter_pdf.py output/1_pending/<Company>_<Role>/CoverLetter.md
   ```
   A Word copy for agencies that ask for one: `python tools/render_cv_docx.py
   output/1_pending/<Company>_<Role>/CV.md`. To combine CV + letter into a single upload:
   `python tools/merge_pdfs.py output/1_pending/<Company>_<Role>/CV.pdf
   output/1_pending/<Company>_<Role>/CoverLetter.pdf -o output/1_pending/<Company>_<Role>/Application.pdf`.
   (The flag is `-o/--out`, not `--output`. This line said `--output` until 2026-09-05
   and the command failed on use: `merge_pdfs.py` is the one tool whose output flag is
   not `--output`, and `test_workflow_commands.py` did not catch the drift.)
   **Then verify the PDF carries THIS package's content** with `verify_package_pdfs.py` (see "Batch
   tailoring in parallel" below). Every gate in this repo reads the markdown; the
   rendered artifact is the thing that gets sent, and nothing was checking it.
5. **Log it to the tracker — ALWAYS, tailoring and logging are one flow (not
   optional).** Every tailored package MUST get a Tracker v2 row (and, conversely,
   no role is tailored without being logged). Hand off to `track_application` with
   the artifact paths so the row and the folder point at each other:
   ```bash
   python tools/tracker/sheets_upsert_job.py --input .tmp/<batch>.json  # dry-run first
   ```
   The upsert JSON for a tailored role carries: `sector`, `salary` (never blank),
   `match_score`, `cv_version=output/1_pending/<dir>/CV.pdf`,
   `cover_letter=output/1_pending/<dir>/CoverLetter.pdf`, and `notes` (honest gaps + any
   portfolio/start-date flags). Status stays `New` (white) until the user actually
   submits — tailoring prepares, it does not apply. If the row already exists
   (found the role earlier), upsert by the same `link` to enrich it in place.
6. Hand the folder to the user. They review + submit; on submit, flip the row with
   `sheets_set_status.py --status Applied` (yellow).

## Batch tailoring in parallel: the PDF is not checked by anything (2026-09-02)

Tailoring 13 packages at once through parallel subagents is fine, and it is how a
scored shortlist gets worked in one pass. Two things about it are NOT fine unless
you handle them deliberately.

### 1. Renders used to collide, and shipped the WRONG CANDIDATE'S CV
`_chrome_print` wrote its intermediate HTML to `.tmp/<basename>.html`. Every `CV.md`
in the repo therefore shared **one** file, `.tmp/CV.html`, so a sibling render
overwrote it between the write and Chrome's read. Symptoms, in escalating order of
how bad they are:
- an auto-fit scale that jittered 0.85–1.00 across identical runs (agents trimmed
  real content chasing a phantom overflow);
- **PDFs containing another package's CV entirely.** Measured across 150 packages:
  Bridewell's `CV.pdf` held Charlotte Tilbury's CV, Charlotte Tilbury's held
  JCDecaux's, and an already-**sent** package (`ECDArchitects_ArchitectureTechnologist`,
  an architecture role) held a *Data Scientist (Pricing)* CV from a July batch.

Fixed in `tools/_render_common.py`: the temp HTML is now `<stem>.<pid>.<seq>.html`,
deleted after the run. Guarded by `tests/render/test_render_fit.py`
(`test_chrome_print_html_path_is_unique_per_call`, `..._cleans_up_its_temp_html`),
which fail against the old shared-name code.

**The general lesson, which outlives this bug:** TRUTH, AI-NESS, CONFIDENCE and
JD-MATCH all read the **markdown**. FIT renders a *temp* PDF and reads its scale.
So a `CV.pdf` whose bytes are somebody else's document passed the entire gate stack
and looked perfect in every log. `tools/quality/verify_package_pdfs.py` closes that
blind spot by reading the artifact that actually gets sent. Run it after any batch
render, and before handing a package over:

```bash
python tools/quality/verify_package_pdfs.py --package output/1_pending/<Company>_<Role>
python tools/quality/verify_package_pdfs.py --pending-only --quiet   # sweep them all
```
It separates the two failure modes, because they are not equally bad:
- **SWAPPED**: the PDF is a different document. Never send it; re-render and re-verify.
- **STALE**: the right document, rendered before the markdown's last edit (decided on
  mtime, not text, since a one-word edit is textually invisible). Just re-render.

Coverage is calibrated against 302 real documents and never reaches 100%, because PDF
extraction loses phrases to ligatures and line breaks; a genuine render scores 58-100%
and the one truly swapped document scored 0%.

### 2. FIT is non-deterministic at the page boundary, fix included
Even with the collision gone, Chrome's page-breaking wobbles on borderline content:
the same unchanged letter rendered as one page in only 4 of 8 identical runs. **A
single green lint run is not proof of a fit pass.** Cut until the document renders
one page repeatedly with headroom. Never trust one lucky measurement.
This is a real candidate for the self-improvement loop: require the content to fit
at ~1.02, or take the worst of N renders, instead of reading one.

### 3. Brief subagents with the rules INLINE, and read what comes back
The `no-gap-confessions` rule already says to put it in the subagent prompt rather
than trusting the agent to read this file. That holds for the whole rule set, and
it is still not sufficient on its own: in this batch a letter reached "the
principles that shape a **Spring Boot** service are the ones I already design to"
for a JD whose headline stack they does not have. Truthful, and still a soft gap
confession, because naming their stack in that construction points a sifter at the
absence. It passed every automated check. **Read the drafts.**

Subagents must NOT write to the tracker: 13 concurrent upserts race on the sheet,
and `sheets_upsert_job.py` inserts at the top and shifts every row number. Collect
the packages, then do ONE batched upsert (dry-run first).

## A design role is not judged by the ATS CV (2026-09-08)

**The incident.** A design-engineer role at a hiring-software company rejected the
application three days after it was sent, and unusually gave its reasons. Four were
listed, caveated as "may not apply to you". Two of them did.

> *"Missing examples of visual design. This role drives the look and feel of our
> product, and we want to see your contributions in past work."*

> *"Hard-to-read or unpolished resume. Great design should translate to your resume.
> It should empathize with the viewer."*

**What actually went out.** The package's `ApplicationAnswers.md` carried `[URL]`
where two portfolio links belonged, and `NEEDS YOUR INPUT` three times. The CV
header carried one GitHub repository and no portfolio link at all. The single field
whose whole job was to prove visual design was submitted empty, on a role whose
whole brief is visual design.

**This linter passed that package.** Nothing here looked for a fill-in-later marker.
That hole is now closed by `check_placeholders` (see below), which is the general
fix. What follows is the specific one.

### Two artifacts, not one

The renderer in `tools/render_cv_pdf.py` produces a clean, parseable, standard-heading
CV. That is the correct artifact for the overwhelming majority of roles, where the
first reader is a filter looking for keywords, and it should not change.

**It is the wrong artifact for a role that assesses design on sight.** For those, the
CV is itself a work sample, and a competent-but-plain document is read as the
candidate's ceiling. So for any design-engineer, product-designer or
design-technologist role:

- **The links are not optional and not a nice-to-have.** A design application with no
  live link is an unevidenced claim. If the links do not exist yet, the role is not
  ready to apply to; say so, and never send the package with a gap in it.
- **Lead the CV header with the live work**, not with a repository. A hiring manager
  for a visual role will click a domain and will not clone a repo.
- **Breadth has to be shown twice, not claimed once.** These employers say explicitly
  that a purely-frontend or purely-visual profile reads as a worse fit than someone
  who genuinely straddles both. The straddle must appear as artifacts on both sides,
  in the same project if possible: the Figma frames beside the shipped screens.

### The rule that would have prevented it

**A missing fact is a reason to hold the application, not to send it with a marker
in the hole.** The package sat staged for hours with "STILL NEEDED: portfolio URL"
written in the tracker note, and was submitted anyway. Holding costs a day. Sending
costs the application, and where the employer rate-limits reapplication, it costs
the next one too.

## PLACEHOLDER: the gate that was missing (2026-09-08)

Two checks, and the split between them is the whole point.

**`check_placeholders` is a HARD failure**: a bracketed all-caps token that is not a
markdown link, `TODO`/`TBD`/`FIXME`/`XXX`, lorem ipsum, an angle-bracket stub, or an
insert-here instruction. Each is a stand-in sitting INSIDE text that gets pasted
verbatim, so it reaches the employer as a hole in the answer. The fix is to fill it or
**cut the block it sits in**. Never send a field that tells the employer what is
missing.

**`check_handoffs` is an ADVISORY**: `NEEDS YOUR INPUT`, this repo's convention for a
field only the user can supply, such as a holiday date or a URL only they hold. That
marker REPLACES an answer, never sits inside one, is addressed to the user,
and it is never pasted anywhere.

**The first version of this check conflated the two, and flagged a worksheet that had
done exactly the right thing** by handing a holiday question back. Making a correct
hand-off a hard failure teaches the author to bypass the gate, which costs more than
the check earns. What a hand-off gets instead is a visible count of what is still
outstanding.

Both run on `ApplicationAnswers.md` and `ScreenerAnswers.md`, not just the CV and
letter. Those extras get SENT, and they are where a half-finished draft is most likely
to survive, because they are written last and read least.

**A clean lint is not permission to submit.** The advisory is the reminder: an
outstanding hand-off is fine to hold and not fine to submit around.

## Connected to track_application (bidirectional invariant)
Tailor ⇄ Log are two ends of one action: **log those you have tailored, and tailor
only what you will log.** A tailored `output/1_pending/<Company>_<Role>/` folder without a
tracker row (or a row whose CV Version / Cover Letter cells are empty despite a
staged package) is an inconsistency to fix, not a normal state. See
`track_application.md` for the reciprocal rule.

## Hard rules
- **Every claim evidenced or asked.** Master profile / application_answers / a previous
  application. No plausible defaults, ever. See the Writing quality gate §1.
- Run the Writing quality gate (truth → JD match → AI-ness → confidence) before rendering.
- Never auto-submit. Never invent skills/dates/metrics/employers. Surface gaps to
  The user in tracker notes, NEVER confess Essential-criteria gaps in the cover
  letter (see the cover-letter rule under Writing rules).
- Never leave a tailored package unlogged, or a logged tailored role without its
  `cv_version` / `cover_letter` paths.

## Status
Built. First run produced tailored CV + cover-letter packages for the initial
scored set across the tech/data and architecture tracks.

## The warm path for tier 1 (2026-09-08)

Referrals convert 3-4x, and every interview the user has ever had came from a
firm small enough for one person to read the CV and decide. Phase 7 (cold
outreach, `workflows/outreach.md`) already reaches firms with no advert; this is
the same channel pointed at a firm that already has one, once the application to
it is in. Nothing before this linked a tracker row to a person.

**Tier 1 means match_score 85 or above** (`calibrate_fit.py`'s top band, "tailor
this today"). Below that, the warm path is not worth the attention it costs; run
it only when the fit score earns it.

**Run this AFTER the user has submitted the application, never before.** The
draft references the application as already sent; a warm note about a role
nobody applied to yet is a promise, not a follow-up.

1. Find the right inbox on the firm's own site:

   ```bash
   python tools/outreach/find_contacts.py --company "Acme Architects" --website https://acme.example.com --output .tmp/outreach_enriched.json
   ```

   A named person beats a generic inbox; `studio@`/`hello@`/`info@` beats
   `careers@`. See `workflows/outreach.md` step 2 for why the ranking inverts
   the obvious order.

2. Put the firm on the Outreach tab (or enrich it, if a cold-outreach target
   already exists there) and join it to this application with `tracker_link`:

   ```bash
   python tools/outreach/upsert_target.py --company "Acme Architects" --website https://acme.example.com --email studio@acme.example.com --source tracker --tracker-link "https://boards.example.com/jobs/acme-1234" --dry-run
   python tools/outreach/upsert_target.py --company "Acme Architects" --website https://acme.example.com --email studio@acme.example.com --source tracker --tracker-link "https://boards.example.com/jobs/acme-1234"
   ```

   `--tracker-link` is the Tracker v2 row's `link` cell, copied verbatim
   (`tools/tracker/query.py --company "Acme Architects" --columns link --json`
   if it is not already at hand). This is the only place the two tabs join;
   nothing else on the Outreach row points back at the tracker.

3. Record the contact on the tracker row itself, so it is visible without a
   second tab open. `set_fields.py` overwrites the Notes cell it is given, so
   read the current notes first and append to them, never replace:

   ```bash
   python tools/tracker/query.py --company "Acme Architects" --columns notes --json
   python tools/tracker/set_fields.py --company "Acme Architects" notes="<existing notes>; warm path: studio@acme.example.com (find_contacts, 2026-09-08)"
   ```

4. Write the note (AGENT WORK): `data/outreach/Acme_Architects/email.md`,
   about 60 words, addressed to the contact from step 1: what the application
   was for, one true thing about the firm from research (or from the JD, if
   there was no time to research one), and a small ask ("happy to talk through
   it"). No new pitch link is required here, since the application already
   carries one. Calibrate tone the same way as a cold email (`workflows/outreach.md`
   step 5); the rules are the same (no em-dashes, no gap confessions, the
   firm's name in the body, every technology traced to `master_profile.json`).

5. Lint and draft it under the follow-up rules (100-word cap, no link
   required), never send:

   ```bash
   python tools/outreach/lint_email.py --target data/outreach/Acme_Architects --followup
   python tools/outreach/create_draft.py --target data/outreach/Acme_Architects --company "Acme Architects" --followup --dry-run
   python tools/outreach/create_draft.py --target data/outreach/Acme_Architects --company "Acme Architects" --followup
   ```

   `create_draft.py` stamps the Outreach row `Drafted` with the draft id in the
   same motion. **Then stop.** Tell the user the draft is ready; they read it
   and send it, exactly as in Phase 7.

## One priority application a week (2026-09-08)

One application a week gets the full treatment: the warm path above, a live
case-study link where the role judges design on sight (see "A design role is
not judged by the ATS CV" above; hold the package, never send a placeholder), and a
follow-up scheduled at +7 and +14 days computed with `date`, never eyeballed
(see `verify-dates-deterministically`):

```bash
date -v+7d +%Y-%m-%d    # macOS; GNU date: date -d "+7 days" +%Y-%m-%d
date -v+14d +%Y-%m-%d   # GNU date: date -d "+14 days" +%Y-%m-%d
```

Mark the choice in the tracker row's notes with the prefix `PRIORITY`, on its
own recognisable substring so `tools/tracker/query.py --contains PRIORITY`
lists every one of them and `tools/tracker/worklist.py` sorts them first
within each group:

```bash
python tools/tracker/set_fields.py --company "Acme Architects" notes="<existing notes>; PRIORITY: dream job, warm path run 2026-09-08, follow-up 2026-09-15/2026-09-22"
```

Picking the one is a judgment call, not a formula: the role the user would take
over any other open thread this week. When nothing that week clears tier 1, skip
the week. Never stretch the label onto a role that does not deserve it.

## The specificity gate (2026-09-08)

"Reads like a template, recruiters notice" is the standing complaint against
every AI letter product on the market, and until today this repo's lint had no
measure of it. TRUTH asks whether a sentence is honest, FIT asks whether it
fits, AI-NESS asks whether it sounds machine-written. None of them asks whether
the paragraph says anything.

`check_specificity` in `tools/quality/lint_application.py` does. Every body
paragraph of the cover letter, after the opener and before the sign-off, must
name at least one of:

- **a number**: a count, a duration, a percentage, a size. A bare year does not
  count. "Since 2023" is a date stamp, not a measurement, and any vague
  paragraph can acquire one for free.
- **a project of theirs**, matched on the head tokens of the `projects` names in
  `profile/master_profile.json` (`arch-ive`, `Cinque`, `site-context-report`), never the
  gloss after the dash, which is prose and would match anything.
- **a technology the JD named**, taken from the same keyword extraction the JD
  MATCH report already runs over `JD.md`, narrowed to actual names. One
  extraction, so the two checks can never disagree about what the employer asked
  for.

The salutation, the `**Re:**` line, the sign-off and one-sentence hinge
paragraphs are exempt: they carry no argument, so demanding a fact of them would
flag a letter for being well-formed.

**It is ADVISORY, printed with `?` alongside the handoff count, and it is not in
the hard-fail tuple.** Making it hard on day one would train the author to pad a
thin paragraph with a number to get past the gate, which is the failure mode the
check exists to catch, wearing a digit. It graduates to hard after ten packages
of evidence, the same graduation `check_handoffs` is on: add `"SPECIFICITY"` to
the `startswith` tuple in `main()` and the advisory test in
`tests/quality/test_lint_application.py` will fail until it is rewritten
deliberately.

**First run, on the five packages tailored 2026-09-08: five flags, five false
positives**, and all five are the same paragraph, the closer ("I would like to
show you the runtime hook, and talk about ... My CV is attached") or the
availability line beside it. Both are hinges, not arguments, and both
happen to run to two sentences, so the one-sentence exemption misses them. Not
one real template paragraph was found, which is the honest reading: the letters
are already concrete, and the check as written measures the wrong last
paragraph. **The final body paragraph is now exempt** the way the opener is,
whenever there is a body between them (a two-paragraph letter keeps its second
paragraph under the gate, because there it is the argument). Re-run over the
five packages after that change: zero flags. Re-measure across the next ten
packages before graduating it. Do not tune it by widening what counts as a
number.


## Three advisories added 2026-09-17, and what each was measured against

All three came out of auditing outside advice against this corpus instead of
believing it, and all three are ADVISORY on the same graduation path SPECIFICITY
is on. The measurements are the point: a gate whose firing rate was never checked
is a gate that gets ignored.

**PROOF: a CV a reader cannot inspect.** 169 of 176 CVs carried no link at all,
and 88 of them used the word "GitHub" without one, while the profile had held the
URLs the whole time and only the form filler ever read them. The reason this is a
gate and not a preference: when an AI writing tool reached part of a hiring
platform, the correlation between a letter's alignment with the advert and its
callback rate fell by about half, and employers shifted weight onto prior work
history instead. Tailoring became the entry fee; what a reader can OPEN did not.

A social profile satisfies nothing. A separate finding is that a BARE profile
performs worse than no link, so "has a link" is the wrong question, and the master
headers therefore carry the repository, never a default profile URL. It
currently fires on 82% of the corpus, which is why it is advisory: a gate that
fails almost everything is a gate nobody reads.

**QUANTIFY: duties instead of results.** SPECIFICITY only ever ran on letters, so
a CV of "Responsible for..." bullets passed clean. Two calibration decisions:

- The letter gate asks whether a paragraph names a tool THE ADVERT named, which is
  right for a letter and wrong for a CV. "Scripted Rhino and Grasshopper" is
  specific whether or not the employer said Rhino, so the CV vocabulary is widened
  with `KNOWN_TECH`. Before widening, it fired on 152 of 181 packages, mostly for
  naming their own tools.
- It reports ONE ratio per CV, not one line per bullet. Per-bullet output ran to
  369 lines across the corpus, which is wallpaper, not a finding. Bare-bullet
  share runs median 20%, p75 40%, p90 50%, so the threshold sits at the p90 with
  clear air below it: 13 of 176 CVs, the worst at 7 of 8 bullets.

**OVER-ALIGNMENT: mirroring the advert instead of answering it.** The JD MATCH
report is monotonic, so more of the employer's vocabulary could only ever raise
coverage and nothing pushed back. Counting the most repeats of one JD word stem
inside a single sentence or bullet, over 80 packages: median 2, p90 3, max 4, and
every 4 was a legitimate skills line whose bold category label repeats its own
subject. Stripping the label and flagging at 4 puts the threshold in an empty gap,
where `SWAP_THRESHOLD` also sits. It fires on 2 of 181 packages, which is the
point: this is a regression guard, not a cleanup.
