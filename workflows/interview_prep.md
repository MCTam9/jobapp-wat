# Workflow: interview_prep

## Objective
When a role reaches a human stage (recruiter screen, intro call, one-way video,
panel), produce prep material the user can absorb fast and USE mid-call. Two
documents, and they do different jobs:

- **`CallPrep.md`** (or `VideoPrep.md`) — read beforehand. Carries the reasoning,
  the warnings and the truth guardrails.
- **`CueCard.md`** — open during the call. **Only what they says out loud.** No
  reasoning, no warnings, no do-not-say list: under pressure they needs the line,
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
4. Write `CallPrep.md` in the order the call runs, which is also the order they
   will want to re-read it in:
   1. who the interviewer is, and what that means for the answers
   2. what this round is scoring (how it differs from the last one, their values)
   3. **the think-aloud flow (FRAME / STAKES / SHAPE / EDGES / DELIVER), plus three
      problems from THIS employer's domain worked end to end in spoken sentences.**
      For any round that is not purely behavioural this is the largest section,
      because it is the part they loses points on. See the flow below.
   4. the opener, carrying **exactly one line marked MUST BE SAID, unprompted,
      inside the first two minutes**. A screen can run its whole length without
      ever asking for a project, so the doc names the sentence to VOLUNTEER
      rather than the sentence to have ready. Put it before the point where the
      interviewer takes over the agenda, and keep it the same measurement every
      time, so it is the thing that gets written down.
   5. the story bank, **indexed by the question that triggers each story**, each with
      its inevitable follow-up answered in the same block
   6. the questions you can predict, including salary and location. **Salary is
      written as BOTH branches, never one.** A fallback with no counterpart is
      not a fallback, it is a script: write what to say when they name a band
      first (name no number) as well as what to say when pushed.
   7. what to do when they doesn't know, or stalls
   8. questions to ask, **ordered curiosity first and process last**. What is
      asked first is what the candidate appears to care about. If the invitation
      named a subject ("happy to answer any questions about the position and
      company"), at least half the questions are on that subject and the first
      one must be. Stages, the hiring bar, and "what will they want more detail
      on" all CLOSE; they never open.
   9. watch-outs
   10. later rounds and other interviewers, clearly labelled not-for-this-call

   Then **run the gate**, which checks the mechanical half of the above:

   ```bash
   python tools/quality/lint_prep_doc.py --package output/sent/<Company>_<Role>
   ```

   Hard: no must-say line, a one-branch salary answer, a first question about
   process, an em-dash. Advisory: no truth ledger, a cue card missing the
   must-say line. It is a tool rather than a paragraph because all three of
   those defects reached a real call AFTER being written into this file as
   prose, and prose at the bottom of a workflow is read once the doc is already
   written.
5. Distil `CueCard.md` from it: the opener, **the five step names in one line**, one
   block per story (trigger line, then the beats, then the line to land on), the
   predictable answers, and the questions to ask. **Strip every warning and every
   explanation of why a story works.** Those live in the prep. The five steps go on
   the card as bare labels, never as a worked example: under pressure they needs the
   sequence, and a worked example on the card is a script waiting to be read out.
6. Update the tracker row (status/stage, last_contact, next_followup, prep path).

## Profile the ROLE they hold now, not the career that got them there
**The lesson from a data consultancy's second round (2026-09-03), and it cost more than
anything else in that prep.**

The interviewer was profiled from their CV: a maths degree and eighteen years in credit risk
and analytics, so the prep predicted a numerate interrogator who would probe mechanism and catch vagueness.
Wrong axis. Their CV describes **what they can follow**. Their current job describes **what they are
testing**, and they stated it in the first three minutes: they are the least technical person in
the company, deliberately excluded from code, and they said outright that how well a
candidate explains technical work to them predicts how well that candidate will work
with clients.

They then asked eight questions that were all one question: **how do you know it worked, how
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

The best moment of that call was in none of the prep: *"a headless system breaks the site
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
| **Think-aloud problem** | "5,000 CVs, find the duplicates" | The FLOW below, rehearsed on 3 problems from the employer's own domain. Never an answer to memorise |
| **Behavioural** | "A time you received difficult feedback" | Three stories, each with the rejected option named |
| **Pair programming** | Live coding with a CTO | Failure modes and inputs before the happy path; say what you'd test |

## The think-aloud flow — five steps, and they do not change
The single most transferable thing in this workflow. It is worth more than any domain
knowledge, because the interviewer usually says outright that the answer is not what is
being marked. **When they say "I'm not testing if you get the right answer", the reasoning
IS the artefact, and reasoning is invisible unless spoken.** An answer delivered whole is
not a high mark with the workings omitted, it is an unmarkable one.

Budget below is for a five to seven minute problem, which is what that round's was.

| Step | What it does | Time |
|---|---|---|
| **1. FRAME** | restate the goal as an OUTCOME, name at most two unknowns, then state an assumption out loud and continue without waiting for permission | 30-45s |
| **2. STAKES** | *"two ways to be wrong and they are not equal: A costs ___, B costs ___, so I'd rather be wrong in B"* | 20-30s |
| **3. SHAPE** | cheapest first, **and say why that order**: free deterministic pass, then heuristics into a REVIEW QUEUE never an auto-action, then the model on the residue only | 60-90s |
| **4. EDGES** | volunteer two cases that break it, and say which you'd handle and which you'd accept | 30-45s |
| **5. DELIVER** | the artefact, the boundary (what you did NOT do), and the decision rule for anything ambiguous | 20-30s |

Notes that carry the weight:

- **Step 2 is the highest-scoring twenty seconds available and the one candidates skip.**
  Almost every problem in this family has a silent loss on one side and a visible nuisance
  on the other. Find the silent one; that is the one to avoid. It also makes every later
  decision defensible, because they all point back at it.
- **Step 1 asks about the PROBLEM, never about the question.** "So you want me to design a
  job application system, is that right?" asks about the question, and made the interviewer
  restate the brief a third time.
- **Step 4 is where points are lost invisibly.** Every follow-up the interviewer asked (same name,
  changed name, which copy to keep) was an edge case they could have raised themselves. The same
  content scores differently depending on who said it first.
- **The reflex outside the five: when they change a constraint, the answer is always
  SUBTRACTION.** Deadline shortens, budget shrinks, scale grows: reply with what you REMOVE
  and what you HAND OVER. They answered a shortened deadline by adding parallel sub-agents,
  and the follow-up ("why wouldn't you have done that anyway?") has no escape from inside
  that answer, because it concedes the first answer was not the best one.

**What this means for the prep doc you write:** the think-aloud section carries the five
steps once, then **three problems from the employer's own domain worked end to end in
spoken sentences** (a consultancy gets client-data problems, a fintech gets reconciliation,
an AEC firm gets drawings or registers). Not a method summary, not an answer bank. A worked
example is the only form that shows pacing.

### Write them as SENTENCES HE SAYS, never as steps they follows
That consultancy rejected them on 2026-09-05 and the interviewer named the reason: *"your answer read
more as a prepared list of steps than working through the problem in the moment."* They had
in fact spotted the hardest edge case unprompted (two different people sharing a name), so
the thinking happened. It came out as a delivered list, because that is what a numbered
prep list trains.

**A step gets recited. A sentence gets spoken.** So every think-aloud move in a prep doc is
written as a quoted line in their own voice, and the prep says explicitly that the finished
answer scores nothing:

> *"I'm not testing if you get the right answer"* means the answer is not the artefact. The
> reasoning is. Reasoning is invisible unless spoken, so an answer delivered whole is not a
> high mark with the workings omitted, it is an unmarkable one.

Three concrete rules that came out of that transcript, all cheap to check in a draft:

- **Ban "the agent" as the subject of a verb.** Across one answer they said "get the agent to
  organize", "get the agent to retrieve", "compared by the agent doing the retrieval". In an
  answer about their reasoning, each one hands the reasoning to a model. Every verb takes "I",
  or names the specific mechanism and why it was chosen.
- **Answer the follow-up before it is asked.** "How do you know it worked" is always
  followed by "how would you know it broke". They answered the literal question and stopped,
  four times in a row, until the interviewer had summarised their own answer back to them. The
  prep must pair every question with its inevitable second half.
- **Say the unsure part out loud, once per answer.** The interviewer asked for this by name:
  *"including the parts you're less sure about."* Locating the edge of your own knowledge
  reads as confidence, not doubt.

Full dissection of that call, with the drills, in
the package's `ThinkAloud_Practice.md` (in the gitignored `output/` tree).

**The prep's own model answers must pass this test too.** The `ModelAnswers` doc written
after round 2 answered the duplicate-CV question as a numbered three-pass list. Delivered
verbatim it would have earned exactly the criticism above.

## Rehearsal beats preparation, so offer it
A prep doc is read once and produces recognition, not fluency. That feedback was about
delivery under pressure, which reading cannot fix. **After handing over any prep doc for a
round with a live-reasoning component, offer to run a mock**: give one problem from the
employer's domain, play the interviewer with the follow-ups they will actually ask
(mechanism, edge case, tie-break, shortened deadline), then dissect against the five steps
immediately. It costs nothing and it is the only part of this workflow that changes the
behaviour rather than the knowledge.

The drills they practises between rounds, and the failure modes each one targets, are in
the package's `ThinkAloud_Practice.md`. Reuse it for any employer; it is not specific to one.

**When a rejection arrives with substantive feedback, that is a workflow input, not an
ending.** Write the dissection against the transcript while both exist, name the fix
mechanically (a sentence to say, a word to ban), and fold anything general back into this
file. That is how that loss produced the flow above.

## Volume: three, not fourteen
That prep ran to nineteen pages with fourteen stories. Under pressure a person holds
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
That prep framed the interviewer as an examiner who would catch a weak story ("they ran
fraud, so spotting one that does not hold up is a trained reflex"). The actual call was warm,
and they said outright that changing your mind counted in the candidate's favour.

That framing is not harmless. **A candidate who believes they must impress a sceptic reaches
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

**2. No jargon the user cannot unpack if asked.** A term they cannot explain is a
trap, because the follow-up is always "what do you mean by that?". Write what the
thing does, not what it is called: "logins on the endpoints" not "authenticated
endpoints"; "a script safe to run more than once" not "idempotent"; "an automated
check" not "a guard"; "a limit on days of supply" not "a days-of-supply ceiling".
Keep a technical term ONLY where the interviewer's own background makes it the
precise word, and then make sure the doc says what it means.

## Confidence — engineered, not exhorted
- **Never confess a gap** (memory `no-gap-confessions` applies to SPEECH too).
  Fold it forward: what they owns, what they's extending, what they'll take off their
  plate. If an answer contains "not yet / only / I haven't", rewrite it.
- One claim that could be checked beats ten hedges. First person, active: "I want
  to be the person who…" never "I'd love the opportunity to…".
- **End answers with a full stop, not a fade.** Plan the stop: "Then STOP. Let them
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

## The live drill (2026-09-08)

After the prep doc is ready, offer a mock interview. The agent plays the interviewer in chat, asking one question at a time and waiting for an answer, then following up with the natural next question unprompted. Each conversation covers three exchanges (the original question, a follow-up, then a tiebreak or edge case). Stop after three exchanges and move to the next story, which means the drill covers all three stories from the prep doc and takes about fifteen to twenty minutes.

What the agent watches for: answers read as recited steps instead of live reasoning, the word "the agent" appears when the user should own the reasoning, or claims in the answer do not match the truth ledger. After the drill, write a two-line debrief into the tracker row via `tools/tracker/set_fields.py`, identified by company and position: one line on what went well, one on what to sharpen. Do not run this drill close to the actual call: it is practice before, not warm-up.

**The system never provides assistance during the live call itself.** Employers treat it as fraud, it is detectable by latency and answer quality on follow-ups, and it risks the application far more than any gain from a perfect answer. The drill is a separate session, and nothing touches the interview itself except the user's own thinking.

## Why those rules exist: three calls, three defects

Each of these was recorded here as a lesson, and the next prep doc reproduced a
sibling of it, because a lesson at the bottom of a file is read after the work is
done. They are now rules in Order of work step 4 and checks in
`tools/quality/lint_prep_doc.py`. The narratives stay because a rule whose origin
has been deleted is a rule that gets deleted next.

## Two failures from a recruiter screen (2026-09-09)

A fifteen-minute screen with a non-technical agency-trained recruiter. The prep
was good and the call went well, and it still lost ground in two specific ways
that were both prep design faults rather than nerves. Both fixes are cheap.

### A prepped number is a number that gets said

The prep said: ask for their band first, do not volunteer, and **if pushed**,
say a range. The candidate did the hard part correctly. He deflected the "what
are you looking for" question straight back and she answered with the band.

Then he named his own number anyway, unprompted, and it sat in the lower-middle
of the range she had just quoted. He was never pushed. The fallback line was in
his head, so it came out.

**The prep had scripted the bad outcome and left the good one blank.** That is
the actual defect. When the deflection WORKS and they answer first, there is
nothing left to say about money, and the prep must say so in as many words:

> They answered first. You have won the exchange. Name no number. "That range
> works for me, and I'd want to land where the level lands once the team has
> seen my work." Then move to your next question.

Rule: **every prepped fallback needs its counterpart for the case where the
tactic succeeds.** A fallback with no counterpart is not a fallback, it is a
script.

Recovery, if it has already happened: do not reopen it in the same conversation
or the next one, which reads as erratic. Nothing is agreed, and "expecting" is
not "accepting". The revision belongs at offer stage and needs a cause the later
rounds supply, which is scope: having seen the actual scope, this sits higher in
your band.

### A logistics-shaped screen may never ask for a project

Twelve minutes, and not one number and not one named project were said out loud.
The prep carried a truth ledger of nine evidenced claims and an opener built
around a single headline measurement, and none of it was used.

It was not forgotten. **The opening was never created.** An agency-trained
recruiter asks background, then money, availability, location and process, and
never says "tell me about something you built". The prep correctly predicted the
logistics order and drew the wrong conclusion from it: have those answers ready.
That is necessary and not sufficient.

The recruiter is writing a summary for the hiring manager. If the summary reads
"builds agentic systems for clients end to end", that is every other applicant.
The summary is the deliverable of the call, and it can only contain what was
said.

Rule: **in a screen with a non-technical recruiter, one number goes in the
first ninety seconds, unprompted, and it does not wait for a question.** Attach
it to the background answer rather than holding it for a project question that
may never come. One sentence is enough, and it should be the same measurement
every time so it is the thing that gets written down.

Corollary for prep docs: mark exactly one line in the opener as **must be said**,
and put it before the point where the recruiter takes over the agenda.

## The invitation names the subject. Ask about that subject. (2026-09-10)

A screen invitation that says "we can answer any initial questions you might have
about the position and company" has told you what the questions should be about.

A first draft of one prep doc answered that with a question set weighted toward
the recruiter's own background, how the role was scoped, what the stages are, and
what objection the hiring manager would raise. Every one of those is a good
question. Together they are the wrong set, because all of them are about getting
the job and none is about doing it. Asked in that order of a Head of Talent
Acquisition, whose whole job is judging motivation, the read is someone
interested in the process rather than the work.

**What you ask FIRST is what you appear to care about.** So:

- **Open on the work.** The best question in the rewritten set turned out to be
  one about who the software would serve ("how much of this serves the
  site-based teams versus the office teams, because those needs look quite
  different"). It is genuine curiosity, it demonstrates domain understanding
  without claiming any, and it is answerable by a non-technical interviewer.
- **Then the company**, where the question is really about the job underneath:
  operating across several countries changes data residency, scheduled jobs and
  who is on call, so asking about the spread is asking about the work.
- **Rapport questions about the interviewer come after that**, not first. They
  are strong, and they are still about them.
- **Process, stages and the objection question close.** Last is the right place
  for them, not the only place they could go.

Rule: **when an invitation names what it will answer, at least half the questions
must be on that subject, and the first one must be.** The process questions do
not disappear, they move behind the curiosity ones.

## Tools
| Tool | Role |
|---|---|
| `tools/quality/lint_prep_doc.py` | gate the prep doc before the call: must-say line, both salary branches, question order |
| `tools/render_notes_pdf.py` | render prep docs and cue cards to PDF |
| `tools/render_letter_pdf.py` | letters only — it is a LETTER layout, see above |
| `tools/tracker/query.py` / `set_fields.py` / `sheets_set_status.py` | stage + notes writes around the prep |
| WebSearch / WebFetch (agent) | company/interviewer research, subject to the Facts gate |
