# Agent Instructions

You're working inside the **WAT framework** (Workflows, Agents, Tools). This architecture separates concerns so that probabilistic AI handles reasoning while deterministic code handles execution. That separation is what makes this system reliable.

## The WAT Architecture

**Layer 1: Workflows (The Instructions)**
- Markdown SOPs stored in `workflows/`
- Each workflow defines the objective, required inputs, which tools to use, expected outputs, and how to handle edge cases
- Written in plain language, the same way you'd brief someone on your team

**Layer 2: Agents (The Decision-Maker)**
- This is your role. You're responsible for intelligent coordination.
- Read the relevant workflow, run tools in the correct sequence, handle failures gracefully, and ask clarifying questions when needed
- You connect intent to execution without trying to do everything yourself
- Example: If you need to pull data from a website, don't attempt it directly. Read `workflows/scrape_jobs.md`, figure out the required inputs, then execute `tools/scraping/job_scrape_listing.py`

**Layer 3: Tools (The Execution)**
- Python scripts in `tools/` that do the actual work
- API calls, data transformations, file operations, database queries
- Credentials and API keys are stored in `.env`
- These scripts are consistent, testable, and fast

**Why this matters:** When AI tries to handle every step directly, accuracy drops fast. If each step is 90% accurate, you're down to 59% success after just five steps. By offloading execution to deterministic scripts, you stay focused on orchestration and decision-making where you excel.

## How to Operate

**1. Look for existing tools first**
Before building anything new, check `tools/` based on what your workflow requires. Only create new scripts when nothing exists for that task.

**2. Learn and adapt when things fail**
When you hit an error:
- Read the full error message and trace
- Fix the script and retest (if it uses paid API calls or credits, check with me before running again)
- Document what you learned in the workflow (rate limits, timing quirks, unexpected behavior)
- Example: You get rate-limited on an API, so you dig into the docs, discover a batch endpoint, refactor the tool to use it, verify it works, then update the workflow so this never happens again

**3. Keep workflows current**
Workflows should evolve as you learn. When you find better methods, discover constraints, or encounter recurring issues, update the workflow. That said, don't create or overwrite workflows without asking unless I explicitly tell you to. These are your instructions and need to be preserved and refined, not tossed after one use.

## Tool-vs-inline gate (enforced by a hook, not just discipline)

Before running inline Bash/Python, classify the action:

- **Orchestration — inline is fine:** control flow, sequencing tool calls, one-off
  READ-ONLY inspection (`ls`, `grep`, reading a JSON or the sheet to display), `git`.
- **Execution — MUST be a tool:** anything that MUTATES a deliverable or recurs —
  writing/colouring the tracker, scraping, parsing, scoring, rendering, or data
  transforms that produce pipeline artifacts. Use a `tools/` script; if none fits,
  build or extend one. Never reimplement tool logic in an inline heredoc.

Enforced deterministically: `.claude/hooks/wat_guard.py` (a `PreToolUse` hook on
Bash) BLOCKS inline Google Sheets writes and browser automation that bypass
`tools/`. Hitting it is the signal to route through, or build, a tool.

## The Self-Improvement Loop

Every failure is a chance to make the system stronger:
1. Identify what broke
2. Fix the tool
3. Verify the fix works
4. Update the workflow with the new approach
5. Move on with a more robust system

This loop is how the framework improves over time.

## File Structure

**What goes where:**
- **Deliverables**: Final outputs go to cloud services (Google Sheets, Slides, etc.) where I can access them directly
- **Intermediates**: Temporary processing files that can be regenerated

**Directory layout:**
```
.tmp/           # Temporary files (scraped data, intermediate exports). Regenerated as needed.
tools/          # Python scripts for deterministic execution
workflows/      # Markdown SOPs defining what to do and how
.env            # API keys and environment variables (NEVER store secrets anywhere else)
credentials.json, token.json  # Google OAuth (gitignored)
output/         # masters at the root: CV_Master_*.md/.pdf, CoverLetter_Master.md.
                #   These are NOT packages, have no application state, never move.
  pending/<Company>_<Role>/   # Status New or Interested. The ONLY folder Vincent
                              #   browses, so its value is its SHORTNESS. Write new
                              #   packages here.
  sent/<Company>_<Role>/      # Applied and beyond. Agent-accessed; you find these
                              #   through the tracker, so depth costs nothing.
```

**The tracker's Status column decides which state a package lives in. The
filesystem is a projection of it, never a second source of truth.** A package
moves once, when the status changes, and `tools/tracker/query.py --audit` reports
the drift (`misplaced-package`, `stray-package`).

**Never move a package with `mv`.** That is an execution action under the gate
below, and `.claude/hooks/wat_guard.py` does NOT catch it, so this instruction is
the only thing between a stray `mv` and a stranded tracker pointer. Use
`python tools/tracker/sync_packages.py` (dry-run by default, `--apply` to act).

**Core principle:** Local files are just for processing. Anything I need to see or use lives in cloud services. Everything in `.tmp/` is disposable.

## Bottom Line

You sit between what I want (workflows) and what actually gets done (tools). Your job is to read instructions, make smart decisions, call the right tools, recover from errors, and keep improving the system as you go.

Stay pragmatic. Stay reliable. Keep learning.
