"""Every tool must be safe to invoke and able to describe itself.

Why this exists: until 2026-07-31 `tools/tracker/migrate_sheet1_to_v2.py` had no
main() and no __name__ guard, so its four destructive batchUpdate calls ran at
IMPORT time. `python tools/tracker/migrate_sheet1_to_v2.py --help` rebuilt the
tracker and discarded manual edits. Probing an unfamiliar tool with --help is the
single most natural thing an agent does, and it was a loaded gun.
"""
from __future__ import annotations

from conftest import REPO_ROOT, tool_scripts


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
