"""No personal identifier may reach a tracked file.

This repo is meant to be publishable, and the ignore rules alone were never going
to get it there: no ignored path was ever committed, yet a full identity dossier
(name, email, phone, home address with postcode, LinkedIn URL) sat in
`tests/apply/test_form_mapping.py` because real values were the convenient thing
to type into a fixture.

Two tests, deliberately different in kind:

- `test_tracked_tree_carries_no_denylisted_term` runs the real gate, which needs
  the owner's denylist. It SKIPS on a clone that has none, because a stranger must
  not be blocked by a list they cannot see.
- `test_pii_shaped_literals_are_absent` needs no denylist and therefore runs
  everywhere, including in a fresh clone and in CI on a fork. It matches on SHAPE:
  a personal-mail domain, a UK mobile, a LinkedIn profile URL, a postcode, a Google
  Sheet id. This is the one that would actually have caught the home address, since
  nobody thinks to denylist an address they forgot they wrote down.

`ALLOWED` is an explicit set, so admitting an exception is a visible diff rather
than a loosened regex.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys

import pytest

from conftest import REPO_ROOT

LEAKCHECK = REPO_ROOT / "tools" / "leakcheck.py"

# Ofcom reserves 07700 900000-900999 for drama and documentation, so a number in
# that range can never belong to a real subscriber. tests/persona.py uses one.
_DRAMA = re.compile(r"(\+?44\s?|0)7700\s?900\d{3}")

SHAPES = {
    "personal mail domain": re.compile(r"@(gmail|googlemail|outlook|yahoo|hotmail|icloud)\.", re.I),
    "UK mobile": re.compile(r"(?:\+?44[\s-]?|\b0)7\d{3}[\s-]?\d{6}\b"),
    "LinkedIn profile": re.compile(r"linkedin\.com/in/[A-Za-z0-9-]+", re.I),
    "UK postcode": re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2}\b"),
    "Google Sheet id": re.compile(r"docs\.google\.com/spreadsheets/d/[A-Za-z0-9_-]{20,}"),
}

# Every exception, named. Each entry is (path suffix, shape) or (path suffix, None)
# to exempt a whole file. Keep this short; a growing list means the rule is wrong.
ALLOWED = {
    # The synthetic persona is the point: it holds example-domain mail, an Ofcom
    # drama number and a placeholder postcode so no test needs a real one.
    ("tests/persona.py", None),
    # Placeholder contact block, shipped so a new user can see the shape.
    ("profile/application_answers.sample.json", None),
    ("profile/master_profile.sample.json", None),
    # Recorded third-party pages. Employer postcodes in job adverts are public,
    # and the parsers key off job-card markup, so the text stays as captured.
    ("tests/scraping/fixtures/dezeen_search_live.html", None),
    ("tests/scraping/fixtures/indeed_search_live.html", None),
    ("tests/scraping/fixtures/linkedin_search_live.html", None),
    # This file names the shapes it forbids.
    ("tests/meta/test_no_personal_data.py", None),
}


def _tracked_text_files():
    out = subprocess.run(["git", "ls-files", "-z"], cwd=REPO_ROOT,
                         capture_output=True, text=True, check=True).stdout
    for name in (n for n in out.split("\0") if n):
        p = REPO_ROOT / name
        if not p.is_file():
            continue
        try:
            with p.open("rb") as fh:
                if b"\0" in fh.read(8192):
                    continue
            yield name, p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue


def _exempt(name: str, shape: str) -> bool:
    return any(name.endswith(suffix) and (allowed is None or allowed == shape)
               for suffix, allowed in ALLOWED)


def test_pii_shaped_literals_are_absent():
    """Runs on any clone, denylist or not. Shape, not identity."""
    found: list[str] = []
    for name, text in _tracked_text_files():
        for shape, rx in SHAPES.items():
            if _exempt(name, shape):
                continue
            for lineno, line in enumerate(text.splitlines(), start=1):
                m = rx.search(line)
                if not m:
                    continue
                if shape == "UK mobile" and _DRAMA.search(m.group(0)):
                    continue
                # Report the location, never the value: this assertion message
                # ends up in CI logs.
                found.append(f"{name}:{lineno}  {shape}")
    assert not found, (
        "personal-data-shaped literals in tracked files:\n  "
        + "\n  ".join(sorted(found))
        + "\n\nUse the synthetic identity in tests/persona.py. If a match is "
          "genuinely fine, add it to ALLOWED with a reason."
    )


def test_tracked_tree_carries_no_denylisted_term():
    """The real gate. Skips where no denylist resolves, which is the honest
    pytest expression of leakcheck's 'unconfigured' state."""
    p = subprocess.run([sys.executable, str(LEAKCHECK), "--tree", "--json"],
                       cwd=REPO_ROOT, capture_output=True, text=True)
    assert p.returncode in (0, 1), f"leakcheck errored ({p.returncode}): {p.stderr}"
    report = json.loads(p.stdout)
    if report["status"] == "unconfigured":
        pytest.skip("no denylist configured (see tools/leakcheck.py)")
    where = sorted({h["where"] for h in report["hits"]})
    assert not where, (
        f"{len(report['hits'])} denylisted-term hit(s) in:\n  " + "\n  ".join(where)
        + "\n\nRun: python tools/leakcheck.py --tree --require-denylist"
    )


def test_every_real_config_is_gitignored():
    """A `config/*.yaml` with a `*.sample.yaml` sibling holds the real thing.

    `.gitignore` names the real configs one at a time rather than globbing, because
    `config/form_field_map.yaml` and `config/site_adapters.yaml` are deliberately
    tracked. That is correct and it is also a trap: a new real config is tracked by
    DEFAULT, and the leak gate would not save it. `tools/leakcheck.py` only knows the
    owner's denylist, and a company name matches none of the PII shapes above, so a
    roster of a few hundred real employers could be committed with every gate green.

    Added when config/firm_size.yaml was introduced (2026-09-17); it passes for the
    three configs that already existed, and fails the moment a fourth arrives without
    its ignore line.
    """
    root = REPO_ROOT
    samples = sorted((root / "config").glob("*.sample.yaml"))
    assert samples, "expected sample configs under config/"
    missing = []
    for sample in samples:
        real = sample.with_name(sample.name.replace(".sample.yaml", ".yaml"))
        r = subprocess.run(["git", "check-ignore", "-q", str(real)], cwd=root)
        if r.returncode != 0:
            missing.append(real.relative_to(root).as_posix())
    assert not missing, (
        "these real configs are NOT gitignored; add each to .gitignore beside the "
        f"others: {', '.join(missing)}")
