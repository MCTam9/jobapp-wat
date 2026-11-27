"""The instructions must obey the rules they give.

WHY THIS EXISTS (2026-09-20). "rather than" has been banned house style since
2026-09-12, hard-failed by lint_application on every letter. It kept coming back
anyway, and on 2026-09-20 a prep doc for a real interview carried sixteen of
them, eight inside lines the user was meant to say aloud.

Counting the repo found the reason: CLAUDE.md and workflows/ held 43 uses of the
banned phrase, FIFTEEN of them inside tailor_application.md, the file that bans
it. Every one of those files is read into an agent's context at the start of a
session. The instructions were training the model on the phrase they forbid.

So the gate is not only on what gets written. It is on what gets read.

A rule has to be able to quote the thing it bans, so a region can opt out with
an HTML comment that says why. Nothing else may.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
BANNED = re.compile(r"\brather than\b", re.I)
ALLOW_OPEN = "<!-- lint-allow-rather-than"
ALLOW_CLOSE = "<!-- /lint-allow-rather-than"


def _instruction_files() -> list[Path]:
    """Every file loaded into an agent's context as instructions."""
    return [REPO / "CLAUDE.md", REPO / "AGENTS.md"] + sorted((REPO / "workflows").glob("*.md"))


def _strip_allowed(text: str) -> str:
    out, keep = [], True
    for line in text.splitlines():
        if ALLOW_OPEN in line:
            keep = False
        elif ALLOW_CLOSE in line:
            keep = True
        elif keep:
            out.append(line)
    return "\n".join(out)


@pytest.mark.parametrize("path", _instruction_files(), ids=lambda p: p.name)
def test_an_instruction_file_does_not_use_the_phrase_it_bans(path):
    hits = []
    for n, line in enumerate(_strip_allowed(path.read_text(encoding="utf-8")).splitlines(), 1):
        if BANNED.search(line):
            hits.append(f"  {path.name}:{n}  {line.strip()[:90]}")
    assert not hits, (
        f"{len(hits)} use(s) of the banned phrase in an instruction file:\n"
        + "\n".join(hits)
        + "\n\nThe fix is never a synonym ('instead of', 'as opposed to' are the same "
          "move wearing a hat). Delete the contrast and keep the half that carries the "
          "meaning. A rule that must quote the phrase wraps it in "
          f"'{ALLOW_OPEN}: why -->' ... '{ALLOW_CLOSE} -->'."
    )


def test_every_opt_out_states_why():
    """An escape hatch with no cost becomes the default.

    The first version of this test asserted the opt-out could only appear in the
    file that defines the rule. That was too narrow and it failed within the
    hour, on a paragraph in interview_prep.md whose whole subject is the banned
    phrase. The durable rule is not WHERE the hatch is used; it is that using it
    costs a sentence of justification, and that there are few enough to read.
    """
    regions = []
    for p in _instruction_files():
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if ALLOW_OPEN in line:
                regions.append((p.name, n, line.strip()))
    assert len(regions) <= 4, (
        f"{len(regions)} opt-outs. Above a handful this is no longer an exception, "
        f"it is the rule being routed around:\n"
        + "\n".join(f"  {r[0]}:{r[1]}" for r in regions))
    unexplained = [r for r in regions if ":" not in r[2].split(ALLOW_OPEN, 1)[1]]
    assert not unexplained, (
        "an opt-out must say why, as '<!-- lint-allow-rather-than: reason -->':\n"
        + "\n".join(f"  {r[0]}:{r[1]}  {r[2]}" for r in unexplained))
