#!/usr/bin/env python3
"""WAT guard — PreToolUse hook on Bash.

Deterministic enforcement of the WAT framework: blocks inline Bash that performs
a Google Sheets MUTATION or BROWSER AUTOMATION directly, instead of through a
deterministic tool in tools/. This replaces probabilistic agent discipline with a
guardrail at the decision point (see CLAUDE.md 'Tool-vs-inline gate').

Allows: tool invocations (python tools/...), read-only inspection (values().get,
ls/grep/cat), git, and everything else. Only inline mutations/scraping are denied.

Contract: reads the PreToolUse JSON on stdin; exit 2 + stderr blocks the call and
feeds the message back to the agent. Never hard-fails the harness.
"""
import json
import re
import sys

try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(0)  # on any parse issue, do not break the harness

cmd = (data.get("tool_input") or {}).get("command", "") or ""

# Inline python = a heredoc into python, or python -c. A tools/ script is exempt.
inline = bool(re.search(r"python[0-9.]*\b[^\n|]*<<", cmd) or re.search(r"python[0-9.]*\s+-c\b", cmd))
uses_tool = bool(re.search(r"python[0-9.]*\s+\S*tools/\S+\.py", cmd))

MUTATE = (r"\.batchUpdate\(|values\(\)\.update|values\(\)\.append|insertDimension"
          r"|deleteDimension|moveDimension|repeatCell|updateCells")
SCRAPE = r"sync_playwright|connect_over_cdp|chromium\.launch|pw\.chromium"
# Mail, added with Phase 7. Inline Gmail API calls sailed past this guard while
# the equivalent Sheets write was blocked, and mail is the one action here with
# no undo: a draft written inline bypasses the lint gate AND the Outreach tab,
# and a send bypasses the human. smtplib is listed although no tool imports it,
# precisely because that is the shape an inline workaround would take.
MAIL = (r"users\(\)\.drafts|users\(\)\.messages|gmail\.compose|gmail\.send"
        r"|smtplib|SMTP\(|sendmail\(")

is_mutate = bool(re.search(MUTATE, cmd))
is_scrape = bool(re.search(SCRAPE, cmd))
is_mail = bool(re.search(MAIL, cmd))

if inline and not uses_tool and (is_mutate or is_scrape or is_mail):
    kind = ("a Google Sheets write" if is_mutate else
            "browser automation / scraping" if is_scrape else
            "an email draft or send")
    sys.stderr.write(
        "WAT GUARD blocked this command.\n"
        f"It performs {kind} inline instead of through a tool in tools/.\n"
        "Per CLAUDE.md (Tool-vs-inline gate): route this through a deterministic tool\n"
        "  - the tracker -> tools/tracker/*.py (e.g. sheets_set_status.py, sheets_upsert_job.py)\n"
        "  - the browser -> tools/scraping/*.py\n"
        "If no tool fits, build or extend one and run that. Do not script it inline.\n"
    )
    sys.exit(2)

sys.exit(0)
