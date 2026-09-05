"""Shared CLI plumbing: environment loading, clean errors, and exit codes.

Everything here exists to delete a repeated mistake, not to abstract for its own
sake.

**Environment.** `load_dotenv()` with no argument resolves the .env path relative
to the *calling frame*, and falls back to `os.getcwd()` when `__main__` has no
`__file__` — which is exactly the case when a tool is driven via `python - <<EOF`
or `python -c`. The result was that JOB_TRACKER_SHEET_ID silently went missing
unless the caller happened to be sitting in the repo root. `load_env()` always
resolves against the repo root, so it does not matter where you invoke from.

**Exit codes** are a contract, not decoration. An agent reads the code to decide
what to do next, so "bad flag" and "no such row" must not both be 1:

    0    did the thing
    1    ran fine, and the answer is no (lint FAIL, audit found violations)
    2    usage error: unknown/missing flag, unreadable --input   (argparse's own)
    3    precondition refused: no --confirm, ambiguous row, header mismatch
    4    environment: no sheet id, no credentials, service unreachable
    130  interrupted

A traceback is never the interface for 2, 3 or 4. Tracebacks are reserved for
genuine bugs, so seeing one always means "this is broken", never "you typed the
path wrong".
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, NoReturn

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent

EXIT_OK = 0
EXIT_NO = 1
EXIT_USAGE = 2
EXIT_REFUSED = 3
EXIT_ENV = 4

_env_loaded = False


def load_env() -> None:
    """Load the repo-root .env, once, regardless of the current directory."""
    global _env_loaded
    if not _env_loaded:
        load_dotenv(REPO_ROOT / ".env")
        _env_loaded = True


class CliError(Exception):
    """A predictable, user-facing failure. Carries the exit code to return."""

    def __init__(self, message: str, code: int = EXIT_USAGE, *, fix: str = ""):
        super().__init__(message)
        self.code = code
        self.fix = fix


def die(message: str, code: int = EXIT_USAGE, *, fix: str = "") -> NoReturn:
    raise CliError(message, code, fix=fix)


def mask_value(value: object) -> str:
    """Redact a value for display: keep the first char + length, hide the rest.

    Lives here rather than beside its first caller because two very different
    things need it and one of them must stay dependency-light: the form filler
    keeps PII out of terminal logs, and `leakcheck.py` must be able to report a
    hit without reprinting the identifier it just found. A leak report that
    quotes the leak is not a report, it is a second copy, and it lands in CI
    logs and agent transcripts.
    """
    s = str(value)
    if not s:
        return "(empty)"
    if len(s) <= 2:
        return "\u2022" * len(s)
    return f"{s[0]}{'\u2022' * min(len(s) - 1, 8)} [{len(s)} chars]"


def read_json(path: Path | str, what: str = "--input") -> Any:
    """Read JSON with errors an agent can act on rather than a stack trace."""
    p = Path(path)
    if not p.exists():
        die(f"{what} not found: {p}", EXIT_USAGE)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        die(f"{what} is not valid JSON ({p}): line {e.lineno}, column {e.colno}: {e.msg}",
            EXIT_USAGE)


def read_yaml(path: Path | str, what: str = "--config") -> Any:
    p = Path(path)
    if not p.exists():
        die(f"{what} not found: {p}", EXIT_USAGE)
    import yaml  # local: not every tool needs pyyaml

    try:
        return yaml.safe_load(p.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        die(f"{what} is not valid YAML ({p}): {e}", EXIT_USAGE)


def run(main_fn: Callable[[], int]) -> NoReturn:
    """__main__ wrapper: turn predictable failures into one-line errors.

    Use as `if __name__ == "__main__": run(main)`. Every `die()` anywhere inside
    the tool then reports cleanly with the right exit code, which is why fixing
    ~20 traceback sites costs one line per file instead of twenty edits.
    """
    tool = Path(sys.argv[0]).name
    try:
        sys.exit(main_fn() or 0)
    except CliError as e:
        print(f"  {tool}: {e}", file=sys.stderr)
        if e.fix:
            print(f"  fix: {e.fix}", file=sys.stderr)
        sys.exit(e.code)
    except FileNotFoundError as e:
        print(f"  {tool}: file not found: {e.filename or e}", file=sys.stderr)
        sys.exit(EXIT_USAGE)
    except BrokenPipeError:
        sys.exit(EXIT_OK)
    except KeyboardInterrupt:
        print(f"  {tool}: interrupted", file=sys.stderr)
        sys.exit(130)
