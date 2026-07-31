"""Shared discovery for the meta-tests.

The meta-tests check the tool layer *as an interface* rather than checking any
one tool's behaviour: every script must be safe to invoke, must describe itself,
and must match the command lines the workflows tell an agent to run.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOLS = REPO_ROOT / "tools"
sys.path.insert(0, str(TOOLS))


def tool_scripts() -> list[Path]:
    """Every runnable script under tools/.

    A leading underscore on the FILE name marks a shared library (_sheets.py,
    _browser.py, _jobio.py, _render_common.py, _cli.py) and is excluded. A
    leading underscore on a DIRECTORY (tools/_archive/) is not: those still hold
    runnable scripts, and an archived script is exactly the kind that needs
    checking, since nobody exercises it by hand.
    """
    return sorted(
        p for p in TOOLS.rglob("*.py")
        if "__pycache__" not in p.parts and not p.name.startswith("_")
    )


@pytest.fixture(scope="session")
def scripts() -> list[Path]:
    return tool_scripts()
