"""Firm size per employer: the one record of the strongest prior in this system.

The prior is that applications to mega/big firms convert at zero while every
interview came from a mid or small employer. It was counted by hand, once, and
then lived only in prose, which is why `workflows/match_and_score.md` had to
admit that the strongest signal in the whole system was not reproducible from the
tracker. `calibrate_fit.py`'s existing `firm_size:big` note signal greps the free
text column and fires on about three rows, which is not a measurement.

This module holds the lookup. It does NOT score: `calibrate_fit.py` reports, and
any prior that survives a human reading gets added to `score_job` by hand as a
separate and deliberate decision.

Shared library (leading underscore), so the tool-interface meta-tests skip it.
"""
from __future__ import annotations

import sys
from pathlib import Path

_TOOLS = Path(__file__).resolve().parent.parent
_REPO_ROOT = _TOOLS.parent
sys.path.insert(0, str(_TOOLS))
sys.path.insert(0, str(_TOOLS / "tracker"))
from _cli import EXIT_USAGE, die, read_yaml  # noqa: E402
from cross_reference import normalise_company  # noqa: E402

SIZES: tuple[str, ...] = ("big", "mid", "small")
AGENCY = "agency"
BUCKETS: tuple[str, ...] = SIZES + (AGENCY,)
UNKNOWN = "(unclassified)"

DEFAULT_CONFIG = _REPO_ROOT / "config" / "firm_size.yaml"
SAMPLE_CONFIG = _REPO_ROOT / "config" / "firm_size.sample.yaml"


def firm_key(company: object) -> str:
    """The lookup key for a Company cell.

    Delegates to the tracker's `normalise_company` rather than adding a third
    normaliser to this repo. Measured over the 304 distinct companies among
    applied rows: 302 distinct keys, 2 collisions (both the same firm written two
    ways, which is the desired behaviour), 0 empty keys.

    The one patch is the same one `_outreach.outreach_key` applies: a name made
    ENTIRELY of boilerplate ("Design Studio") strips to the empty string and would
    then collide with every other such firm. It never fired on this corpus, but it
    is one row away, and an empty key silently merging two employers is exactly
    the kind of wrong this file exists to avoid.
    """
    raw = str(company or "").strip()
    key = normalise_company(raw)
    if key:
        return key
    return "".join(ch for ch in raw.lower() if ch.isalnum())


def load_firm_sizes(path: Path | None = None) -> dict[str, str]:
    """{firm_key: bucket}, from the real config or the tracked sample.

    Falling back to the sample when the real file is absent is the contract
    `salary_bench.load_families` already uses, so a fresh clone runs rather than
    dying on a gitignored file it was never going to have.
    """
    target = Path(path) if path else DEFAULT_CONFIG
    if not target.exists():
        if path:
            die(f"--firm-size-config not found: {target}", EXIT_USAGE)
        target = SAMPLE_CONFIG
    if not target.exists():
        return {}

    data = read_yaml(target, "--firm-size-config") or {}
    if not isinstance(data, dict):
        die(f"{target} must be a mapping of bucket -> list of firms", EXIT_USAGE)

    sizes: dict[str, str] = {}
    seen: dict[str, str] = {}
    for bucket, names in data.items():
        if bucket == "version":
            continue
        if bucket not in BUCKETS:
            die(f"{target}: unknown bucket {bucket!r}. Valid: {', '.join(BUCKETS)}",
                EXIT_USAGE)
        for name in names or []:
            key = firm_key(name)
            if not key:
                continue
            if key in seen and seen[key] != bucket:
                # Never last-wins. A firm in two buckets makes one cell of the
                # table wrong, and nothing downstream could detect it.
                die(f"{target}: {name!r} is listed under both {seen[key]!r} and "
                    f"{bucket!r}. Pick one.", EXIT_USAGE)
            seen[key] = bucket
            sizes[key] = bucket
    return sizes


def classify(company: object, sizes: dict[str, str]) -> str | None:
    """"big" | "mid" | "small" | "agency", or None for NOT IN THE LIST.

    None is a distinct fact from "small" and must never be folded into it. An
    unclassified big firm is a missing zero-interview row, which biases the big
    bucket's rate upward and the prior downward: the measurement would quietly
    argue against the thing it was built to test.

    Exact key match only. `cross_reference._company_match` has a token-subset rule
    that is right for deduplication and wrong here, because a `big` entry for
    "Acme Architects" would capture an unrelated "Acme", and a false `big` on a
    row that interviewed is the one error that manufactures support for the prior.
    """
    return sizes.get(firm_key(company)) or None


def coverage(rows: list[dict], sizes: dict[str, str]) -> dict:
    """How much of the corpus is actually classified, and what is missing.

    The count matters more than it looks: below roughly 80% coverage the `big`
    cell is not merely noisy, it is biased, so `calibrate_fit` refuses to print
    rates under that line rather than showing a plausible 0.0% next to n=36.
    """
    counts: dict[str, int] = {}
    classified = 0
    for row in rows:
        bucket = classify(row.get("company"), sizes)
        if bucket:
            classified += 1
        name = str(row.get("company") or "").strip()
        if not bucket and name:
            counts[name] = counts.get(name, 0) + 1
    return {
        "rows": len(rows),
        "classified": classified,
        "share": round(classified / len(rows), 4) if rows else 0.0,
        "unclassified_firms": sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])),
    }
