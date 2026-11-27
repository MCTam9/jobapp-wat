"""Leak gate: refuse to let personal or third-party identifiers into tracked files.

The repo is meant to be publishable. The ignore rules held perfectly (no ignored
path was ever committed), but personal data still reached the tree by being TYPED
INTO tracked files: real contact details used as test fixtures because they were
convenient, and real company and interviewer names written into workflow prose
because CLAUDE.md's self-improvement loop asks for incidents to be recorded. Both
are honest mistakes that a checklist will not stop, so this is a gate instead.

**This file must never contain the terms it looks for.** A scanner that greps for
an email address contains that email address, which defeats the point. So the
terms live in a denylist OUTSIDE the repository, resolved at runtime:

    1. $JOBAPP_DENYLIST
    2. ~/.config/jobapp/denylist.txt      <- primary; outside the repo
    3. <repo>/.leakcheck/denylist.txt     <- gitignored fallback

One term per line, `#` starts a comment. Prefixes:

    <bare>      literal, case-insensitive
    re:...      regular expression
    norm:...    digits only, so one entry for a phone number catches every
                spacing and country-code form of it
    local:...   an email local part, which also catches it inside a path or a
                filename where the domain never appears

Reports are masked. A leak report that quotes the leak is not a report, it is a
second copy of it, and reports land in CI logs and agent transcripts. A hit is
reported as `path:line  entry #N (kind)`, which is enough to find and fix it.

**Absence of a denylist is a third state, never a pass.** A stranger who clones
this repo has no denylist and must not be blocked, but the owner must never be
silently unprotected. So the default exits 0 while printing `identifier scan
SKIPPED` to stderr and reporting `"status": "unconfigured"` under --json, and the
git hooks and the owner's own runs pass --require-denylist, where a missing
denylist is EXIT_REFUSED.

Filenames are scanned as well as content: `output/2_active/<RealCompany>_PartII/` is
as much a leak as anything inside the file.

    python tools/leakcheck.py --tree --require-denylist
    python tools/leakcheck.py --staged          # what the pre-commit hook runs
    python tools/leakcheck.py --message .git/COMMIT_EDITMSG
    python tools/leakcheck.py --range origin/master..HEAD
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _cli import (EXIT_ENV, EXIT_NO, EXIT_OK, EXIT_REFUSED, die,  # noqa: E402
                  mask_value, run)

REPO_ROOT = Path(__file__).resolve().parent.parent

# Binary sniff window. A NUL byte in the first 8 KB means "do not try to read
# this as text": the two committed live-page fixtures are ~1.5 MB of HTML and
# must still be scanned, so size alone is not the test.
_SNIFF = 8192


# --------------------------------------------------------------------------- #
# Denylist
# --------------------------------------------------------------------------- #
class Term:
    """One denylist entry, compiled. `index` is what a report names, so the term
    itself never has to be printed."""

    __slots__ = ("index", "kind", "rx", "digits")

    def __init__(self, index: int, kind: str, rx: re.Pattern | None, digits: str = ""):
        self.index, self.kind, self.rx, self.digits = index, kind, rx, digits

    def hit(self, line: str, line_digits: str) -> bool:
        if self.kind == "norm":
            return bool(self.digits) and self.digits in line_digits
        return bool(self.rx.search(line))


def _phone_variants(digits: str) -> list[str]:
    """UK numbers are written with a country code or a trunk zero and never both,
    so one denylist entry has to match both forms: `447700900123` must also catch
    `07700900123`, and vice versa. (That example is in Ofcom's reserved drama
    range, because writing a real number into this file is the exact mistake the
    tool exists to catch — and it caught it here on the first run.)"""
    out = [digits]
    if digits.startswith("44") and len(digits) > 4:
        out.append("0" + digits[2:])
    elif digits.startswith("0") and len(digits) > 2:
        out.append("44" + digits[1:])
    return out


def compile_terms(text: str) -> list[Term]:
    terms: list[Term] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        n = len(terms) + 1
        if line.startswith("re:"):
            terms.append(Term(n, "re", re.compile(line[3:], re.I)))
        elif line.startswith("norm:"):
            digits = re.sub(r"\D", "", line[5:])
            for v in _phone_variants(digits):
                terms.append(Term(len(terms) + 1, "norm", None, v))
        elif line.startswith("local:"):
            terms.append(Term(n, "local", re.compile(re.escape(line[6:]), re.I)))
        else:
            terms.append(Term(n, "literal", re.compile(re.escape(line), re.I)))
    return terms


def denylist_path() -> Path | None:
    env = os.environ.get("JOBAPP_DENYLIST", "").strip()
    candidates = ([Path(env).expanduser()] if env else []) + [
        Path.home() / ".config" / "jobapp" / "denylist.txt",
        REPO_ROOT / ".leakcheck" / "denylist.txt",
    ]
    for p in candidates:
        if p.is_file():
            return p
    return None


# --------------------------------------------------------------------------- #
# Sources of text to scan
# --------------------------------------------------------------------------- #
def _git(*args: str) -> str:
    try:
        r = subprocess.run(("git", *args), cwd=REPO_ROOT, capture_output=True, text=True)
    except FileNotFoundError:
        die("git is not available on PATH", EXIT_ENV)
    if r.returncode != 0:
        die(f"git {' '.join(args)} failed: {r.stderr.strip()}", EXIT_ENV)
    return r.stdout


def _is_binary(p: Path) -> bool:
    try:
        with p.open("rb") as fh:
            return b"\0" in fh.read(_SNIFF)
    except OSError:
        return True


def tree_units() -> list[tuple[str, str]]:
    """Every file `git add -A` would take: tracked, plus untracked-not-ignored.
    Scanning only tracked files would miss a file about to be added."""
    names = set()
    for out in (_git("ls-files", "-z"),
                _git("ls-files", "-z", "--others", "--exclude-standard")):
        names.update(n for n in out.split("\0") if n)
    units: list[tuple[str, str]] = []
    for name in sorted(names):
        units.append((f"{name}:filename", name))
        p = REPO_ROOT / name
        if not p.is_file() or _is_binary(p):
            continue
        try:
            units.append((name, p.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    return units


def _added_lines(diff: str) -> str:
    return "\n".join(l[1:] for l in diff.splitlines()
                     if l.startswith("+") and not l.startswith("+++"))


def staged_units() -> list[tuple[str, str]]:
    names = [n for n in _git("diff", "--cached", "--name-only", "-z").split("\0") if n]
    units = [(f"{n}:filename", n) for n in names]
    units.append(("<staged diff>", _added_lines(_git("diff", "--cached", "-U0"))))
    return units


def range_units(rng: str) -> list[tuple[str, str]]:
    names = [n for n in _git("diff", "--name-only", "-z", rng).split("\0") if n]
    units = [(f"{n}:filename", n) for n in names]
    units.append((f"<diff {rng}>", _added_lines(_git("diff", "-U0", rng))))
    units.append((f"<messages {rng}>", _git("log", "--format=%B%n%an%n%ae", rng)))
    return units


# --------------------------------------------------------------------------- #
# Scan
# --------------------------------------------------------------------------- #
def scan(units: list[tuple[str, str]], terms: list[Term]) -> list[dict]:
    hits: list[dict] = []
    for label, text in units:
        for lineno, line in enumerate(text.splitlines() or [""], start=1):
            if not line:
                continue
            digits = re.sub(r"\D", "", line)
            for t in terms:
                if t.hit(line, digits):
                    hits.append({"where": label, "line": lineno,
                                 "entry": t.index, "kind": t.kind,
                                 "masked": mask_value(line.strip()[:120])})
                    break  # one report per line is enough to send someone to it
    return hits


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Scan for denylisted personal identifiers before they reach git.")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--tree", action="store_true",
                   help="scan every tracked and untracked-not-ignored file, "
                        "content and filenames (the default)")
    g.add_argument("--staged", action="store_true",
                   help="scan the staged diff's added lines and filenames "
                        "(what the pre-commit hook runs)")
    g.add_argument("--message", metavar="FILE",
                   help="scan a commit-message file (the commit-msg hook)")
    g.add_argument("--range", dest="rng", metavar="A..B",
                   help="scan the diff, messages and authors in a commit range")
    ap.add_argument("--require-denylist", action="store_true",
                    help="fail (exit 3) rather than skip when no denylist "
                         "resolves. Hooks and the owner's own runs pass this; a "
                         "stranger's clone must not be blocked, so it is not the "
                         "default")
    ap.add_argument("--json", action="store_true", help="machine-readable result")
    return ap


def main() -> int:
    args = build_parser().parse_args()

    dl = denylist_path()
    if dl is None:
        if args.require_denylist:
            die("no denylist resolved, and --require-denylist was passed",
                EXIT_REFUSED,
                fix="write terms to ~/.config/jobapp/denylist.txt (one per line, "
                    "OUTSIDE the repo) or set $JOBAPP_DENYLIST")
        if args.json:
            print(json.dumps({"status": "unconfigured", "hits": []}, indent=1))
        print("  leakcheck: no denylist configured — identifier scan SKIPPED.\n"
              "  This is not a pass. See the module docstring to configure one.",
              file=sys.stderr)
        return EXIT_OK

    terms = compile_terms(dl.read_text(encoding="utf-8"))
    if not terms:
        die(f"denylist has no usable terms: {dl}", EXIT_REFUSED,
            fix="add one term per line; '#' starts a comment")

    if args.message:
        p = Path(args.message)
        if not p.is_file():
            die(f"--message not found: {p}")
        units = [("<commit message>", p.read_text(encoding="utf-8", errors="replace"))]
        mode = "message"
    elif args.staged:
        units, mode = staged_units(), "staged"
    elif args.rng:
        units, mode = range_units(args.rng), "range"
    else:
        units, mode = tree_units(), "tree"

    hits = scan(units, terms)

    if args.json:
        print(json.dumps({"status": "hits" if hits else "clean", "mode": mode,
                          "terms": len(terms), "hits": hits}, indent=1))
    else:
        print(f"leakcheck — {mode}, {len(terms)} term(s) from {dl}")
        print("=" * 46)
        for h in hits:
            print(f"  {h['where']}:{h['line']}  entry #{h['entry']} ({h['kind']})")
            print(f"      {h['masked']}")
        print(f"  {len(hits)} hit(s)" if hits else "  clean")
    if hits:
        print("\n  leakcheck FAILED: remove the identifier, do not add it to the "
              "denylist.\n  Prose keeps the mechanism and drops the proper noun; "
              "test data uses the\n  synthetic persona in tests/persona.py. See "
              "CLAUDE.md 'Writing about incidents'.", file=sys.stderr)
    return EXIT_NO if hits else EXIT_OK


if __name__ == "__main__":
    run(main)
