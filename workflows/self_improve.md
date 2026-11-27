# Workflow: self_improve

## Objective
Turn what broke or felt manual this session into a **committed change to the
system** — a tool fix, a new/extended tool, or a sharper workflow — so the same
snag is not re-hit next session. This is the deterministic, recurring version of
CLAUDE.md's "Self-Improvement Loop": a checkpoint that actually fires, not a habit
that might.

## When to use
- **End of any working session** (lightweight pass), before writing the HANDOFF
  `Retro / system-health` line.
- **Immediately after a failure** that you worked around and did not fix.
- On request: "critique the system", "what should we improve", "do a retro".
- Do NOT use mid-task if it would derail the user's actual request — note the snag
  and run this at the end.

## The WAT split
| Step | Who | Why |
|---|---|---|
| Judge what was friction, decide the fix's shape | **Agent** | Judgment |
| Validate the system still works after the fix | **Tool** `tools/doctor.py`, `pytest` | Deterministic |

## Inputs
| Input | Source |
|---|---|
| This session's friction | What you actually did — workarounds, manual steps, surprises, repeated effort |
| Current state | `HANDOFF.md` (recent entries), the workflow(s) you used this session |
| Health baseline | `python tools/doctor.py` (+ `pytest -q`) |

## Steps
1. **Critique — list the friction.** Be concrete and honest; quote what happened.
   For each item classify:
   - **Tool bug / gap** — a `tools/` script errored, missed a case, or didn't
     exist so you improvised. → fix or build the tool (never leave the logic in a
     chat heredoc; that violates the tool-vs-inline gate).
   - **Workflow drift** — the SOP's steps no longer match reality, or omit a
     constraint you learned (rate limit, naming quirk, edge case). → update that
     workflow.
   - **Doc/onboarding gap** — a new user would hit this too. → fix `SETUP.md`,
     `CLAUDE.md`, or `workflows/README.md`, and add a `doctor.py` check if it's
     mechanically verifiable.
   - **One-off** — genuinely won't recur. → record in the HANDOFF retro line and
     move on; do NOT over-engineer a fix for a non-recurring event.
2. **Prioritise.** Pick the one or two changes with the highest "pain × recurrence".
   Resist rewriting things that work — the goal is durable fixes, not churn.
3. **Apply the fix** following its owning workflow (e.g. extend a tracker tool per
   `track_application.md`). Respect: **do not create or overwrite a workflow
   without the user's OK** (CLAUDE.md) — propose the workflow diff and confirm.
4. **Verify.** Re-run `tools/doctor.py` (and `pytest -q` if a tool changed). A
   fix that breaks the health check isn't done.
5. **Record — and de-identify while you write, not afterwards.** Write the HANDOFF
   `Retro / system-health` line: what broke → what changed (file/tool/workflow) →
   "verified" or the open follow-up. If nothing broke, write "none"; an honest empty
   retro is a valid outcome.

   This step is where personal data gets into the repo, because recording an
   incident faithfully and naming the company involved feel like the same act. They
   are not. **Keep the date, the mechanism, the measurement and the consequence.
   Drop the proper noun.** See CLAUDE.md "Writing about incidents" for the full
   convention; the short version:

   - *"a large architecture practice"*, *"the interviewer"*, *"a scale-up"* — a role
     descriptor, never an invented company name. An invented name reads as a real
     fact and a future agent will try to reconcile it against the tracker.
   - Test data and CLI examples are the exception: those need a string with
     structure (a path, a dedup key), so they use the roster in CLAUDE.md.
   - Identity that is genuinely operational goes in a gitignored file
     (`HANDOFF.local.md`, `config/*.yaml`), which the tracked file cites by path.

   The lesson survives this intact. *"A large practice sifts on paper"* generalises;
   the same sentence with a company name does not.
6. **Check the gate.** `python tools/leakcheck.py --tree --require-denylist` before
   you commit. It scans every tracked and about-to-be-tracked file, content and
   filenames, against a denylist held outside the repository. A hit is fixed by
   removing the identifier, never by adding the term to the denylist. The
   `.githooks/pre-commit` hook and the `Write|Edit` hook in `.claude/settings.json`
   run the same check earlier; this step is the one that catches what the Bash tool
   wrote around them.

## Auditing advice that comes from outside the system (2026-09-16)
Career advice videos and posts are the main route by which "you should change the CV like
this" claims reach this repo, and they mix three things in one confident voice: real
experiments, vendor surveys, and the presenter's taste. Pull the text first, judge second.

```
python tools/scraping/youtube_transcripts.py --playlist "https://www.youtube.com/playlist?list=EXAMPLE" --out-dir .tmp/youtube
```

Captions only, never the video, and never job data: this is evidence for a critique, not a
scrape. Transcripts carry a timestamp per paragraph so a claim can be cited back to the
second it was made, which is the difference between "the video says 87%" and something
checkable. Output lands in `.tmp/` because it is disposable; what survives is the lesson.

Four questions before any claim earns a change, learned the hard way on a 21-video sweep:

1. **Whose data is it?** A run of "studies show" figures across an entire playlist traced
   back to one dataset, owned by someone selling a CV tool, over self-selected users of
   that tool. That is not a study, and sponsored segments in the same videos named the
   product being recommended.
2. **Observational or randomised?** "Tailored CVs get 84% more interviews" is people who
   tailor also being people who apply selectively to jobs they fit. The tailoring is a
   marker, not shown to be the cause.
3. **Does the effect size survive the base rate?** A lift quoted in percentage POINTS from
   a forced-choice study of hypothetical candidates cannot be added to a real funnel whose
   interview rate is a few percent. Two numbers from two populations do not compose.
4. **Can it be checked here instead?** This repo holds 400+ applications with outcomes.
   `python tools/matching/calibrate_fit.py --dimension sector` answers a conversion
   question from first-party data, which beats any figure from a blog. Outside advice is a
   source of HYPOTHESES; the tracker is what decides.

A claim that survives all four becomes a tool change or a gate. A claim that does not is
recorded as checked-and-rejected, with the reason, so the next sweep does not re-litigate it.


## A lesson written twice is a missing check (2026-09-20)

The classification above sends a **workflow drift** to "update that workflow".
That is right once. It is wrong the second time, and the second time is the
signal.

Worked example, and it cost a real prep doc. "Prep goes too technical, they test
thought process" was written into `interview_prep.md` on 09-02, again on 09-04,
again on 09-05 and again on 09-08. A gate was then built on 09-10 that enforced a
different set of defects and explicitly excused this one as "a judgement this
tool cannot make". On 09-20 the user read a doc that passed every check and said
the same thing a fifth time.

Measured at that point: **11 of 13 prep docs had no think-aloud section**, which
the workflow has called the largest section of any non-behavioural doc since
09-05. The rule had never once been followed.

**So: before appending a lesson, grep the workflow for it.** If a sibling of it
is already there, the fix is not another paragraph. Ask what about it is
mechanical, and build that. "Whether the story is good" is a judgement. "Whether
the section exists", "whether a spoken block is a paragraph", "whether a line
uses a construction the user never uses" are not.

**And check whether the instructions break their own rule.** Every file in
`workflows/` is read into context at session start, so a banned phrase sitting in
the instructions is training data for the thing it forbids. On 09-20 the repo
held 43 uses of a phrase banned since 09-12, fifteen of them in the file that
bans it. Pinned now by `tests/meta/test_workflows_follow_house_style.py`.

## Hard rules
- A fix that lives only in chat (an inline script, a manual sequence you'll repeat)
  is not a fix — promote it to a `tool` + `workflow`, or it didn't happen.
- Never weaken a `workflows/README.md` invariant to remove friction. Invariants
  are the friction working as intended.
- No fabrication, no auto-submit — improving the system never overrides these.
- **No real name of a person or company in a tracked file.** The repo is published;
  a lesson does not need the name to stay true. `tools/leakcheck.py` enforces the
  identifiers it can see, but it cannot see the narrative ("rejected after round two
  for a role paying 75-110k" is still personal with every name removed), so this
  rule is read as well as run.

## What this does NOT do
No scraping, scoring, or submitting. It only critiques and hardens the system.

## Status
New. The recurring checkpoint for the self-improvement loop; pairs with the
HANDOFF `Retro / system-health` entry and `tools/doctor.py`.
