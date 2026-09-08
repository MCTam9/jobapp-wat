"""Step 2 of scrape_jobs: merge per-search stubs → filter → dedup → jobs_raw.json.

The search adapters each write one file of stubs (`{"jobs": [...]}` or a bare
list — this tool tolerates both). This tool combines them, applies the
`config/search.yaml` `filters` block, dedups by `link` (the canonical key), and
writes a single bare list to `.tmp/jobs_raw.json` per `_schemas/job.json`.

Deterministic only — NO judgment about fit. It drops on coarse, mechanical rules
(title blocklist, location allowlist, age window); deciding which jobs actually
suit the user is the agent's job in match_and_score, never here.

    python tools/scraping/combine_jobs.py --inputs .tmp/li_*.json .tmp/in_*.json \
        --output .tmp/jobs_raw.json

Reports what it dropped and why — no silent truncation.

Optional daily-delta mode: `--since <previous merged json>` marks rows whose link
wasn't in that previous file as new, writes them to `--new-output`, and prints a
one-screen digest. Without `--since`, behaviour (including the exit code and the
summary block above) is unchanged.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _jobio import load_jobs  # noqa: E402  (shared loud loader + title<->position)
from _cli import die, run, EXIT_REFUSED, EXIT_USAGE  # noqa: E402

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_CONFIG = _REPO_ROOT / "config" / "search.yaml"


def _load_stubs(path: Path) -> list[dict]:
    # combine globs many files, so warn-and-skip a mis-shaped one rather than abort
    # the whole batch (loud, but resilient). Single-input stages let load_jobs raise.
    try:
        return load_jobs(path)
    except ValueError as e:
        print(f"  warn: {e} — skipping", file=sys.stderr)
        return []


def _age_days(posted: str, today: date) -> int | None:
    """Best-effort age in days from a board's coarse 'posted' string. Returns
    None when it can't be determined (caller keeps those — never drops on doubt)."""
    if not posted:
        return None
    s = posted.strip().lower()
    # ISO date, e.g. LinkedIn's '2026-06-03'
    m = re.search(r"\d{4}-\d{2}-\d{2}", s)
    if m:
        try:
            return (today - datetime.strptime(m.group(0), "%Y-%m-%d").date()).days
        except ValueError:
            pass
    # Absolute long date, e.g. Dezeen's '12 june 2026'
    m = re.search(r"\d{1,2}\s+[a-z]+\s+\d{4}", s)
    if m:
        for fmt in ("%d %B %Y", "%d %b %Y"):
            try:
                return (today - datetime.strptime(m.group(0), fmt).date()).days
            except ValueError:
                continue
    # Relative, e.g. 'posted 3 days ago', '30+ days ago', 'today', 'just posted'
    if "today" in s or "just posted" in s or "hour" in s or "minute" in s:
        return 0
    m = re.search(r"(\d+)\s*\+?\s*day", s)
    if m:
        return int(m.group(1))
    m = re.search(r"(\d+)\s*\+?\s*week", s)
    if m:
        return int(m.group(1)) * 7
    m = re.search(r"(\d+)\s*\+?\s*month", s)
    if m:
        return int(m.group(1)) * 30
    return None


def filter_jobs(jobs: list[dict], filters: dict, today: date,
                dropped_sink: list[dict] | None = None) -> tuple[list[dict], dict]:
    """Apply the search.yaml filters. Returns (kept, drop_counts_by_reason).

    Pass `dropped_sink` to collect every dropped job annotated with `_dropped_by`
    ('title' | 'location' | 'age'). Counts alone hide FALSE drops — a mis-tuned
    exclude_title term or a board writing "United Kingdom" instead of "London"
    silently bins a real fit. Auditing the dropped list is how those surface."""
    exclude_title = [t.lower() for t in (filters.get("exclude_title") or [])]
    keep_override = [t.lower() for t in (filters.get("keep_title_override") or [])]
    location_allow = [l.lower() for l in (filters.get("location_allow") or [])]
    max_age = filters.get("max_age_days")

    def _drop(job: dict, reason: str, detail: str = "") -> None:
        if dropped_sink is not None:
            rec = dict(job)
            rec["_dropped_by"] = reason
            if detail:
                rec["_dropped_detail"] = detail
            dropped_sink.append(rec)

    kept: list[dict] = []
    drops = {"title": 0, "location": 0, "age": 0, "rescued": 0}
    for j in jobs:
        title = (j.get("position") or "").lower()
        loc = (j.get("location") or "").lower()

        # Title blocklist — but a keep_title_override term rescues a Part II /
        # junior role wrongly snagged by a seniority word (e.g. "Part 2 project
        # lead" caught by "lead "). The override lifts the title drop only;
        # location and age filters still apply below.
        if any(bad in title for bad in exclude_title):
            if any(keep in title for keep in keep_override):
                drops["rescued"] += 1
            else:
                drops["title"] += 1
                _drop(j, "title", next(b for b in exclude_title if b in title))
                continue
        if location_allow and not any(ok in loc for ok in location_allow):
            drops["location"] += 1
            _drop(j, "location", j.get("location", ""))
            continue
        if max_age is not None:
            age = _age_days(j.get("posted", ""), today)
            if age is not None and age > max_age:
                drops["age"] += 1
                _drop(j, "age", f"{age}d ({j.get('posted','')})")
                continue
        kept.append(j)
    return kept, drops


def dedup(jobs: list[dict]) -> tuple[list[dict], int]:
    seen, out, dropped = set(), [], 0
    for j in jobs:
        link = j.get("link", "")
        if not link or link in seen:
            dropped += 1
            continue
        seen.add(link)
        out.append(j)
    return out, dropped


def find_new(jobs: list[dict], previous: list[dict]) -> list[dict]:
    """Rows in `jobs` whose link is absent from `previous`, the daily delta.

    Link-only, deliberately: this is a "what wasn't here yesterday" diff over
    ALREADY-merged output, not the tracker cross-reference (`cross_reference.py`
    does company matching and knows about applied/closed history; this doesn't)."""
    prev_links = {j.get("link", "") for j in previous}
    return [j for j in jobs if j.get("link", "") and j.get("link", "") not in prev_links]


def print_digest(new_jobs: list[dict]) -> None:
    """One-screen digest of the day's new rows: title, company, posted, salary
    (if present), link. Printed, never truncated: the count is the count."""
    print()
    print(f"New since last run: {len(new_jobs)}")
    print("=" * 40)
    for j in new_jobs:
        title = j.get("position") or j.get("title") or "(untitled)"
        company = j.get("company", "?")
        posted = j.get("posted", "")
        salary = j.get("salary", "")
        line = f"  {title} @ {company}"
        if posted:
            line += f"  ({posted})"
        if salary:
            line += f"  {salary}"
        print(line)
        print(f"    {j.get('link', '')}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Merge + filter + dedup job stubs.")
    ap.add_argument("--inputs", nargs="+", required=True, type=Path,
                    help="per-search JSON files (globs expanded by the shell)")
    ap.add_argument("--output", type=Path, default=_REPO_ROOT / ".tmp" / "jobs_raw.json")
    ap.add_argument("--config", type=Path, default=_DEFAULT_CONFIG)
    ap.add_argument("--max-age-days", type=int, default=None,
                    help="override config filters.max_age_days for a one-off window "
                         "(e.g. 14 = last 2 weeks); does not touch search.yaml")
    ap.add_argument("--tighten-age", action="store_true",
                    help="acknowledge a --max-age-days WINDOW TIGHTER than the config's. "
                         "Required, because tightening deletes roles the configured "
                         "policy would have kept, and the deletion is silent otherwise")
    ap.add_argument("--dropped-output", type=Path, default=None,
                    help="write every filtered-out job here, annotated with _dropped_by "
                         "(title/location/age), so false drops can be audited")
    ap.add_argument("--since", type=Path, default=None,
                    help="a previously-written merged JSON (an earlier --output). Rows "
                         "in today's merge whose link was absent from it are 'new': "
                         "written to --new-output and printed as a one-screen digest. "
                         "Without --since, behaviour is unchanged from today")
    ap.add_argument("--new-output", type=Path, default=None,
                    help="where to write the new-since rows (default: --output with a "
                         "_new suffix, e.g. jobs_raw.json -> jobs_raw_new.json). Only "
                         "used with --since")
    args = ap.parse_args()

    if not args.config.exists():
        die(f"--config not found: {args.config}", EXIT_USAGE,
            fix="cp config/search.sample.yaml config/search.yaml, then edit the "
                "searches and filters for the roles you want")
    if args.since is not None and not args.since.exists():
        die(f"--since not found: {args.since}", EXIT_USAGE,
            fix="pass the merged --output JSON from a previous run, or omit --since "
                "for a plain merge")
    filters = (yaml.safe_load(args.config.read_text(encoding="utf-8")) or {}).get("filters", {})
    config_max_age = filters.get("max_age_days")
    if args.max_age_days is not None:
        filters = {**filters, "max_age_days": args.max_age_days}  # copy: never mutate the loaded config
    today = date.today()

    raw: list[dict] = []
    per_file = []
    for p in args.inputs:
        if not p.exists():
            print(f"  warn: input not found, skipping: {p}", file=sys.stderr)
            continue
        stubs = _load_stubs(p)
        per_file.append((p.name, len(stubs)))
        raw.extend(stubs)

    # A CLI window TIGHTER than the config's deletes roles the configured policy
    # would have kept, and says only "age: N" about it. On 2026-09-02 a --max-age-days
    # 14 against a config of 30 binned 171 in-policy roles, among them Mace's Applied
    # AI Developer (which the user then found themselves), Ashby's Design Engineer and
    # Luma's Creative Technologist. Nothing in the run was wrong enough to notice.
    # So the tightening now has to be said out loud, priced first.
    if config_max_age is not None and args.max_age_days is not None \
            and args.max_age_days < config_max_age and not args.tighten_age:
        kept_config, _ = filter_jobs(raw, {**filters, "max_age_days": config_max_age}, today)
        kept_tight, _ = filter_jobs(raw, filters, today)
        in_policy = len(dedup(kept_config)[0]) - len(dedup(kept_tight)[0])
        die(f"--max-age-days {args.max_age_days} is tighter than the configured "
            f"{config_max_age}, and would delete {in_policy} job(s) that the config "
            f"window keeps.",
            EXIT_REFUSED,
            fix=f"run without --max-age-days to use the configured {config_max_age}-day "
                f"window, or pass --tighten-age to accept losing those {in_policy}.")

    dropped_sink: list[dict] | None = [] if args.dropped_output else None
    filtered, drops = filter_jobs(raw, filters, today, dropped_sink)
    deduped, dup_dropped = dedup(filtered)

    if args.dropped_output is not None and dropped_sink is not None:
        args.dropped_output.parent.mkdir(parents=True, exist_ok=True)
        args.dropped_output.write_text(json.dumps(dropped_sink, indent=2), encoding="utf-8")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(deduped, indent=2), encoding="utf-8")

    new_jobs: list[dict] | None = None
    new_output: Path | None = None
    if args.since is not None:
        previous = _load_stubs(args.since)
        new_jobs = find_new(deduped, previous)
        new_output = args.new_output or args.output.with_name(
            f"{args.output.stem}_new{args.output.suffix}")
        new_output.parent.mkdir(parents=True, exist_ok=True)
        new_output.write_text(json.dumps(new_jobs, indent=2), encoding="utf-8")

    print("combine_jobs — Step 2 summary")
    print("=" * 40)
    win = filters.get("max_age_days")
    print(f"  age window: {win if win is not None else 'none'} day(s)"
          + ("  (CLI override)" if args.max_age_days is not None else "  (from config)"))
    if args.tighten_age and config_max_age is not None and args.max_age_days is not None \
            and args.max_age_days < config_max_age:
        print(f"  ⚠ tightened from the configured {config_max_age}d — in-policy roles "
              f"are being discarded on purpose")
    for name, n in per_file:
        print(f"  {name}: {n} stub(s)")
    print(f"  merged: {len(raw)}")
    print(f"  dropped by filter — title:{drops['title']} location:{drops['location']} age:{drops['age']}")
    print(f"  Part II rescued from title block: {drops.get('rescued', 0)}")
    print(f"  dropped as duplicate link: {dup_dropped}")
    if args.dropped_output is not None:
        print(f"  dropped detail → {args.dropped_output} (audit for false drops)")
    print(f"  → {len(deduped)} unique job(s) written to {args.output}")

    if new_jobs is not None:
        print(f"  new since {args.since.name} → {len(new_jobs)} written to {new_output}")
        print_digest(new_jobs)

    return 0


if __name__ == "__main__":
    run(main)
