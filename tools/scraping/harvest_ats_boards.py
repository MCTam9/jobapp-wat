"""Mine ATS board slugs out of links the pipeline has ALREADY seen.

WHY (2026-09-12). The user found four roles by hand that the 2026-09-08 sweep
never saw: two at one Ashby board, one at another, one on LinkedIn. The dropped
audit held none of them, so they were not filtered out -- they never entered the
pipeline at all. Cause: `ats_search.py` is per-company for Ashby, Greenhouse,
Lever and SmartRecruiters (only Workable has a global search), so it can only
ever re-check slugs someone has typed into config/ats_boards.yaml by hand.

That config already states the intent: add slugs as you meet them, because it
turns a one-off find into a permanently monitored board. It was a manual step, so
it did not happen. Measured the day this tool was written: the
tracker carried 14 distinct Ashby boards and the config watched 3 of them. Both
Ashby boards behind today's missed roles were among the 11 unwatched.

So the slugs are not missing, they are UNHARVESTED. Every application link the
tracker holds is a company that uses that ATS, confirmed by the fact that he
applied through it.

    python tools/scraping/harvest_ats_boards.py                 # dry run
    python tools/scraping/harvest_ats_boards.py --apply
    python tools/scraping/harvest_ats_boards.py --input .tmp/jobs_raw.json

DRY RUN IS THE DEFAULT. Every candidate is PROBED against the live board API
before it is written, so a renamed or dead slug is reported and dropped rather
than accumulating in the config as permanent noise.

The config is edited as TEXT, not round-tripped through a YAML dumper. The file
is 90% comments recording why each board is watched, and safe_dump would silently
delete all of it.

Exit 0 clean / 1 when candidates were found in dry-run / 4 on env failure.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _cli import EXIT_ENV, EXIT_NO, EXIT_OK, die, run  # noqa: E402

_REPO = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = _REPO / "config" / "ats_boards.yaml"

# The slug is the path segment in a board URL. Anchored to the ATS's own host so
# a careers page that merely links to one cannot contribute a bogus slug.
SLUG_PATTERNS: dict[str, re.Pattern] = {
    "ashby": re.compile(r"jobs\.ashbyhq\.com/([^/?#\s]+)", re.I),
    "greenhouse": re.compile(r"(?:boards|job-boards)\.greenhouse\.io/([^/?#\s]+)", re.I),
    "lever": re.compile(r"jobs\.lever\.co/([^/?#\s]+)", re.I),
    "smartrecruiters": re.compile(r"jobs\.smartrecruiters\.com/([^/?#\s]+)", re.I),
    "gem": re.compile(r"jobs\.gem\.com/([^/?#\s]+)", re.I),
}

# Path segments that are part of the site, never a company. "embed" in
# particular appears in every embedded Greenhouse iframe URL.
NOT_A_SLUG = {"embed", "jobs", "job", "search", "api", "static", "assets",
              "boards", "companies", "www", "login", "applications"}


def slugs_from_text(text: str) -> dict[str, set[str]]:
    """platform -> {slug} for every board URL in `text`. Pure."""
    out: dict[str, set[str]] = {}
    for platform, pattern in SLUG_PATTERNS.items():
        for m in pattern.finditer(text or ""):
            slug = m.group(1).strip()
            if slug and slug.lower() not in NOT_A_SLUG:
                out.setdefault(platform, set()).add(slug)
    return out


def merge(into: dict[str, set[str]], more: dict[str, set[str]]) -> None:
    for platform, slugs in more.items():
        into.setdefault(platform, set()).update(slugs)


def configured(config_text: str) -> dict[str, set[str]]:
    """platform -> {slug already watched}, lowercased for comparison.

    Parsed with the YAML reader, because a slug can legitimately be quoted or
    carry a trailing comment, and a regex over the raw text gets both wrong.
    """
    import yaml
    data = yaml.safe_load(config_text) or {}
    boards = data.get("boards") or {}
    return {p: {str(s).strip().lower() for s in (boards.get(p) or [])}
            for p in SLUG_PATTERNS}


def insert_slugs(config_text: str, platform: str, slugs: list[str],
                 stamp: str) -> str:
    """Append `slugs` to the end of `platform`'s list, preserving every comment.

    Text editing, deliberately: the file is mostly prose explaining why each
    board is watched, and a YAML round-trip would drop all of it. The block runs
    from the `  <platform>:` line to the next line at the same or lower indent
    that is not blank and not a comment.
    """
    lines = config_text.splitlines(keepends=True)
    head = re.compile(rf"^(\s*){re.escape(platform)}:\s*$")
    start = next((i for i, ln in enumerate(lines) if head.match(ln)), None)
    if start is None:
        raise KeyError(f"no '{platform}:' key in the config")
    indent = len(head.match(lines[start]).group(1))
    end = len(lines)
    for i in range(start + 1, len(lines)):
        stripped = lines[i].strip()
        if not stripped or stripped.startswith("#"):
            continue
        if len(lines[i]) - len(lines[i].lstrip()) <= indent:
            end = i
            break
    # Back up over trailing blanks and standalone comments so the addition lands
    # inside the list rather than after the comment block introducing the NEXT
    # key. A comment indented DEEPER than a list item is a continuation of the
    # entry above it, not a standalone block: several entries here carry three
    # or four wrapped lines of justification, and stepping over those splits an
    # entry from its own reasoning and reattaches the text to whatever is
    # inserted. Caught on the first live run, which put eleven new slugs between
    # a board and the comment explaining why it is watched.
    item_col = indent + 2
    while end > start + 1:
        prev = lines[end - 1]
        if not prev.strip():
            end -= 1
            continue
        if prev.strip().startswith("#") and (len(prev) - len(prev.lstrip())) <= item_col:
            end -= 1
            continue
        break
    item_indent = " " * item_col
    block = [f"{item_indent}- {s}   # harvested from the tracker {stamp}\n"
             for s in slugs]
    return "".join(lines[:end] + block + lines[end:])


def _tracker_links() -> str:
    """Every link cell in the tracker, as one blob. Network + credentials."""
    sys.path.insert(0, str(_REPO / "tools"))
    from _sheets import (DEFAULT_TAB, get_sheets_service,  # noqa: PLC0415
                         read_existing_rows, resolve_sheet_id)
    import os
    service = get_sheets_service()
    rows = read_existing_rows(service, resolve_sheet_id(),
                              os.environ.get("JOB_TRACKER_TAB", DEFAULT_TAB))
    return "\n".join(str(r.get("link") or "") for r in rows)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--input", type=Path, action="append", default=[],
                    help="also scan a scraped-jobs JSON (repeatable)")
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    ap.add_argument("--apply", action="store_true",
                    help="write the confirmed slugs into the config")
    ap.add_argument("--dry-run", action="store_true", help="explicit no-op form")
    ap.add_argument("--no-probe", action="store_true",
                    help="skip the live board check (offline)")
    ap.add_argument("--skip-tracker", action="store_true",
                    help="scan only --input files")
    args = ap.parse_args()

    seen: dict[str, set[str]] = {}
    if not args.skip_tracker:
        try:
            merge(seen, slugs_from_text(_tracker_links()))
        except Exception as e:                      # noqa: BLE001
            die(f"cannot read the tracker: {e}", EXIT_ENV,
                fix="check GOOGLE_APPLICATION_CREDENTIALS, or pass --skip-tracker")
    for path in args.input:
        try:
            merge(seen, slugs_from_text(path.read_text(errors="ignore")))
        except OSError as e:
            print(f"  skip {path}: {e}")

    text = args.config.read_text()
    have = configured(text)
    candidates = {p: sorted(s for s in slugs if s.lower() not in have.get(p, set()))
                  for p, slugs in seen.items()}
    candidates = {p: s for p, s in candidates.items() if s}

    print(f"harvest_ats_boards — {sum(len(v) for v in seen.values())} slug(s) seen, "
          f"{sum(len(v) for v in candidates.values())} not yet watched")
    print("=" * 62)
    if not candidates:
        print("  nothing to add: every board in the links is already configured.")
        return EXIT_OK

    confirmed: dict[str, list[str]] = {}
    for platform, slugs in sorted(candidates.items()):
        for slug in slugs:
            if args.no_probe:
                confirmed.setdefault(platform, []).append(slug)
                print(f"  {platform:16s} {slug:24s} (unprobed)")
                continue
            from ats_search import fetch_board                  # noqa: PLC0415
            try:
                # Probing only asks whether the board resolves. On Gem a description
                # is one extra call per posting, so fetching them here would spend
                # dozens of requests per candidate to learn one boolean.
                jobs = fetch_board(platform, slug, with_jd=False)
            except Exception as e:                              # noqa: BLE001
                print(f"  {platform:16s} {slug:24s} DEAD ({type(e).__name__}), skipped")
                continue
            if jobs is None:
                print(f"  {platform:16s} {slug:24s} DEAD (no board), skipped")
                continue
            confirmed.setdefault(platform, []).append(slug)
            print(f"  {platform:16s} {slug:24s} live, {len(jobs)} posting(s)")

    total = sum(len(v) for v in confirmed.values())
    if not total:
        print("\n  no candidate resolved to a live board; nothing written.")
        return EXIT_OK
    if not args.apply:
        print(f"\n  dry-run: {total} board(s) would be added. Re-run with --apply.")
        return EXIT_NO

    stamp = date.today().isoformat()
    for platform, slugs in sorted(confirmed.items()):
        text = insert_slugs(text, platform, slugs, stamp)
    args.config.write_text(text)
    try:
        shown = args.config.relative_to(_REPO)
    except ValueError:
        shown = args.config          # --config can point outside the repo (tests do)
    print(f"\n  wrote {total} board(s) into {shown}")
    return EXIT_OK


if __name__ == "__main__":
    run(main)
