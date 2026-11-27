"""Every command line in the docs must parse against the tool it names.

This is the ratchet. Nothing mechanically connected `workflows/*.md` to
`tools/*.py`, so the SOPs drifted freely: README.md routed Phase 4 to
`tools/generate/render_cv.py` (that directory is empty), the Instagram playbook
pointed at `tools/scrape_instagram.py` (never existed), and several code blocks
omitted a flag the surrounding prose called mandatory. An agent that copies a
code block -- which is what code blocks are for -- inherited every one of those.

The parser is obtained WITHOUT running the tool: `argparse.ArgumentParser.parse_args`
is temporarily patched to raise a sentinel carrying `self`, and `main()` is
called. Every tool builds its parser as the first statements of main(), so
nothing after parse_args ever executes. Tools exposing `build_parser()` are used
directly and skip the patching entirely.
"""
from __future__ import annotations

import argparse
import importlib.util
import re
import shlex
import sys

import pytest

from conftest import REPO_ROOT

DOCS = sorted(REPO_ROOT.glob("workflows/*.md")) + [
    p for p in (REPO_ROOT / "README.md", REPO_ROOT / "SETUP.md", REPO_ROOT / "CLAUDE.md", REPO_ROOT / "AGENTS.md")
    if p.exists()
]

# A value that satisfies each flag's choices/type. A flag missing from here that
# needs one fails with a message telling you to add it: explicit beats magic.
PLACEHOLDER_VALUES = {
    "--portal": "sap_ey", "--status": "Applied", "--platform": "workable",
    "--align": "LEFT", "--mode": "posts", "--sector": "A", "--row": "12",
    "--pages": "2", "--max-age-days": "7", "--count": "3", "--hold": "1800",
    "--min-scale": "0.95", "--limit": "10",
}

# "the prose says ALWAYS pass X" becomes a test instead of a hope.
REQUIRED_FLAGS = {
    "indeed_search.py": ["--max-age-days"],
    # Without --hold the filled window closes before the human can review and
    # submit, losing the whole fill. fill_application.md said ALWAYS; the
    # copy-pasteable command omitted it.
    "form_fill_fields.py": ["--hold"],
}

# Canonical spellings. Aliases exist for humans at a keyboard; docs use the
# canonical name so drift cannot re-enter through the SOPs.
NON_CANONICAL = {"--out": "--output", "-o": "--output"}

_FENCE = re.compile(r"^```(\w*)\s*$")
_CMD = re.compile(r"^\s*\$?\s*python[0-9.]*\s+(tools/[\w/]+\.py)\b(.*)$")


def _command_lines(text: str):
    """Yield (line_number, tool_path, argument_string) for every python tools/ call.

    Both fenced blocks and inline `backticks` are scanned: fill_application.md has
    ZERO fenced blocks, and all six of its commands are inline.
    """
    lines = text.splitlines()
    in_fence, fence_lang = False, ""
    joined: list[tuple[int, str]] = []
    buf, buf_start = "", 0
    for n, raw in enumerate(lines, 1):
        m = _FENCE.match(raw.strip())
        if m:
            in_fence, fence_lang = (not in_fence), (m.group(1) if not in_fence else "")
            continue
        if in_fence and fence_lang not in ("", "bash", "sh", "shell", "console"):
            continue
        candidates = [raw] if in_fence else re.findall(r"`([^`]+)`", raw)
        for cand in candidates:
            if buf:
                buf += " " + cand.strip()
            elif _CMD.match(cand):
                buf, buf_start = cand.strip(), n
            else:
                continue
            if buf.endswith("\\"):
                buf = buf[:-1].strip()
                continue
            joined.append((buf_start, buf))
            buf = ""
    if buf:
        joined.append((buf_start, buf))

    for n, line in joined:
        # keep only the first pipeline segment
        line = re.split(r"\s(?:\||&&|;|>)\s", line)[0]
        m = _CMD.match(line)
        if m:
            yield n, m.group(1), m.group(2)


class _Captured(Exception):
    def __init__(self, parser):
        self.parser = parser


def _parser_for(tool_rel: str):
    """Import the tool by path and return its real ArgumentParser."""
    path = REPO_ROOT / tool_rel
    spec = importlib.util.spec_from_file_location(f"_wf_{path.stem}", path)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(REPO_ROOT / "tools"))
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path.pop(0)
    if hasattr(mod, "build_parser"):
        return mod.build_parser()
    real = argparse.ArgumentParser.parse_args

    def capture(self, *a, **k):
        raise _Captured(self)

    argparse.ArgumentParser.parse_args = capture
    try:
        mod.main()
    except _Captured as c:
        return c.parser
    finally:
        argparse.ArgumentParser.parse_args = real
    raise AssertionError(f"{tool_rel}: main() did not call parse_args")


def _resolve(tokens: list[str]) -> list[str]:
    """Replace doc placeholders with values the parser will accept."""
    out: list[str] = []
    for i, tok in enumerate(tokens):
        # [--flag] is the docs' optional-argument notation, not a shell token
        tok = tok.strip("[]")
        if not tok or tok in ("...", "…"):
            continue
        if "<" in tok or ">" in tok:
            prev = tokens[i - 1].strip("[]") if i else ""
            out.append(PLACEHOLDER_VALUES.get(prev, "PLACEHOLDER"))
            continue
        out.append(tok)
    return out


def _all_commands():
    for doc in DOCS:
        for n, tool, rest in _command_lines(doc.read_text(encoding="utf-8")):
            yield doc.relative_to(REPO_ROOT), n, tool, rest


def test_documented_tools_exist():
    """Catches a whole class of rot before any flag is considered."""
    missing = [f"{doc}:{n}: {tool} does not exist"
               for doc, n, tool, _ in _all_commands()
               if not (REPO_ROOT / tool).is_file()]
    assert not missing, "\n  " + "\n  ".join(missing)


# A tool path mentioned ANYWHERE in a doc, not only as a runnable command: a
# routing table that names tools/generate/render_cv.py sends the agent looking
# for a file that does not exist just as effectively as a broken command does.
_PATH_MENTION = re.compile(r"tools/[\w/]+\.py")


def test_every_tool_path_mentioned_in_a_doc_exists():
    missing = []
    for doc in DOCS:
        for n, line in enumerate(doc.read_text(encoding="utf-8").splitlines(), 1):
            for ref in _PATH_MENTION.findall(line):
                if not (REPO_ROOT / ref).is_file():
                    missing.append(f"{doc.relative_to(REPO_ROOT)}:{n}: {ref} does not exist")
    assert not missing, "\n  " + "\n  ".join(missing)


def test_documented_commands_parse():
    failures = []
    parsers: dict[str, argparse.ArgumentParser] = {}
    for doc, n, tool, rest in _all_commands():
        if not (REPO_ROOT / tool).is_file():
            continue           # reported by the test above
        try:
            if tool not in parsers:
                parsers[tool] = _parser_for(tool)
            parser = parsers[tool]
        except Exception as e:                       # noqa: BLE001
            failures.append(f"{doc}:{n}: could not build a parser for {tool}: {e}")
            continue
        try:
            tokens = _resolve(shlex.split(rest, comments=True))
        except ValueError as e:
            failures.append(f"{doc}:{n}: unparseable command: {e}")
            continue

        errors: list[str] = []
        parser.error = lambda m, _e=errors: _e.append(m)      # type: ignore[assignment]
        parser.exit = lambda *a, **k: None                    # type: ignore[assignment]
        try:
            parser.parse_args(tokens)
        except SystemExit:
            pass
        except Exception as e:                                # noqa: BLE001
            errors.append(str(e))
        for err in errors:
            failures.append(f"{doc}:{n}: {tool}: {err}")

    assert not failures, (
        "these documented commands no longer match the tool's CLI. Fix the DOC "
        "(or the tool, if the doc is right):\n  " + "\n  ".join(failures)
    )


def test_docs_use_canonical_flag_spellings():
    bad = []
    for doc, n, tool, rest in _all_commands():
        for tok in shlex.split(rest, comments=True) if rest.strip() else []:
            if tok in NON_CANONICAL:
                bad.append(f"{doc}:{n}: {tool}: use {NON_CANONICAL[tok]}, not {tok}")
    assert not bad, "\n  " + "\n  ".join(bad)


def test_mandatory_flags_are_actually_in_the_commands():
    """scrape_jobs.md says to ALWAYS pass --max-age-days to indeed_search, because
    Indeed cards carry no post date and every stub otherwise sails through the age
    filter. The copy-pasteable block omitted it."""
    bad = []
    for doc, n, tool, rest in _all_commands():
        name = tool.rsplit("/", 1)[-1]
        for flag in REQUIRED_FLAGS.get(name, []):
            if flag not in rest:
                bad.append(f"{doc}:{n}: {name} must be invoked with {flag}")
    assert not bad, "\n  " + "\n  ".join(bad)


def test_workflows_do_not_teach_inline_python():
    """CLAUDE.md's WAT gate forbids inline heredocs that bypass tools/. A workflow
    demonstrating one teaches the anti-pattern it exists to prevent."""
    bad = []
    for doc in DOCS:
        for n, line in enumerate(doc.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"python[0-9.]*\s+-c\s|python[0-9.]*\s+-\s*<<", line):
                bad.append(f"{doc.relative_to(REPO_ROOT)}:{n}: {line.strip()[:90]}")
    assert not bad, "\n  " + "\n  ".join(bad)


# --------------------------------------------------------------------------- #
# output/ paths in docs must carry a state segment. This is the guard for the
# quietest failure mode in the restructure: a doc still saying
# `output/<Company>_<Role>/` sends the WRITE instruction to the old flat
# location, where lint accepts any --package path and the renderers write next
# to their input, so nothing complains and new work silently reverts.
#
# Shape, not existence: placeholders like <Company>_<Role> never resolve to a
# real dir, so an is_file() check could not be used here.
# --------------------------------------------------------------------------- #
_OUTPUT_DIR_MENTION = re.compile(r"output/(?!1_pending/|2_active/|3_closed/|<state>/|<1_pending\|2_active\|3_closed>/)[^\s/`\"'()\[\]]+/")

# HANDOFF.md is deliberately absent: it records what happened at the time, and
# guarding it would mean rewriting the log to satisfy a test.
_OUTPUT_DOC_SOURCES = DOCS


def test_output_paths_in_docs_carry_a_state():
    bad = []
    from conftest import tool_scripts
    for f in _OUTPUT_DOC_SOURCES + tool_scripts():
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            # `layout-exempt`: the line legitimately names the pre-migration form,
            # e.g. the reconciler's docstring for the legacy shape it must READ.
            if "layout-exempt" in line:
                continue
            for m in _OUTPUT_DIR_MENTION.findall(line):
                # f-string interpolation builds the state at runtime, e.g.
                # f"output/{state}/" — that is construction, not an instruction.
                if "{" in m:
                    continue
                bad.append(f"{f.relative_to(REPO_ROOT)}:{n}: {m} needs pending/, active/ or closed/ (sent/ retired 2026-11-25)")
    assert not bad, (
        "a package directory under output/ must name its state; without it the "
        "write instruction points at the pre-2026-07-31 flat layout:\n  "
        + "\n  ".join(bad))
