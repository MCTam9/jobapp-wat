"""Every tool must be safe to invoke and able to describe itself.

Why this exists: until 2026-07-31 `tools/tracker/migrate_sheet1_to_v2.py` had no
main() and no __name__ guard, so its four destructive batchUpdate calls ran at
IMPORT time. `python tools/tracker/migrate_sheet1_to_v2.py --help` rebuilt the
tracker and discarded manual edits. Probing an unfamiliar tool with --help is the
single most natural thing an agent does, and it was a loaded gun.
"""
from __future__ import annotations

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import REPO_ROOT, tool_scripts

# Only what a shell needs. Credentials and the sheet id are deliberately absent:
# a tool that cannot print its own usage without them is authenticating at import.
CLEAN_ENV = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "TMPDIR")}
CLEAN_ENV["JOBAPP_TEST"] = "1"

SECRET_ENV_KEYS = ("JOB_TRACKER_SHEET_ID", "ANTHROPIC_API_KEY", "JOBAPP_PROXY",
                   "ADSPOWER_PROFILE_ID", "ADSPOWER_IG_PROFILE_ID")


def _help(path):
    """Return (relative path, returncode, stdout, stderr) for `<tool> --help`."""
    try:
        p = subprocess.run([sys.executable, str(path), "--help"], cwd=REPO_ROOT,
                           env=CLEAN_ENV, capture_output=True, text=True, timeout=120)
        return (str(path.relative_to(REPO_ROOT)), p.returncode, p.stdout, p.stderr)
    except subprocess.TimeoutExpired:
        return (str(path.relative_to(REPO_ROOT)), -1, "", "timed out after 120s")


def test_every_tool_has_a_main_guard():
    """Static, no execution: a script with top-level side effects is a trap.

    This is deliberately a source check rather than a subprocess run. Running the
    file to find out whether running the file is safe is the wrong order.
    """
    missing = [
        str(p.relative_to(REPO_ROOT)) for p in tool_scripts()
        if "__main__" not in p.read_text(encoding="utf-8")
    ]
    assert not missing, (
        "these scripts execute at import time, so importing or even --help'ing "
        "them runs their side effects. Wrap the body in main() and add "
        "`if __name__ == \"__main__\":`:\n  " + "\n  ".join(missing)
    )


@pytest.fixture(scope="module")
def helps():
    """Run every tool's --help once, concurrently.

    Collected into ONE assertion rather than parametrised: 39 subprocesses take
    ~30s serially and produce 39 separate failure reports, where what you
    actually want is a single list of every broken tool.
    """
    scripts = tool_scripts()
    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(_help, scripts))


def test_every_tool_prints_usage_and_exits_zero(helps):
    bad = [f"{rel}: exit {code}\n      {(err or out).strip().splitlines()[-1][:160] if (err or out).strip() else '<no output>'}"
           for rel, code, out, err in helps if code != 0]
    assert not bad, (
        "every tool must describe itself; an agent that cannot run --help has to "
        "read the source to learn the interface:\n  " + "\n  ".join(bad)
    )


def test_help_needs_no_credentials(helps):
    """CLEAN_ENV omits GOOGLE_APPLICATION_CREDENTIALS and JOB_TRACKER_SHEET_ID,
    so passing this proves nothing authenticates or hits the network at import."""
    missing_usage = [rel for rel, code, out, _ in helps if code == 0 and "usage:" not in out]
    assert not missing_usage, (
        "--help exited 0 but printed no usage block: " + ", ".join(missing_usage))


def test_help_never_leaks_a_secret(helps):
    """argparse defaults are printed by --help. sheets_upsert_job.py used to carry
    default=os.environ.get("JOB_TRACKER_SHEET_ID"), publishing the live sheet id
    into its own usage text (README invariant #4)."""
    import _cli
    _cli.load_env()
    secrets = {k: os.environ[k] for k in SECRET_ENV_KEYS
               if os.environ.get(k) and len(os.environ[k]) > 8}
    leaks = [f"{rel} leaks ${k}" for rel, _, out, err in helps
             for k, v in secrets.items() if v in (out + err)]
    assert not leaks, "\n  ".join(leaks)
