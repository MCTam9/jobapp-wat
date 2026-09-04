# Workflow: interview_prep

## Objective
When a role reaches a human stage (recruiter screen, intro call, one-way video,
panel), produce prep material the user can absorb fast and USE mid-call. Two
documents, and they do different jobs:

- **`CallPrep.md`** (or `VideoPrep.md`) — read beforehand. Carries the reasoning,
  the warnings and the truth guardrails.
- **`CueCard.md`** — open during the call. **Only what he says out loud.** No
  reasoning, no warnings, no do-not-say list: under pressure he needs the line,
  not the argument for it.

Anything changed in one gets changed in the other, in the same turn. Two documents
that disagree are worse than one document.

## When to use
- An interview/screen/video invite arrives (which is also a tracker write —
  `workflows/track_application.md` — in the same turn).
- "Build call prep", "prep me for X", "make the video script".

## Where it lives
In the row's package (almost always `output/sent/<Company>_<Role>/`), rendered to
PDF with `tools/render_notes_pdf.py`. Prep docs are INTERNAL: as long as they need
to be (that renderer does not shrink the type to hit a page count unless you ask
it to), never linted, never sent. The tracker notes name the prep file so a future
session finds it.

⚠️ **Do not render prep docs with `render_letter_pdf.py`.** That one is a letter
layout: it treats everything above the "Dear" salutation as address lines, so a
prep doc came out with its `###`, its `-` bullets and its table pipes printed as
literal characters, and any `**bold**` spanning a line wrap showed its asterisks.
It was wrong for months (fixed 2026-09-02) and nothing caught it, because nothing
in this repo reads a rendered PDF back.

## Order of work
1. **Read the package first**: `JD.md`, the sent letter and CV (what the
   interviewer is holding), tracker notes. The JD's own phrasing is the keyword
   list.
2. **Profile the interviewer** (LinkedIn if the user pastes it, else name and
   role): background, how technical, what THEY screen for. This calibrates
   everything else.
3. Research the company only where it changes what the user says (why-this-job,
   salary, business model). Verify before it goes in, see Facts below.
4. Write `CallPrep.md` in the order the call runs, which is also the order he
   will want to re-read it in:
   1. who the interviewer is, and what that means for the answers
   2. what this round is scoring (how it differs from the last one, their values)
   3. how to build an answer (the shape, and the decision moves)
   4. the opener
   5. the story bank, **indexed by the question that triggers each story**
   6. the questions you can predict, including salary and location
   7. what to do when he doesn't know, or stalls
   8. questions to ask
   9. watch-outs
   10. later rounds and other interviewers, clearly labelled not-for-this-call
5. Distil `CueCard.md` from it: the opener, how to shape an answer, one block per
   story (trigger line, then the beats, then the line to land on), the predictable
   answers, and the questions to ask. **Strip every warning and every explanation
   of why a story works.** Those live in the prep.
6. Update the tracker row (status/stage, last_contact, next_followup, prep path).

## Profile the ROLE they hold now, not the career that got them there
**The lesson from 51D round 2 (2026-09-03), and it cost the most of anything in that prep.**

Graham Dodds was profiled from his CV: MMath, eighteen years in credit risk and analytics,
so the prep predicted a numerate interrogator who would probe mechanism and catch vagueness.
Wrong axis. His CV describes **what he can follow**. His current job describes **what he is
testing**, and he stated it in the first three minutes: he is the least technical person in
the company, deliberately excluded from code, and *"your ability to explain technical,
complex subjects to me is a good indicator for how you'd be able to work with your
clients."*

He then asked eight questions that were all one question: **how do you know it worked, how
would you know it broke, how do you know when the model is wrong, why do engineers test.**
The prep had prepared depth of evidence. The interview tested clarity of transmission.

So, before writing anything:

- **What is this person accountable for on Monday morning?** That is the question they are
  really asking, in disguise.
- **What does hiring wrong cost THEM personally?** For a delivery owner it is a client
  relationship; for a CTO it is code someone else maintains; for a founder it is money.
- **Their career history tells you the LEVEL to pitch at, not the SUBJECT.** A former
  engineer who now runs delivery can follow the mechanism, but is marking whether the
  client could.

## The retell test — the one that would have caught it
For every story, write the **one sentence a non-technical listener could repeat to a
colleague afterwards**. If the story cannot survive that compression, it will not survive
the room. In a consultancy this is not a simplification, it IS the assessed skill.

The best moment of the 51D call was in none of the prep: *"a headless system breaks the site
into several parts, so when you change one, the others stay consistent."* No jargon, no
numbers, instantly retellable. Every story needs that sentence written next to it.

## Audience calibration — the first decision, it changes every section
- **Non-technical screener** (recruiter, talent acquisition, HR): their job is
  building a summary they can retell to the hiring manager, so make it repeatable.
  Plain English ONLY: give a do-not-say list of jargon (schema, API, RAG, repo…)
  with translations ("I built the database it all runs on"). Ex-agency recruiters
  ask salary and availability early and plainly, so have the answer and the range
  ready.
- **Technical interviewer** (engineer, founder): precision beats simplicity, and
  vagueness reads worse than jargon. Use their own vocabulary (a data engineer
  hears pipelines, schemas, dashboards; a web engineer hears components, APIs,
  deploys). Depth goes in their follow-ups, not in the monologue.
- **Operator or commercial leader** (COO, delivery lead): they score decisions,
  not syntax. Every story needs the option that was rejected and the reason, plus
  a number they can write down. Keep the stack at data level.
- Same facts, three languages. Never reuse a prep doc across audiences unedited.

## Prep the FORMAT of the round, not just the content
A "competency" label was read as behavioural (tell me about a time…) and the story bank was
indexed that way. The actual round was a **craft walkthrough plus think-aloud problems**, and
the think-aloud section, the most heavily weighted part of the interview, had five bullets
in nineteen pages. Ask which shape it is, and if unknown, prepare the method for each:

| Shape | What it looks like | What to prepare |
|---|---|---|
| **Craft walkthrough** | "Tell me about the last thing you built, and how you knew it worked" | ONE project chosen because its follow-ups are survivable, with the how-do-you-know answer ready |
| **Think-aloud problem** | "5,000 CVs, find the duplicates" | The method, not an answer: define the term, name the cost of each error, cheapest pass first, say the assumption, say what you'd hand over |
| **Behavioural** | "A time you received difficult feedback" | Three stories, each with the rejected option named |
| **Pair programming** | Live coding with a CTO | Failure modes and inputs before the happy path; say what you'd test |

**For a think-aloud problem, the four moves are always the same** and they are worth more
than any domain knowledge: (1) ask what the term means before solving, (2) **name what it
costs to be wrong in each direction, because it is almost never symmetric**, (3) cheapest
deterministic pass first and the model only on the residue, (4) under a deadline **cut scope
and say what you didn't do**, never add parallelism.

## Volume: three, not fourteen
The 51D prep ran to nineteen pages with fourteen stories. Under pressure a person holds
about three. A long prep doc teaches that everything matters equally, which is the opposite
of what it should teach. **Pick three stories before the call and mark them in the doc.**
Everything else is a reserve, and should be labelled as one.

## The truth ledger — one table, not scattered warnings
Every ⚠️ caveat sat in a different section from the story it constrained, and under a
follow-up the caveat did not arrive: a project whose CI is a type check, a lint and a build
was described as having scheduled monitoring, because the monitoring exists on a DIFFERENT
project of the user's. **Blending two real systems into one claim is the failure mode**, and
it is far more likely than inventing something outright.

So every prep doc carries one table, near the front:

| Claim | Which project | Evidence | What is NOT true |
|---|---|---|---|

Verify each row against the repository before the call, not from an earlier prep doc.
Second-hand facts decay. **If a claim cannot be checked in ten minutes, it does not go in
the doc.**

## Tone: assume goodwill, because fear inflates
The 51D prep framed the interviewer as an examiner who would catch a weak story ("he ran
fraud, so spotting one that does not hold up is a trained reflex"). The actual call was warm,
and he said outright that changing your mind counted in the candidate's favour.

That framing is not harmless. **A candidate who believes he must impress a sceptic reaches
for the impressive version of a story instead of the true small one** — which is exactly how
"the vendor emailed me" became "scheduled automated tests caught it". Write prep that makes
the user comfortable being unimpressive and accurate. The correct instruction is: *the
smallest true answer beats the largest defensible one.*

## Plain language — the doc is written for the MOUTH
Prep is read once and then spoken under nerves, so anything the user cannot say
naturally is dead weight. Two rules, and the second one is the one that gets
skipped.

**1. Sentences that survive being said aloud.**
- **Every sentence resolves at its own full stop.** No clause that points backward
  ("…done for organisations that can't"). If the listener has to re-read it, the
  sentence is broken, and on a call nobody can re-read.
- **Short sentences, cut in half wherever the mouth stumbles.** Reading the whole
  thing out loud once is mandatory before it ships.
- **Repeating yourself is GOOD out loud** ("Most companies don't have that person.
  The FDE role is that person."). Written-prose rules against repetition do not
  apply.
- Spoken idiom over written English: "I've lived this" not "I have seen both
  sides"; "explaining to" not "translating for"; "underneath that there's" not
  "under that sits".
- **Cue lines, not scripts.** Every opener ends with a list of 5 to 7 fragments,
  short enough for a sticky note. Reading a script aloud is audible; fragments
  sound like someone who knows their own work.
- Mark **the paragraph that compresses to one line** if the interviewer wants to
  drive, and match the real slot (a 20-minute call is a 90-second opener, their
  questions, and two or three of yours, not six).

**2. No jargon the user cannot unpack if asked.** A term he cannot explain is a
trap, because the follow-up is always "what do you mean by that?". Write what the
thing does, not what it is called: "logins on the endpoints" not "authenticated
endpoints"; "a script safe to run more than once" not "idempotent"; "an automated
check" not "a guard"; "a limit on days of supply" not "a days-of-supply ceiling".
Keep a technical term ONLY where the interviewer's own background makes it the
precise word, and then make sure the doc says what it means.

## Confidence — engineered, not exhorted
- **Never confess a gap** (memory `no-gap-confessions` applies to SPEECH too).
  Fold it forward: what he owns, what he's extending, what he'll take off their
  plate. If an answer contains "not yet / only / I haven't", rewrite it.
- One claim that could be checked beats ten hedges. First person, active: "I want
  to be the person who…" never "I'd love the opportunity to…".
- **End answers with a full stop, not a fade.** Plan the stop: "Then STOP. Let him
  ask." Silence after a strong answer is the confident move.
- Anchor every ambition to evidence (a system, a number) in the same breath.

## Facts — the truth gate for prep docs
- `never-invent-unevidenced-facts` covers researched employer facts too. A
  WebSearch result summary is a LEAD, not a source; cite only what a fetched page
  says, and when a fetch contradicts a summary, the fetch wins ("Ready in Six").
- Anything unverified is either cut or explicitly marked unverified with a
  do-not-assert instruction. Better still, turn it into a question for the
  interviewer: asking never backfires, asserting does.
- **Put the truth guardrails next to the story they constrain**, not in a
  footnote. If a project has no test suite, or every order through it is a test
  order, or a demo's numbers are invented, the doc must say so in the words the
  user would use out loud, so the caveat arrives before the interviewer asks for
  it.
- Salary bands: evidence for the RIGHT market and level (published UK data or
  clearly-flagged inference; US bands don't convert). State the derivation in the
  doc so the user can judge it. Update the band when the call reveals the truth.
- The call's OWN facts outrank all research: after the call, write what was
  actually said (pay structure, process stages, team shape) into the package
  (transcript or summary) and the tracker, and correct the prep doc's assumptions.

## One-way video variant
Script as timed cue lines (60 to 90 seconds hard cap; reviewers watch dozens):
who → one proof system → why-THIS-company (the specific thing only this user can
say) → close. Mechanics matter: look at the lens not the preview, cue lines beside
the camera, energy up 10%, two takes maximum, and read the portal's instructions
before recording because some cap the attempts.

## Tools
| Tool | Role |
|---|---|
| `tools/render_notes_pdf.py` | render prep docs and cue cards to PDF |
| `tools/render_letter_pdf.py` | letters only — it is a LETTER layout, see above |
| `tools/tracker/query.py` / `set_fields.py` / `sheets_set_status.py` | stage + notes writes around the prep |
| WebSearch / WebFetch (agent) | company/interviewer research, subject to the Facts gate |
