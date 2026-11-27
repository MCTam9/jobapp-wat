"""The Write/Edit PII guard must block leaks WITHOUT blocking the pipeline.

The guard shipped on 2026-09-05 and stopped the first tailoring run that followed
it, in two separate ways. Both were the same mistake: treating a path as evidence
of content.

1. It scanned the ABSOLUTE file path. Every path in a checkout under a person's
   home directory carries that person's name, so a denylist holding that name made
   the guard fire on every write in the repo whatever the file said. It blocked an
   edit to itself.
2. It ignored .gitignore. A tailored CV under output/ has to carry a real name,
   email and phone or it is not a job application. That directory is gitignored,
   which is precisely how the repo stays clean, so there was nothing to protect.

These tests run the hook the way the harness does (JSON on stdin, exit 2 blocks)
against a TEMPORARY denylist, so they need none of the owner's data and pass on a
fresh clone. The terms are the persona's, never a real identifier.
"""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from conftest import REPO_ROOT

HOOK = REPO_ROOT / ".claude" / "hooks" / "pii_guard.py"

# A component of the path ABOVE the repo root. Computed, never written down: on a
# developer machine this is typically the home-directory name, which is exactly the
# string that must not be treated as content. Hard-coding it here would put a real
# person's name into a tracked file, which is the thing this whole suite forbids.
ANCESTOR = REPO_ROOT.resolve().parent.name


def run_hook(denylist, file_path, content="", new_string="") -> subprocess.CompletedProcess:
    payload = {"tool_input": {"file_path": str(file_path),
                              "content": content, "new_string": new_string}}
    return subprocess.run(
        [sys.executable, str(HOOK)], input=json.dumps(payload),
        capture_output=True, text=True, cwd=REPO_ROOT,
        env={"PATH": "/usr/bin:/bin:/usr/local/bin", "JOBAPP_DENYLIST": str(denylist)},
    )


@pytest.fixture
def denylist(tmp_path):
    """Two terms: one that appears only in path components above the repo root,
    one ordinary identifier."""
    p = tmp_path / "denylist.txt"
    p.write_text(f"{ANCESTOR}\nMarchmont\n", encoding="utf-8")
    return p


def test_a_denylisted_term_in_a_tracked_file_is_blocked(denylist):
    r = run_hook(denylist, REPO_ROOT / "workflows" / "scrape_jobs.md",
                 content="We were rejected by Marchmont on Tuesday.\n")
    assert r.returncode == 2, r.stderr
    assert "PII GUARD" in r.stderr


def test_a_denylisted_term_in_a_tracked_FILENAME_is_blocked(denylist):
    """Scanning filenames is the point: output/sent/<RealEmployer>_Role/ leaks the
    employer without a single line of content."""
    r = run_hook(denylist, REPO_ROOT / "workflows" / "Marchmont_notes.md",
                 content="nothing sensitive here\n")
    assert r.returncode == 2, r.stderr


def test_the_absolute_path_above_the_repo_root_is_not_content(denylist):
    """The regression. The repo's own location on disk is the machine's business:
    a home-directory name in the path says nothing about what the file contains,
    and treating it as a hit blocked every write in the repo."""
    r = run_hook(denylist, REPO_ROOT / "tools" / "leakcheck.py",
                 content="x = 1\n")
    assert r.returncode == 0, (
        f"a clean write was blocked by its own absolute path:\n{r.stderr}")


def test_a_gitignored_target_is_not_scanned(denylist):
    """output/ is gitignored, and a real CV there MUST carry real contact details.
    The guard defends TRACKED files; .gitignore already defends this one."""
    r = run_hook(denylist, REPO_ROOT / "output" / "1_pending" / "Marchmont_Role" / "CV.md",
                 content="Marchmont Partners, and a phone number.\n")
    assert r.returncode == 0, (
        f"a write into a gitignored path was blocked:\n{r.stderr}")


def test_no_denylist_configured_never_blocks(tmp_path):
    """Same third state leakcheck reports: a stranger's clone must not be blocked
    by a list it cannot see."""
    r = run_hook(tmp_path / "does_not_exist.txt", REPO_ROOT / "workflows" / "x.md",
                 content="Marchmont\n")
    assert r.returncode == 0, r.stderr


def test_a_clean_write_to_a_tracked_file_passes(denylist):
    r = run_hook(denylist, REPO_ROOT / "workflows" / "scrape_jobs.md",
                 new_string="A large architecture practice sifts on paper.\n")
    assert r.returncode == 0, r.stderr
