#!/usr/bin/env python3
"""PII guard — PreToolUse hook on Write and Edit.

The git hooks catch a leak at commit time. This one catches it at the moment it
is written, which matters because the realistic way personal data gets into this
repo is not someone typing their own phone number. It is an agent pasting a real
company or interviewer name into a workflow while dutifully recording an incident,
because CLAUDE.md's self-improvement loop asks for exactly that. The agent is
following instructions correctly and producing a leak.

Contract, same as wat_guard.py: read the PreToolUse JSON on stdin; exit 2 plus a
message on stderr blocks the call and feeds the reason back to the agent, so it
can rewrite the line rather than discover the problem at commit time. Never
hard-fails the harness: any import or parse problem exits 0, because a broken
guard must not stop the user working.

Two classes of file are exempt, and both exemptions were added on 2026-09-05 after
this guard blocked the pipeline's normal work on its first real tailoring run:

- Files that legitimately hold a person's details. tests/persona.py is the
  synthetic identity every test draws from, and the sample profiles ship
  placeholder contact blocks so a new user can see the shape.
- Anything git IGNORES. The leak this guard exists to stop is data reaching a
  TRACKED file. A tailored CV under output/ must carry a real name, email and
  phone or it is not a job application, and .gitignore is what keeps it out of
  the repository. Blocking that write halts the pipeline's actual job while
  protecting nothing.

The path is scanned RELATIVE to the repo, never absolute. Scanning filenames is
deliberate: a package directory named after a real employer is itself a leak. But
an absolute path in a checkout under a person's home directory carries that
person's name in every single write, so scanning it absolute made the guard fire
on every file in the repo regardless of content, including this file.
"""
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

EXEMPT = ("tests/persona.py",
          "profile/application_answers.sample.json",
          "profile/master_profile.sample.json")

try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(0)

try:
    sys.path.insert(0, str(REPO / "tools"))
    from leakcheck import compile_terms, denylist_path
except Exception:
    sys.exit(0)  # no denylist machinery available: do not break the session

dl = denylist_path()
if dl is None:
    sys.exit(0)  # unconfigured, same third state leakcheck reports

ti = data.get("tool_input") or {}
raw_path = str(ti.get("file_path") or "")


def repo_relative(target: str) -> str:
    """The path as the repository sees it, or "" when it is outside the repo.

    Everything above the repo root is the machine's business, not the repo's, and
    it is where a real person's name legitimately lives (a home directory)."""
    if not target:
        return ""
    try:
        return str(Path(target).resolve().relative_to(REPO))
    except Exception:
        return ""


def git_ignored(target: str) -> bool:
    """True when git would refuse to track this path. Fails CLOSED: any error
    scans the write rather than waving it through."""
    if not target:
        return False
    try:
        return subprocess.run(["git", "check-ignore", "-q", "--", target],
                              cwd=REPO, capture_output=True, timeout=5).returncode == 0
    except Exception:
        return False


rel_path = repo_relative(raw_path)
if any(rel_path.endswith(e) for e in EXEMPT):
    sys.exit(0)
if git_ignored(raw_path):
    sys.exit(0)

# Write carries `content`; Edit carries `new_string`. Both plus the repo-relative
# path, because a filename is as much a leak as a line inside the file.
payload = "\n".join([str(ti.get("content", "")), str(ti.get("new_string", "")), rel_path])
if not payload.strip():
    sys.exit(0)

try:
    terms = compile_terms(dl.read_text(encoding="utf-8"))
except OSError:
    sys.exit(0)

import re  # noqa: E402  (only needed past the cheap exits)

for lineno, line in enumerate(payload.splitlines(), start=1):
    digits = re.sub(r"\D", "", line)
    for t in terms:
        if t.hit(line, digits):
            sys.stderr.write(
                "PII GUARD blocked this write.\n"
                f"Line {lineno} of the content matches denylist entry #{t.index} "
                f"({t.kind}).\n"
                "This repo is published, so a tracked file may not carry a real "
                "person's or company's identifier.\n"
                "  - prose: keep the date, mechanism, measurement and consequence; "
                "replace the proper noun with a role descriptor\n"
                "    (\"a large architecture practice\", \"the interviewer\", "
                "\"the user\"), never an invented company name\n"
                "  - test data: use the synthetic identity in tests/persona.py, or "
                "a name from the roster in CLAUDE.md\n"
                "  - operating data that genuinely needs the real name belongs in a "
                "gitignored file\n"
                "See CLAUDE.md 'Writing about incidents'. Do not add the term to "
                "the denylist to get past this.\n"
            )
            sys.exit(2)

sys.exit(0)
