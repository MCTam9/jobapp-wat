"""Salary benchmark from the corpus (2026-09-08): what to write into a blank
salary cell, derived from what is actually in the pipeline rather than a guess.

46 `Interested` rows had no salary and every estimate so far was made by hand.
`score_match._salary_band` already parses a GBP band out of free text and
`score_match._salary_spans_levels` already knows when a range is really several
levels flattened into one (Ashby-style tables collapsed by an aggregator, see
score_match.py's own note on that). This tool reuses both rather than
reimplementing them, and adds only the part that did not exist: clustering by
title FAMILY and reporting p25/p50/p75/n per family.

Families are the `searches[].query` strings in config/search.yaml (gitignored,
so this falls back to config/search.sample.yaml, and --families overrides
either). Those strings are already tuned as literal, high-precision titles
("Full Stack Engineer", not "engineering roles"), so reusing them as the
clustering key needs no new taxonomy and stays consistent with how the scraper
itself groups roles.

A job (or tracker row) is matched to a family with the SAME word-boundary
phrase matcher score_match uses for profile keywords (`_norm` +
`_phrase_pattern`, imported rather than copied) so "AI Engineer" matches
"Senior AI Engineer" but not "Applied AI Engineer" unless that literal phrase
is also a family. A title can land in more than one family: "Full Stack
Product Engineer" is genuinely both, and splitting it arbitrarily would throw
away a real data point either way.

The salary point for one job/row is the MIDPOINT of its parsed band, never the
floor or ceiling alone: score_match reads the floor as a level signal because
a ceiling is "somebody else's salary" on a spanning band, but a genuine
single-level band's midpoint is the best single number for a distribution
benchmark. Bands `_salary_spans_levels` flags are skipped entirely rather than
guessed at, same as score_match does for the level adjustment.

    python tools/matching/salary_bench.py --inputs .tmp/*_all_*.json \\
        --tracker-json .tmp/tracker_export.json --json

Reports go to stdout as a table by default, --json for the machine-readable
form, --output to also write the full per-family report to a file. Read-only:
no sheet write, no LLM call.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _cli import EXIT_NO, EXIT_OK, EXIT_USAGE, die, read_json, read_yaml, run  # noqa: E402
from _jobio import load_jobs  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from score_match import _norm, _phrase_pattern, _salary_band, _salary_spans_levels  # noqa: E402

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_CONFIG = _REPO_ROOT / "config" / "search.yaml"
_SAMPLE_CONFIG = _REPO_ROOT / "config" / "search.sample.yaml"


# --------------------------------------------------------------------------- #
def load_families(config_path: Path | None, families_arg: str | None) -> list[str]:
    """Family names, in the order they are worth reporting. `--families`
    overrides everything; otherwise the deduped `searches[].query` strings from
    `config_path`, defaulting to config/search.yaml and falling back to the
    tracked sample when the real (gitignored) file is absent -- the same
    fallback --profile and every other tool that reads it already relies on."""
    if families_arg:
        seen: set[str] = set()
        fams: list[str] = []
        for f in families_arg.split(","):
            f = f.strip()
            if f and f not in seen:
                seen.add(f)
                fams.append(f)
        if not fams:
            die("--families was given but empty", EXIT_USAGE)
        return fams

    path = config_path or (_DEFAULT_CONFIG if _DEFAULT_CONFIG.exists() else _SAMPLE_CONFIG)
    if not path.exists():
        die(f"no search config found ({path}); pass --families explicitly", EXIT_USAGE)
    cfg = read_yaml(path, "--config") or {}
    seen: set[str] = set()
    families: list[str] = []
    for entry in cfg.get("searches", []) or []:
        q = (entry.get("query") or "").strip()
        if q and q not in seen:
            seen.add(q)
            families.append(q)
    if not families:
        die(f"{path} has no searches[].query entries", EXIT_USAGE)
    return families


def family_matches(title: str, families: list[str]) -> list[str]:
    """Every family whose literal phrase appears in `title`, word-bounded (the
    same matcher score_match uses for profile keywords). A title can match more
    than one family -- it is genuinely counted in both rather than picking one
    arbitrarily."""
    norm = _norm(title or "")
    hits = []
    for fam in families:
        pat = _phrase_pattern(_norm(fam))
        if pat and re.search(pat, norm):
            hits.append(fam)
    return hits


_SENIOR_TITLE = re.compile(
    r"\b(?:senior|lead|staff|principal|founding|head of|director|manager|chief|vp)\b"
    r"|\bsr\.?\b", re.I)
_CEILING_ONLY = re.compile(r"\bup\s+to\s+£", re.I)

# Below this many points a percentile is a coincidence, so the string form that
# would be pasted into a cell is withheld; the counts still print so the gap is
# visible rather than silently filled with one poster's number.
MIN_N = 3


def salary_point(record: dict) -> int | None:
    """The midpoint GBP figure for one job or tracker row, or None if it names
    no plausible band, or the band spans levels (score_match's own guard: a
    flattened multi-level range says nothing about ONE level, so it is refused
    rather than guessed at)."""
    title = str(record.get("position") or record.get("title") or "")
    # The first live run put "AI Engineer" at £130-155k: every point was a senior
    # or founding title, or a recruiter's "(up to £170k)" ceiling read as a band
    # of one. The bench exists to fill a JUNIOR row, so a senior title is a
    # different distribution and a ceiling alone is nobody's salary.
    if _SENIOR_TITLE.search(title):
        return None
    text = " ".join(str(record.get(k) or "")
                    for k in ("position", "title", "description", "salary", "notes"))
    floor, ceiling = _salary_band(text)
    if floor is None or _salary_spans_levels(floor, ceiling):
        return None
    if floor == ceiling and _CEILING_ONLY.search(text):
        return None
    return (floor + ceiling) // 2


# ------------------------------------------------------------------- percentile
def percentile(values: list[int], pct: float) -> int:
    """Linear-interpolation percentile over a small in-memory list. No numpy
    dependency exists anywhere else in this tree, and n here is small (tens to
    low hundreds per family), so a hand-rolled interpolation is plenty."""
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    k = (len(s) - 1) * pct
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    if lo == hi:
        return round(s[lo])
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo))


def bench_family(points: list[int]) -> dict:
    """p25/p50/p75/n for one family, plus the string form that fills a blank
    salary cell: `£X-Yk (bench, n=N)`. Deliberately tagged `bench` rather than
    the `(est.)` a hand estimate carries, so the two provenances never get
    confused on the same row."""
    n = len(points)
    if n == 0:
        return {"n": 0, "p25": None, "p50": None, "p75": None, "bench": None}
    p25, p50, p75 = percentile(points, 0.25), percentile(points, 0.5), percentile(points, 0.75)
    if n < MIN_N:
        return {"n": n, "p25": p25, "p50": p50, "p75": p75, "bench": None}
    lo, hi = round(p25 / 1000), round(p75 / 1000)
    if hi <= lo:
        hi = lo + 1     # a tight cluster still reads as a range
    return {"n": n, "p25": p25, "p50": p50, "p75": p75,
            "bench": f"£{lo}-{hi}k (bench, n={n})"}


def build_report(jobs: list[dict], tracker_rows: list[dict], families: list[str]) -> dict:
    """Pure: family -> {n, p25, p50, p75, bench}. Every family in `families`
    appears in the output even at n=0, so a caller can see what was searched
    for and came up empty, not just what happened to have data."""
    by_family: dict[str, list[int]] = {fam: [] for fam in families}
    for record in list(jobs) + list(tracker_rows):
        title = record.get("position") or record.get("title") or ""
        pt = salary_point(record)
        if pt is None:
            continue
        for fam in family_matches(title, families):
            by_family[fam].append(pt)
    return {fam: bench_family(pts) for fam, pts in by_family.items()}


# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Salary benchmark (p25/p50/p75/n) clustered by title family, "
                    "from the scraped/merged jobs corpus and (optionally) a "
                    "tracker JSON export.")
    ap.add_argument("--inputs", nargs="+", required=True, type=Path,
                    help="scraped/merged jobs JSON files, e.g. .tmp/*_all_*.json "
                         "(globs expanded by the shell)")
    ap.add_argument("--tracker-json", type=Path,
                    help="tracker rows as a JSON export (a list of row dicts), "
                         "NOT a live sheet read -- keeps this tool offline")
    ap.add_argument("--config", type=Path,
                    help="search.yaml to read families from (default: "
                         "config/search.yaml, falling back to "
                         "config/search.sample.yaml when absent)")
    ap.add_argument("--families", help="comma-separated family names, overrides --config")
    ap.add_argument("--output", type=Path, help="write the full per-family report as JSON")
    ap.add_argument("--json", action="store_true",
                    help="print the report as JSON instead of a table")
    return ap


def main() -> int:
    ap = build_parser()
    args = ap.parse_args()

    families = load_families(args.config, args.families)

    jobs: list[dict] = []
    for path in args.inputs:
        if not path.exists():
            die(f"--inputs not found: {path}", EXIT_USAGE)
        try:
            jobs.extend(load_jobs(path))
        except ValueError as e:
            print(f"  warn: {e}, skipping", file=sys.stderr)

    tracker_rows: list[dict] = []
    if args.tracker_json:
        data = read_json(args.tracker_json, "--tracker-json")
        if not isinstance(data, list):
            die("--tracker-json must be a JSON list of row dicts", EXIT_USAGE)
        tracker_rows = data

    report = build_report(jobs, tracker_rows, families)

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        n_fam = len(families)
        print(f"salary_bench: {len(jobs)} job(s), {len(tracker_rows)} tracker row(s), "
              f"{n_fam} famil{'y' if n_fam == 1 else 'ies'}")
        for fam, r in sorted(report.items(), key=lambda kv: kv[1]["n"], reverse=True):
            if r["n"] == 0:
                print(f"  {fam}: n=0 (no salary data)")
            else:
                print(f"  {fam}: p25=£{r['p25']:,} p50=£{r['p50']:,} "
                      f"p75=£{r['p75']:,}  {r['bench']}")
        if args.output:
            print(f"  -> {args.output}")

    total_n = sum(r["n"] for r in report.values())
    return EXIT_OK if total_n else EXIT_NO


if __name__ == "__main__":
    run(main)
