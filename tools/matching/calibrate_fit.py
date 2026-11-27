"""Read the tracker's OUTCOMES back and report interview/rejection rate per bucket.

`score_match.py` has never read a single result. It scores a job the same way on
day 411 as on day 1, while the tracker holds the only evidence that says whether
any of those scores predicted anything. This tool closes the loop by REPORTING,
not by re-weighting: with 14 interviews across the whole corpus, every bucket is
small enough that an automatic prior would be fitting noise. So it prints rates
with counts, a human reads them, and any prior that survives that reading gets
added to `score_job` by hand and written down in `workflows/match_and_score.md`.

    python tools/matching/calibrate_fit.py
    python tools/matching/calibrate_fit.py --dimension fit,source --json
    python tools/matching/calibrate_fit.py --input .tmp/rows.json --min-n 10

Denominator: APPLIED rows only. An `Interested` row that was never sent carries
no outcome, and leaving those in the denominator halves every rate for no reason.
A row counts as applied when it has an `applied` date OR a status past the point
of no return (Applied/Rejected/Interview/Closed/Withdrawn/Offer), because the date
cell was filled inconsistently for the first few months and the status was not.

That is the wide reading, and it is the default. `--dated-only` takes the narrow
one, an `applied` date and nothing else. The two differ by the Closed and
Withdrawn rows carrying no date, which are mostly adverts that expired or were
dropped BEFORE anything was sent, so the wide reading dilutes every rate a little.
The narrow one is the baseline figure to track over time; the wide one is the
safer denominator when asking whether a bucket ever converts at all. The header
line always prints both counts so the number can never be quoted without its
definition.

Numerators: `interview` = furthest_stage or status of Interview (furthest_stage
is the honest one, since a row that reached a screen and then lost sits at status
Rejected forever). `rejected` = status Rejected. The remainder is `silent`, which
is the largest cell in the table and the one worth staring at.

Buckets are independent views over the same applied rows, so the per-dimension
totals do not have to agree: a row with no Match Score appears under `(blank)` in
the fit dimension and under its real sector in the sector dimension, and the
notes dimension only sees rows whose notes carry a parseable signal at all.

Reads the same rows as `tools/tracker/query.py` (`_sheets.read_existing_rows`).
`--input` takes a JSON list of row dicts instead, so the tests and any offline
re-run need no credentials and no network.

Env: GOOGLE_APPLICATION_CREDENTIALS, JOB_TRACKER_SHEET_ID (or --sheet-id).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# Own directory too: running this as a script puts it on sys.path for free, but
# the workflow-command meta-test imports the module by spec, and then a sibling
# import (_firm_size) is unresolvable. That failure looks like a broken tool.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _cli import EXIT_NO, EXIT_OK, EXIT_USAGE, die, read_json, run  # noqa: E402
from _sheets import (DEFAULT_TAB, get_sheets_service,  # noqa: E402
                     read_existing_rows, resolve_sheet_id)
from _firm_size import (UNKNOWN as FIRM_UNKNOWN, classify,  # noqa: E402
                        coverage as firm_coverage, load_firm_sizes)

# Statuses that can only be reached by having sent something. `Interested` and
# `New` are deliberately absent: they are the pre-application states.
APPLIED_STATUSES = {"applied", "rejected", "interview", "closed", "withdrawn", "offer"}

# Bands, high to low. The cuts match how the shortlist is actually read: 85+ is
# "tailor this today", 70-84 "worth tailoring", 50-69 "only if the week is thin",
# below 50 "did not make the shortlist on merit".
BANDS: tuple[tuple[int, str], ...] = ((85, "85+"), (70, "70-84"), (50, "50-69"), (0, "0-49"))
BLANK = "(blank)"

# Signals a human wrote into `notes` in a stable enough form to count. These are
# the only structured facts in the free-text column, so they are parsed rather
# than guessed at, and anything that does not match simply does not bucket.
NOTE_SIGNALS: tuple[tuple[str, str], ...] = (
    # "Trad-SWE interview risk: none" is written by the tailoring step; "NO
    # trad-SWE" is the older hand-written form of the same claim.
    ("trad_swe:none", r"trad-swe interview risk:\s*none|\bno\s+trad-swe\b"),
    ("trad_swe:flagged", r"trad-swe interview risk:\s*(?!none\b)[a-z]"),
    # Firm size has no column, so the only record of it is prose. Low coverage is
    # the point of reporting n beside the rate.
    ("firm_size:big", r"\bbig[- ]firm\b|\bmega[- ]?firm\b|\blarge (?:practice|firm)\b"),
    ("ai_signals", r"\bai signals:"),
    ("priority", r"\bPRIORITY\b"),
)

DIMENSIONS = ("fit", "sector", "source", "status", "furthest_stage", "notes",
              "firm_size")

# Below this share of applied rows classified, the firm_size table prints its
# counts but NOT its rates. A half-filled list does not merely add noise: an
# unclassified big firm is a missing zero-interview row, so the big bucket's rate
# is biased upward and the prior biased down. A plausible-looking 0.0% beside a
# partial n is the single most likely way this feature produces a wrong answer,
# because it confirms what the reader already believes.
FIRM_COVERAGE_FLOOR = 0.80

# Dimensions that partition ON the outcome. `status` = Applied and `status` =
# Rejected hold zero interviews BY CONSTRUCTION, because a row that reached one
# carries the Interview status instead. Asking "is that zero surprising?" of a
# bucket defined by not having interviewed is circular, and the first live run
# duly marked four such buckets as findings. The zero marker is for dimensions
# that are independent of the outcome: fit, sector, source, notes, firm_size.
OUTCOME_DIMENSIONS = ("status", "furthest_stage")


# ------------------------------------------------------------------- parsing
def parse_score(value: object) -> int | None:
    """First integer in a Match Score cell, or None.

    The column is hand-edited, so it holds `63`, `63%`, `~40`, `35-40` and ``.
    A leading-integer parse is deliberate: for `35-40` the low end is the
    conservative band, which is the one a calibration table should believe.
    """
    m = re.search(r"-?\d+", str(value or ""))
    if not m:
        return None
    return int(m.group())


def fit_band(value: object) -> str:
    score = parse_score(value)
    if score is None:
        return BLANK
    for floor, label in BANDS:
        if score >= floor:
            return label
    return BANDS[-1][1]         # negative scores land in the bottom band


def note_signals(notes: object) -> list[str]:
    """Every NOTE_SIGNALS label whose pattern fires. A row can carry several."""
    text = str(notes or "")
    return [label for label, rx in NOTE_SIGNALS if re.search(rx, text, re.I)]


def has_applied_date(row: dict) -> bool:
    return bool(str(row.get("applied") or "").strip())


def is_applied(row: dict, *, dated_only: bool = False) -> bool:
    if has_applied_date(row):
        return True
    if dated_only:
        return False
    return str(row.get("status") or "").strip().lower() in APPLIED_STATUSES


def reached_interview(row: dict) -> bool:
    """furthest_stage OR status. A row that interviewed and was then rejected
    keeps the stage and loses the status, so reading status alone finds 3 of 14."""
    return "interview" in {str(row.get("furthest_stage") or "").strip().lower(),
                           str(row.get("status") or "").strip().lower()}


def was_rejected(row: dict) -> bool:
    return str(row.get("status") or "").strip().lower() == "rejected"


# ------------------------------------------------------------------ bucketing
def _blank(value: object) -> str:
    return str(value or "").strip() or BLANK


def bucket_keys(row: dict, dimension: str,
                sizes: dict[str, str] | None = None) -> list[str]:
    """The bucket(s) one row belongs to in one dimension. Usually one; `notes`
    returns zero or many, which is why every caller treats this as a list."""
    if dimension == "fit":
        return [fit_band(row.get("match_score"))]
    if dimension == "notes":
        return note_signals(row.get("notes"))
    if dimension == "firm_size":
        return [classify(row.get("company"), sizes or {}) or FIRM_UNKNOWN]
    return [_blank(row.get(dimension))]


def tally(rows: list[dict], dimension: str, *,
          sizes: dict[str, str] | None = None) -> list[dict]:
    """Counts and rates per bucket for one dimension, over APPLIED rows only.

    Pure: takes row dicts, returns dicts. Sorted by n descending so the buckets
    with something to say come first, and by label for a stable tie-break.
    """
    counts: dict[str, dict[str, int]] = {}
    for row in rows:
        # Interview and rejection OVERLAP: the commonest good outcome in this
        # corpus is a screen followed by a no, and that row is both. So silence
        # is counted directly rather than subtracted, which would go negative.
        interviewed, rejected = reached_interview(row), was_rejected(row)
        for key in bucket_keys(row, dimension, sizes):
            cell = counts.setdefault(key, {"n": 0, "interview": 0, "rejected": 0,
                                           "silent": 0})
            cell["n"] += 1
            cell["interview"] += interviewed
            cell["rejected"] += rejected
            cell["silent"] += not (interviewed or rejected)
    out = []
    for key, cell in counts.items():
        n = cell["n"]
        out.append({
            "bucket": key,
            "n": n,
            "interview": cell["interview"],
            "rejected": cell["rejected"],
            # Neither interviewed nor rejected: sent and never answered. It is the
            # headline number of this whole report, so it survives into --json
            # rather than being derived at print time.
            "silent": cell["silent"],
            "interview_rate": round(cell["interview"] / n, 4),
            "rejection_rate": round(cell["rejected"] / n, 4),
        })
    return sorted(out, key=lambda d: (-d["n"], d["bucket"]))


def calibrate(rows: list[dict], dimensions: list[str], *,
              dated_only: bool = False,
              sizes: dict[str, str] | None = None) -> dict:
    """The whole report as data. The CLI only formats what this returns."""
    applied = [r for r in rows if is_applied(r, dated_only=dated_only)]
    interviews = sum(reached_interview(r) for r in applied)
    return {
        "rows": len(rows),
        "applied": len(applied),
        "denominator": "applied date only" if dated_only else "date or post-send status",
        # Always carried, whichever denominator was chosen, so a quoted rate can
        # be reconciled against the other reading without a second run.
        "applied_dated": sum(has_applied_date(r) for r in rows),
        "interviews": interviews,
        "rejected": sum(was_rejected(r) for r in applied),
        "interview_rate": round(interviews / len(applied), 4) if applied else None,
        # Qualifies the whole firm_size table, so it sits at the top level rather
        # than inside the dimension: a rate piped out of --json without its
        # coverage beside it is a number nobody can check.
        "firm_size_coverage": firm_coverage(applied, sizes or {})["share"],
        "firm_size_classified": firm_coverage(applied, sizes or {})["classified"],
        "dimensions": {d: tally(applied, d, sizes=sizes) for d in dimensions},
    }


# ---------------------------------------------------------------- formatting
def _pct(x: float) -> str:
    return f"{100 * x:5.1f}%"



def _zero_note(report: dict, min_n: int, base: float) -> str:
    """Spell out what a zero-interview bucket does and does not prove.

    Without this, the feature's only output is a 0.0% beside a respectable n, and
    that is how a coincidence becomes a scoring rule. Worked on the live corpus:
    at a base rate near 4.7%, zero out of 36 happens about 17% of the time by
    chance alone, the 95% upper bound on that bucket's true rate is 8.3% (rule of
    three), and it would take about 62 applications at zero before the bucket
    alone cleared p<0.05. Direction, not proof.
    """
    need = 1
    while (1.0 - base) ** need >= 0.05:
        need += 1
    out = []
    for dim, buckets in report["dimensions"].items():
        if dim in OUTCOME_DIMENSIONS:
            continue
        for b in buckets:
            if b["interview"] == 0 and b["n"] >= min_n and base > 0:
                n = b["n"]
                out.append(
                    f"    {dim}/{b['bucket']}: 0 of {n} happens ~"
                    f"{100 * (1.0 - base) ** n:.0f}% of the time by chance. 95% upper "
                    f"bound on this bucket's true rate: {100 * 3.0 / n:.1f}%.")
    return (f"\n  0 = a zero-interview bucket, and n alone does not make it a finding. "
            f"At the corpus\n      rate of {100 * base:.1f}%, a bucket needs about "
            f"{need} applications at zero to reach p<0.05 on its own:\n"
            + "\n".join(out))


def render(report: dict, min_n: int) -> str:
    """A table per dimension. `?` marks a bucket too small to act on.

    The marker is not decoration. The one thing this tool must not do is let a
    2-of-3 bucket read like a finding, and a rate column with no n beside it is
    exactly how that happens.
    """
    lines = [
        f"\n  {report['applied']} applied of {report['rows']} rows "
        f"({report['denominator']}; {report['applied_dated']} carry an applied date); "
        f"{report['interviews']} reached interview"
        + (f" ({_pct(report['interview_rate']).strip()})" if report["interview_rate"]
           is not None else "")
        + f", {report['rejected']} rejected.",
        f"  Rates are per applied row. `?` = n < {min_n}, report only, do not act on it.",
    ]
    base = report.get("interview_rate") or 0.0
    zero_seen = False
    for dim, buckets in report["dimensions"].items():
        lines.append(f"\n  {dim}")
        sparse = (dim == "firm_size"
                  and report.get("firm_size_coverage", 0.0) < FIRM_COVERAGE_FLOOR)
        if sparse:
            lines.append(
                f"    coverage {_pct(report.get('firm_size_coverage', 0.0)).strip()} "
                f"of applied rows: too sparse to read as a finding, so rates are "
                f"withheld. Fill config/firm_size.yaml (--list-unclassified).")
        width = max([len(b["bucket"]) for b in buckets] + [6])
        lines.append(f"    {'bucket'.ljust(width)}  {'n':>4}  {'intvw':>5}  "
                     f"{'rate':>6}  {'rej':>4}  {'rate':>6}  {'silent':>6}")
        for b in buckets:
            marks = ""
            # A zero-interview bucket that CLEARS min_n prints a clean 0.0% and
            # reads like a finding; `?` is a denominator warning and never fires
            # on it. That is the defect this marker exists for.
            if (b["interview"] == 0 and b["n"] >= min_n and base > 0
                    and dim not in OUTCOME_DIMENSIONS):
                marks += " 0"
                zero_seen = True
            if b["n"] < min_n:
                marks += " ?"
            irate = "   n/a" if sparse else _pct(b["interview_rate"])
            rrate = "   n/a" if sparse else _pct(b["rejection_rate"])
            lines.append(
                f"    {b['bucket'].ljust(width)}  {b['n']:>4}  {b['interview']:>5}  "
                f"{irate}  {b['rejected']:>4}  {rrate}  {b['silent']:>6}{marks or '  '}")
        if not buckets:
            lines.append("    (no applied row carries this signal)")
    if zero_seen:
        lines.append(_zero_note(report, min_n, base))
    return "\n".join(lines)


# ---------------------------------------------------------------------- main
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--input", type=Path, default=None,
                    help="JSON list of tracker row dicts instead of reading the sheet")
    ap.add_argument("--dimension", default=",".join(DIMENSIONS),
                    help="comma-separated: " + ", ".join(DIMENSIONS))
    ap.add_argument("--dated-only", action="store_true",
                    help="count a row as applied ONLY when it has an applied date "
                         "(narrow denominator; this is the baseline rate to track)")
    ap.add_argument("--min-n", type=int, default=20,
                    help="buckets smaller than this are flagged as unreliable (default: 20)")
    ap.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    ap.add_argument("--output", type=Path, default=None, help="write the JSON here")
    ap.add_argument("--sheet-id", default=None,
                    help="tracker spreadsheet id (default: $JOB_TRACKER_SHEET_ID)")
    ap.add_argument("--firm-size-config", type=Path, default=None,
                    help="firm-size YAML (default: config/firm_size.yaml, falling "
                         "back to config/firm_size.sample.yaml when absent)")
    ap.add_argument("--list-unclassified", action="store_true",
                    help="print every applied-row company missing from the "
                         "firm-size config, by application count, and exit")
    ap.add_argument("--tab", default=DEFAULT_TAB)
    return ap


def load_rows(args) -> list[dict]:
    """Sheet or file. Blank rows are dropped either way, the same test query.py
    uses, so a trailing empty row on the tab cannot inflate a denominator."""
    if args.input:
        data = read_json(args.input)
        if not isinstance(data, list):
            die(f"--input must be a JSON list of row dicts, got {type(data).__name__}",
                EXIT_USAGE)
        rows = [r for r in data if isinstance(r, dict)]
        if len(rows) != len(data):
            die("--input contains entries that are not objects", EXIT_USAGE)
    else:
        sheet_id = resolve_sheet_id(args.sheet_id)
        rows = read_existing_rows(get_sheets_service(), sheet_id, args.tab)
    return [r for r in rows
            if any(str(v).strip() for k, v in r.items() if k != "_row")]


def main() -> int:
    args = build_parser().parse_args()
    dims = [d.strip() for d in args.dimension.split(",") if d.strip()]
    unknown = [d for d in dims if d not in DIMENSIONS]
    if unknown:
        die(f"unknown dimension: {', '.join(unknown)}. Valid: {', '.join(DIMENSIONS)}",
            EXIT_USAGE)
    if not dims:
        die("--dimension is empty", EXIT_USAGE)

    rows = load_rows(args)
    sizes = load_firm_sizes(args.firm_size_config)

    if args.list_unclassified:
        applied = [r for r in rows if is_applied(r, dated_only=args.dated_only)]
        cov = firm_coverage(applied, sizes)
        missing = cov["unclassified_firms"]
        print(f"\n  {len(applied) - cov['classified']} of {len(applied)} applied rows "
              f"carry no firm-size classification "
              f"({100 * (1 - cov['share']):.1f}%).")
        print("  Add them to config/firm_size.yaml. Sorted by applications, but the "
              "tail IS the corpus here:")
        print("  most companies appear exactly once, so there is no useful 'top N' "
              "stopping point, and stopping early\n  biases the big bucket rather "
              "than just thinning it.\n")
        for name, count in missing:
            print(f"    {count:>3}  {name}")
        print(f"\n  {len(missing)} distinct companies. Write the file, never "
              f"--output into a tracked path.")
        return EXIT_OK

    report = calibrate(rows, dims, dated_only=args.dated_only, sizes=sizes)

    if args.json or args.output:
        payload = json.dumps(report, indent=2)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(payload, encoding="utf-8")
            print(f"  report -> {args.output}")
        else:
            print(payload)
    else:
        print(render(report, args.min_n))

    # Nothing applied means the corpus cannot answer the question yet. That is a
    # clean "no", not a crash and not a success with an empty table.
    return EXIT_NO if not report["applied"] else EXIT_OK


if __name__ == "__main__":
    run(main)
