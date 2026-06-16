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
5. **Record.** Write the HANDOFF `Retro / system-health` line: what broke → what
   changed (file/tool/workflow) → "verified" or the open follow-up. If nothing
   broke, write "none" — an honest empty retro is a valid outcome.

## Hard rules
- A fix that lives only in chat (an inline script, a manual sequence you'll repeat)
  is not a fix — promote it to a `tool` + `workflow`, or it didn't happen.
- Never weaken a `workflows/README.md` invariant to remove friction. Invariants
  are the friction working as intended.
- No fabrication, no auto-submit — improving the system never overrides these.

## What this does NOT do
No scraping, scoring, or submitting. It only critiques and hardens the system.

## Status
New. The recurring checkpoint for the self-improvement loop; pairs with the
HANDOFF `Retro / system-health` entry and `tools/doctor.py`.
