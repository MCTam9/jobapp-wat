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

Files that legitimately hold a person's details are exempt: tests/persona.py is
the synthetic identity every test draws from, and the sample profiles ship
placeholder contact blocks so a new user can see the shape.
"""
import json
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
path = str(ti.get("file_path") or "")
if any(path.endswith(e) for e in EXEMPT):
    sys.exit(0)

# Write carries `content`; Edit carries `new_string`. Both plus the path itself,
# because a filename is as much a leak as a line inside the file.
payload = "\n".join(str(ti.get(k, "")) for k in ("content", "new_string", "file_path"))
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
