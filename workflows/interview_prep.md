# Workflow: interview_prep

## Objective
When a role reaches a human stage (recruiter screen, intro call, one-way video,
panel), produce prep material the user can absorb fast and USE mid-call: a full
`CallPrep.md` (or `VideoPrep.md`) in the row's package, and — for live calls — a
one-page `CallSheet.md` to scan during the conversation.

## When to use
- An interview/screen/video invite arrives (which is also a tracker write —
  `workflows/track_application.md` — in the same turn).
- "Build call prep", "prep me for X", "make the video script".

## Where it lives
In the row's package (almost always `output/sent/<Company>_<Role>/`), rendered to
PDF with `tools/render_letter_pdf.py`. Prep docs are INTERNAL: multi-page is fine
(the renderer's one-page ⚠ is a cover-letter rule); they are never linted or sent.
The tracker notes name the prep file so a future session finds it.

## Order of work
1. **Read the package first**: `JD.md`, the sent letter/CV (what the interviewer
   is holding), tracker notes. The JD's own phrasing is the keyword list.
2. **Profile the interviewer** (LinkedIn if the user pastes it, else name+role):
   background, technicality, what THEY screen for. This calibrates everything else.
3. Research the company only where it changes what the user says (why-this-job,
   salary, business model). Verify before it goes in — see Facts below.
4. Write `CallPrep.md` in the call's chronological order: who the interviewer is →
   company/role context → opener → likely questions with answers → salary →
   questions to ask → watch-outs → (deeper material for LATER rounds at the end,
   clearly labelled as not-for-this-call).
5. For a live call, distil to a one-page `CallSheet.md`: opener beats, position
   line, JD keywords to mirror, be-ready-for answers (one breath each), questions
   to ask, do-not-say list. One page at full scale — trim until it fits.
6. Update the tracker row (status/stage, last_contact, next_followup, prep path).

## Audience calibration — the first decision, it changes every section
- **Non-technical screener** (recruiter, TA, HR): their job is building a summary
  they can retell to the hiring manager; make it repeatable. Plain English ONLY —
  a do-not-say list of jargon (schema, API, RAG, repo…) with translations
  ("I built the database it all runs on"). Ex-agency recruiters ask salary and
  availability early and plainly: have the deflect + range ready.
- **Technical interviewer** (engineer, founder): precision beats simplicity —
  vagueness reads worse than jargon. Use THEIR sub-dialect (a data engineer hears
  pipelines/schema/dashboards; a web engineer hears components/APIs/deploys).
  Depth goes in their follow-ups, not the monologue.
- Same facts, two languages. Never reuse a prep doc across audiences unedited.

## Spoken language — prep is written for the MOUTH, not the page
Openers and answers must survive being said aloud under nerves:
- **Every sentence resolves at its own full stop.** No clause that points backward
  ("…done for organisations that can't") — if the listener must re-read, the
  sentence is broken; on a call nobody can re-read.
- **Short sentences; cut in half wherever the mouth stumbles.** The say-aloud test
  is mandatory before the doc ships: instruct the user to read it once out loud.
- **Echo repetition is GOOD spoken** ("Most companies don't have that person. The
  FDE role is that person.") — prose rules against repetition do not apply.
- Spoken idiom over written-ese: "I've lived this" not "I have seen both sides";
  "explaining to" not "translating for"; "underneath that there's" not "under
  that sits".
- **Beats, not scripts.** Every opener ends with its beat list (5–7 fragments for
  a sticky note). Reading aloud is audible; beats sound like knowing your work.
- Mark the **collapse point**: which paragraph compresses to one line if the
  interviewer wants to drive. Time-box against the real slot (a 20-min call =
  ≤90s opener + their questions + 2–3 questions, not six).

## Confidence — engineered, not exhorted
- **Never confess a gap** (memory `no-gap-confessions` applies to SPEECH too).
  Fold it forward: what he owns, what he's extending, what he'll take off their
  plate. If an answer contains "not yet / only / I haven't", rewrite it.
- One falsifiable claim beats ten hedges. First person, active: "I want to be the
  person who…" never "I'd love the opportunity to…".
- **End answers with a full stop, not a fade.** Script the stop: "Then STOP. Let
  him ask." Silence after a strong answer is the confident move.
- Anchor every ambition to a receipt (a system, a number) in the same breath.

## Facts — the truth gate for prep docs
- `never-invent-unevidenced-facts` covers researched employer facts too. A
  WebSearch result summary is a LEAD, not a source; cite only what a fetched page
  says, and when a fetch contradicts a summary, the fetch wins ("Ready in Six").
- Anything unverified is either cut or explicitly marked unverified with a
  do-not-assert instruction — better, turned into a question for the interviewer:
  asking never backfires, asserting does.
- Salary bands: evidence for the RIGHT market and level (published UK data or
  clearly-flagged inference; US bands don't convert). State the derivation in the
  doc so the user can judge it. Update the band when the call reveals the truth.
- The call's OWN facts outrank all research: after the call, write what was
  actually said (comp structure, process stages, team shape) into the package
  (transcript/summary) and the tracker, and correct the prep doc's assumptions.

## One-way video variant
Script as timed beats (60–90s hard cap; reviewers watch dozens): who → one proof
system → why-THIS-company (the specific thing only this user can say) → close.
Mechanics matter: lens not preview, beats beside the camera, energy +10%,
take 2 maximum, read the portal's instructions before recording (attempt caps).

## Tools
| Tool | Role |
|---|---|
| `tools/render_letter_pdf.py` | render prep docs to PDF (page ⚠ ignorable here) |
| `tools/tracker/query.py` / `set_fields.py` / `sheets_set_status.py` | stage + notes writes around the prep |
| WebSearch / WebFetch (agent) | company/interviewer research, subject to the Facts gate |
