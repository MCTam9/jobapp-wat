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
In the row's package (almost always `output/2_active/<Company>_<Role>/`, since a role at a human stage is live), rendered to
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

   **Then read the transcripts. This step is not optional and it was missing
   until 2026-09-20.** Every prior call is recorded verbatim:

   ```bash
   ls output/{2_active,3_closed}/*/CallTranscript_*.md output/{2_active,3_closed}/*/CallReview_*.md \
      output/{2_active,3_closed}/*/VoiceScreen_Transcript_*.md
   ```

   Read at least the most recent one and any from a comparable round. They are
   the ONLY ground truth in this repo about what interviewers actually ask, and
   everything else in this file is an abstraction of them that decays.

   Two things to take from them, neither of which is in the abstraction:

   - **What was actually asked.** In a 2026-09-03 second round, all eight
     questions were one question asked eight ways, about verification. None of
     the fourteen prepared stories scored.
   - **HOW THE USER ACTUALLY TALKS.** Measured on the 2026-09-15 screen, across
     125 of his sentences: he opens sentences with "So" at 27 per 1000 words,
     uses "yeah" at 16, "really" at 10, "kind of" at 7. He begins **zero**
     sentences with When, Where, If, Because or While. Prep written without
     reading him produced 6 fronted subordinate clauses and almost no discourse
     markers, and he rejected the lines on sight: *"this is not how I talk."*

     A spoken line that does not match that register will not be said, because
     the mouth refuses it under pressure. Write from the transcript, not from
     memory of what good prose sounds like.
   **Then pick the stories from the index, not from memory. Required, every prep,
   unprompted (added 2026-11-18).**

   ```bash
   python tools/matching/match_stories.py --package output/2_active/<Company>_<Role>
   ```

   It tags every requirement line of `JD.md` and every problem in
   `profile/project_index.json` with one vocabulary, then picks the three projects
   that together cover the most requirement weight. Company blurb counts for
   nothing, nice-to-haves count half, and each pick earns only what the earlier
   picks left unanswered, so the three are complementary. The report lands in the
   package as `StoryMatch.md` (internal, never sent).

   Why it is a step and not a habit: a design-to-CAD AI role was prepped with
   stories chosen from what had worked in earlier calls. The role's FIRST stated
   need, polished user-facing applications, was answered by none of the three, and
   a project that encodes hard constraints as checks that refuse to ship was never
   considered. The user found it by asking "are those the best examples in my
   portfolio". That question is now this command.

   How to use the output:
   - **Start from its three.** Override only for a stated reason written into the
     prep doc (the interviewer's background, a must-say line that needs a specific
     project, a truth ceiling too low for this room). An override with no reason is
     recall winning again.
   - **"Requirements no project covers"** are gaps. They go in the truth ledger as
     NOT true and are never claimed; fold them forward per `no-gap-confessions`.
   - **"Requirements the picks miss but another project covers"** are NOT gaps. They
     name the project that answers them; that is a reason to override a pick. Until
     2026-11-27 both lists shared the "gaps" heading, and a prep was told a RAG
     pipeline the user had built was something never to claim.
   - **"Requirement lines no tag recognised"** are vocabulary gaps. Extend the
     index's vocabulary when the line is a real skill, ignore it when it is a trait
     ("curious", "resourceful") that no project can evidence.
   - **Keep the index current.** When a project is added to or changed in
     `master_profile.json`, update its entry in `profile/project_index.json` in the
     same turn: problems solved, tags, retell sentence, truth ceiling. A stale index
     recommends yesterday's portfolio.

2. **Profile the interviewer** (LinkedIn if the user pastes it, else name and
   role): background, how technical, what THEY screen for. This calibrates
   everything else.
3. Research the company only where it changes what the user says (why-this-job,
   salary, business model). Verify before it goes in, see Facts below.
4. Write `CallPrep.md` in the chronological order the call actually runs, which
   is also the order they will want to re-read it in:
   1. **who's in the room, and what this round is scoring** (interviewer role,
      audience calibration, how this round differs from the last one, language rule)
   2. **the opener**, carrying **exactly one line marked MUST BE SAID, unprompted,
      inside the first two minutes**. A screen can run its whole length without
      ever asking for a project, so the doc names the sentence to VOLUNTEER
      and not the sentence to have ready. Put it before the point where the
      interviewer takes over the agenda, and keep it the same measurement every
      time, so it is the thing that gets written down. (If the round includes a
      live demo or work walkthrough, place **Showing your work** immediately after
      the opener.)
   3. **the story bank**, **indexed by the question that triggers each story**, each
      with its inevitable follow-up answered in the same block
   4. **thinking out loud: priorities, scenarios, and likely questions** — one
      unified Q&A playbook for the whole conversation:
      - *how to answer* at the top: the five moves (`FRAME / STAKES / SHAPE /
        EDGES / DELIVER`), the three-beat rule for quick scenarios, and what to
        say when they doesn't know or stalls
      - *A. big domain problems*: three problems from THIS employer's domain
        worked end to end in spoken sentences (largest subsection for any round
        that is not purely behavioural; see the flow below)
      - *B. "how would you react if..." scenarios*, grouped by theme (e.g. tools
        & reliability, people & priorities, clients/domain)
      - *C. practical & logistics questions*, including salary and location.
        **Salary is written as BOTH branches, never one.** Write what to say
        when they name a band first (name no number) as well as what to say when
        pushed.
   5. **questions to ask**, **ordered curiosity first and process last**. What is
      asked first is what the candidate appears to care about. If the invitation
      named a subject ("happy to answer any questions about the position and
      company"), at least half the questions are on that subject and the first
      one must be. Stages, the hiring bar, and "what will they want more detail
      on" all CLOSE; they never open.
   6. **watch-outs & truth ledger** (watch-outs, the single truth-ledger table,
      and later rounds or other interviewers clearly labelled not-for-this-call)

   Then **run the gate**, which checks the mechanical half of the above:

   ```bash
   python tools/quality/lint_prep_doc.py --package output/2_active/<Company>_<Role>
   ```

   **Hard** (structure): no must-say line, a one-branch salary answer, a first
   question about process, an em-dash.

   **Advisory** (texture, added 2026-09-20). These enforce rules that were
   already written below in this file, four separate times, and reproduced every
   time because prose is read after the doc is written:

   | Check | The rule it enforces |
   |---|---|
   | `SLOT` | spoken words must fit the half of the slot that is his |
   | `SCRIPT` | cue lines, 5 to 7 fragments, never a paragraph to read out |
   | `VOICE` | banned phrases AND the aphorism register (see below) |
   | `JARGON` | no term he cannot unpack in one breath |
   | `THINKALOUD` | the section step 4.3 calls the largest, absent from 11 of 13 real docs |
   | `RETELL` | one plain sentence per story |
   | `AGENT` | "the agent" as the subject of a verb |

   `--strict-texture` promotes them to hard. They ship advisory because
   hard-failing a doc two days before a real interview is how a gate gets
   bypassed permanently.

   **What VOICE actually measures, and why it is not a word list.** On
   2026-09-20 the user rejected two prepped lines with *"this is not how I
   <!-- lint-allow-rather-than: naming the banned phrase is the point of the paragraph -->
   talk"*, and the obvious reading was that "rather than" was the problem.
   <!-- /lint-allow-rather-than -->
   Measured against 125 of his own recorded sentences, he uses that phrase MORE
   than the prep doc did (3.4 against 4.0 per 1000 words). It is not the
   discriminator. What is: he opens **zero** of 125 sentences with a fronted
   subordinate clause, and the prep doc opened six. A fronted clause plus a
   balanced antithesis is the register of a written maxim, and a maxim is the
   one thing a nervous mouth will not say. So the check fires on the
   CONSTRUCTION, and on the absence of his discourse markers, never on
   vocabulary alone.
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
| **Curveball** | "Of 10 random people in your life, how many dislike you?" | The PARTITION move below, drilled aloud on 3 absurd questions. There is nothing to look up |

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

## The curveball: a question with nothing in it to look up (2026-09-16)
Sourced from outside this system and labelled as such, because the provenance is weaker
than everything else in this file. A career YouTuber recounts being asked how many of ten
random people in his life would dislike him. He answered with a partition he invented on
the spot; the interviewer told him afterwards it was not the answer she wanted, and he
passed the round anyway. That is n=1 and it is an anecdote. It is kept because it is an
anecdote from the **interviewer's** side of the table, and it says exactly what the
five-step flow above says: the finished answer is not what is being marked.

**A curveball is not a think-aloud problem.** A think-aloud problem has a real structure
waiting to be found, and the five steps find it. A curveball has no structure at all, so
the move is to build one and say out loud that you built it. That is the whole technique,
and it is the only shape in the table with no material behind it to prepare.

Three sentences, in this order.

> *"Let me split that into ___ and ___, mostly because it keeps the arithmetic easy."*

Name the partition and admit why it was chosen. Choosing a tractable split IS the skill;
implying it was the only possible split is the dodge.

> *"For the first group I'd say about ___, because ___."*

One number per bucket, each with its own one-clause reason. Every sentence has to survive
on its own, because sentences are what get marked, not the total.

> *"So call it ___ altogether, and the part I'd defend least is the ___ assumption."*

Add up, then locate the weakest joint before they do. Same rule as everywhere else here:
say the unsure part out loud, once per answer.

Three things that lose the round, all of them tempting:

- **Do not open by asking whether it has to be a work example.** That is asking about the
  question, and the step 1 rule holds here too: ask about the problem, or state an
  assumption and carry on. One clarifying question is a scope check. Three of them plus a
  restatement of the question is stalling, and it sounds like stalling from the other
  chair no matter how composed it feels from this one.
- **Do not announce a framework.** "Let me structure this", MECE, and the rest of the
  consulting case vocabulary read as performance in an engineering room. The partition
  does the work. Naming the method does not, and it invites a question about the method.
- **Do not reach for a real number you do not have.** A made-up precise figure is the
  failure this workflow already records under tone: pressure inflates claims. "About a
  third" with a stated reason beats "31%" with none.

### The drill
Three absurd questions, answered ALOUD, ninety seconds each, nothing written down first.
The page is not the point; the mouth is. Rotate them so none becomes a rehearsed answer:

- How many of the CVs this company receives were written by a model?
- What fraction of the code you wrote last month would you defend line by line in review?
- If the tool you lean on most stopped working tomorrow, how much of your week breaks?

A prep doc covers this shape in **one** block: the three sentences, and one worked example
in spoken voice. It never carries a bank of curveballs with model answers, because a bank
is the thing that trains recital, and recital is the defect the whole think-aloud section
exists to prevent.

## Rehearsal beats preparation, so offer it
A prep doc is read once and produces recognition, not fluency. That feedback was about
delivery under pressure, which reading cannot fix. **After handing over any prep doc for a
round with a live-reasoning component, offer to run a mock**: give one problem from the
employer's domain, play the interviewer with the follow-ups they will actually ask
(mechanism, edge case, tie-break, shortened deadline), then dissect against the five steps
immediately. It costs nothing and it is the only part of this workflow that changes the
behaviour, not the knowledge.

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

**3. The Customer-Facing Translation Standard (Plain-English Analogies).**
In AI Product Engineer, Forward Deployed, and Systems roles, the role is customer-facing:
explaining complex, non-deterministic AI behavior to domain specialists (architects, OEM
engineers, commercial leaders). Technical mastery is scored by whether you can explain
mechanisms through intuitive, everyday physical analogies, not by hiding behind jargon.
Lead with the plain intuition, then name the mechanism:
- **Logprobs vs Confidence:** The builder's text ("confirm what we agreed yesterday").
  The AI is 100% sure of the words, but there is no price or scope. Token certainty
  is not fact completeness. Confidence checks whether the necessary facts are present.
- **Schemas (Zod / Pydantic):** A strict digital form with boxes on a clipboard. It
  forces the AI into clean slots, and software still has to check what was filled in.
- **Runtime Tool Gating (The Stop Sign in Code):** The AI never decides what executes.
  The model proposes; deterministic software enforces the stop sign. If facts are
  missing (confidence below 0.6), the code halts and asks one clarifying question.
- **Progressive 3D Rendering:** Google Maps. Lightweight boxes and subsystem colours
  when zoomed out; high-detail red callout only where parts physically clash.
- **Silent Errors:** The elastic ruler. A CAD site measured in degrees looks totally
  plausible on screen, but the area is wrong by an amount that drifts with latitude.
- **Frontier Models in Backends:** A bright assistant who drafts options, while the
  company's tested engineering code validates the physics, signs the drawings, and runs
  the machines.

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
that were both prep design faults, not nerves. Both fixes are cheap.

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
it to the background answer. Do not hold it for a project question that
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
interested in the process, not the work.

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
| `tools/matching/match_stories.py` | pick the three stories: JD requirements matched against `profile/project_index.json`, complementary cover, gaps and vocabulary gaps reported |
| `tools/quality/lint_prep_doc.py` | gate the prep doc before the call: must-say line, both salary branches, question order |
| `tools/render_notes_pdf.py` | render prep docs and cue cards to PDF |
| `tools/render_letter_pdf.py` | letters only — it is a LETTER layout, see above |
| `tools/tracker/query.py` / `set_fields.py` / `sheets_set_status.py` | stage + notes writes around the prep |
| WebSearch / WebFetch (agent) | company/interviewer research, subject to the Facts gate |
