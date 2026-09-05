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
- **Immediately after a failure** that you worked around rather than fixed.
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
