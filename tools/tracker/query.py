"""Read the tracker: filter rows, or audit it for integrity violations.

Read-only. Every other tracker tool either mutates the sheet or needs a scraped
jobs file first, so the single most common intent, "what is actually in the
tracker?", had no entry point and got answered with hand-rolled inline Python
against tools/_sheets.py. That bypasses the WAT tool layer, and being piped via
stdin it also tripped the bare load_dotenv() cwd bug, so it silently found no
sheet id unless run from the repo root.

    python tools/tracker/query.py --status New --sector Tech
    python tools/tracker/query.py --company "Smith & Newton" --json
    python tools/tracker/query.py --missing sector,salary --columns company,position
    python tools/tracker/query.py --audit

--audit reports what no tool previously checked: rows whose CV/letter paths do
not resolve to a file, packages on disk with no tracker row (the reverse of the
"Tailor <-> Log" reciprocity invariant, which was only ever enforced in the
tailor->log direction), duplicate links, near-duplicate package directories, and
statuses outside the canonical set. Exit 1 when it finds anything.

Env: GOOGLE_APPLICATION_CREDENTIALS, JOB_TRACKER_SHEET_ID (or --sheet-id).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _cli import EXIT_NO, EXIT_OK, EXIT_USAGE, die, run  # noqa: E402
from _sheets import (resolve_sheet_id,  # noqa: E402
                     ARTIFACT_SHAPE, COLUMNS, DEFAULT_TAB, PACKAGE_STATES, artifact_package,
                     company_matches, get_sheets_service, looks_like_package,
                     read_existing_rows,
                     state_for_status)

_REPO = Path(__file__).resolve().parents[2]
_KEYS = [k for _, k in COLUMNS]

CANONICAL_STATUSES = {"New", "Interested", "Applied", "Interview", "Offer",
                      "Rejected", "Withdrawn", "Closed", "Ghosted"}


# ------------------------------------------------------------------ filtering
def filter_rows(rows: list[dict], *, company: str | None = None,
                status: str | None = None, sector: str | None = None,
                link: str | None = None, missing: list[str] | None = None,
                contains: str | None = None) -> list[dict]:
    """Pure: narrow the row list. Every filter is AND-ed."""
    out = rows
    if company:
        out = [r for r in out if company_matches(company, r.get("company"))]
    if status:
        wanted = {s.strip().lower() for s in status.split(",")}
        out = [r for r in out if (r.get("status") or "").strip().lower() in wanted]
    if sector:
        wanted = {s.strip().lower() for s in sector.split(",")}
        out = [r for r in out if (r.get("sector") or "").strip().lower() in wanted]
    if link:
        out = [r for r in out if link.strip() in (r.get("link") or "")]
    for key in (missing or []):
        out = [r for r in out if not str(r.get(key, "")).strip()]
    if contains:
        needle = contains.lower()
        out = [r for r in out if any(needle in str(v).lower() for v in r.values())]
    return out


def _pkg_key(s: str) -> str:
    """Lowercase alphanumerics only, so 'Spaceagency_StrategicDesigner' and the
    company 'Spaceagency' compare on the same footing."""
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _rows_named_like(package: str, rows: list[dict]) -> list[dict]:
    """Rows whose Company looks like the start of this package directory name.

    A CANDIDATE, never a claim: package names are written by hand and a short
    company name can prefix an unrelated directory. The audit says "looks like"
    and leaves the judgement to the reader.
    """
    key = _pkg_key(package)
    if not key:
        return []
    out = []
    for r in rows:
        company = _pkg_key(r.get("company"))
        if len(company) >= 3 and key.startswith(company):
            out.append(r)
    # Longest company name first: "BLP Digital AG" beats "BLP" for BLPDigital_*.
    return sorted(out, key=lambda r: -len(_pkg_key(r.get("company"))))


# --------------------------------------------------------------------- audit
def audit(rows: list[dict], packages: list[Path]) -> list[tuple[str, str]]:
    """Return [(category, message)] for every integrity violation found.

    Pure apart from the .is_file() checks, so it is unit-testable against
    fixture rows.
    """
    found: list[tuple[str, str]] = []

    def who(r):
        return f"row {r.get('_row')}: {r.get('company') or '?'} | {r.get('position') or '?'}"

    linked_dirs: set[str] = set()
    want_state: dict[str, tuple[str, str]] = {}   # package -> (wanted state, who)
    for r in rows:
        status = (r.get("status") or "").strip()
        if status and status not in CANONICAL_STATUSES:
            found.append(("status", f"{who(r)}: status {status!r} is not canonical"))
        for key in ("cv_version", "cover_letter"):
            val = str(r.get(key) or "").strip()
            if not val:
                continue
            parsed = artifact_package(val)      # THE one parser, shared with the walk
            if not parsed:
                found.append(("artifact-format",
                              f"{who(r)}: {key}={val!r} must be {ARTIFACT_SHAPE}"))
                continue
            if not (_REPO / val).is_file():
                found.append(("artifact-missing", f"{who(r)}: {key} does not exist: {val}"))
            linked_dirs.add(parsed[1])
            want_state[parsed[1]] = (
                state_for_status(status), who(r))
        tailored = r.get("cv_version") or r.get("cover_letter")
        if tailored and not str(r.get("match_score") or "").strip():
            found.append(("score", f"{who(r)}: tailored row has no match_score"))
        for key in ("sector", "salary"):
            if not str(r.get(key) or "").strip():
                found.append(("blank", f"{who(r)}: {key} is blank"))

    seen_link: dict[str, int] = {}
    for r in rows:
        lk = (r.get("link") or "").strip()
        if not lk:
            continue
        if lk in seen_link:
            found.append(("duplicate",
                          f"row {r['_row']} duplicates the link on row {seen_link[lk]}: {lk[:60]}"))
        seen_link[lk] = r["_row"]

    # Packages on disk with no row: the direction nothing ever checked.
    names = [p.name for p in packages]
    for p in packages:
        state = p.parent.name if p.parent.name in PACKAGE_STATES else None
        if state is None:
            # A package dir sitting directly under output/ is invisible to the
            # state-aware walk unless it is surfaced here. This is the failure
            # mode where an agent follows a stale doc and writes to the old flat
            # location: nothing else would complain.
            found.append(("stray-package",
                          f"output/{p.name}/ is not in "
                          f"{'/, '.join(PACKAGE_STATES)}/; "
                          f"run tools/tracker/sync_packages.py"))
            continue
        want = want_state.get(p.name)
        if want and want[0] != state:
            found.append(("misplaced-package",
                          f"output/{state}/{p.name}/ should be in {want[0]}/ "
                          f"({want[1]})"))
    # "no tracker row pointing at it" was read, correctly, as "this role is not
    # tracked", and it twice was. The row existed; its cv_version/cover_letter
    # cells were simply blank, which is a DIFFERENT and much smaller problem. Say
    # which, and name the row the directory looks like, so the reader does not
    # have to go and find it by hand.
    for name in sorted(set(names) - linked_dirs):
        candidates = _rows_named_like(name, rows)
        if candidates:
            where = "; ".join(f"{who(r)} ({r.get('status') or 'no status'})"
                              for r in candidates[:3])
            found.append(("orphan-package",
                          f"{name}/ is not carried by any row's cv_version or "
                          f"cover_letter cell. Looks like {where}. Fill that "
                          f"row's artifact cells, or remove the directory."))
        else:
            found.append(("orphan-package",
                          f"{name}/ has no tracker row pointing at it, and no "
                          f"row's company resembles the directory name"))

    # Near-duplicate package dirs for one role (SOM_Intermediate_Designer vs
    # SOM_IntermediateDesigner): one is stale and nothing flagged the pair.
    by_norm: dict[str, list[str]] = {}
    for name in names:
        by_norm.setdefault(re.sub(r"[^a-z0-9]", "", name.lower()), []).append(name)
    for norm, group in sorted(by_norm.items()):
        if len(group) > 1:
            found.append(("duplicate-package",
                          f"near-identical package dirs, one is probably stale: "
                          + ", ".join(sorted(group))))
    return found


def _packages() -> list[Path]:
    """Every package dir: output/<state>/<pkg>  # layout-exempt, plus any STRAY dir still sitting
    directly under output/.

    The strays matter. A one-level iterdir over the nested layout returns
    the state folders' names and, since the artifact cells parse to those same two
    names, the orphan and duplicate-package audits cancel out to nothing and
    report clean while every real package goes unchecked. Returning leaf dirs on
    both sides is what stops the two vocabularies degrading in lockstep.
    """
    out = _REPO / "output"
    if not out.is_dir():
        return []
    found: list[Path] = []
    for child in out.iterdir():
        if not child.is_dir() or child.name.startswith("."):
            continue
        if child.name in PACKAGE_STATES:
            found += [p for p in child.iterdir()
                      if p.is_dir() and not p.name.startswith(".")]
        elif looks_like_package(child):
            found.append(child)          # stray, reported by audit()
    return sorted(found)


# ---------------------------------------------------------------------- main
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--company")
    ap.add_argument("--status", help="comma-separated, e.g. 'New,Interested'")
    ap.add_argument("--sector", help="comma-separated sector codes, e.g. 'Tech,A'")
    ap.add_argument("--link", help="substring match on the link")
    ap.add_argument("--contains", help="substring match on any cell")
    ap.add_argument("--missing", default="",
                    help="comma-separated columns that must be BLANK, e.g. 'sector,salary'")
    ap.add_argument("--columns", default="company,position,status,sector,salary,match_score",
                    help="comma-separated columns to print")
    ap.add_argument("--audit", action="store_true",
                    help="report integrity violations instead of rows; exit 1 if any")
    ap.add_argument("--category", default="",
                    help="comma-separated audit categories to show, e.g. "
                         "'artifact-format,duplicate-package'. Default: all")
    ap.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    ap.add_argument("--output", type=Path, default=None, help="write the JSON here")
    ap.add_argument("--require-match", action="store_true",
                    help="exit 1 when the filter matches nothing (default: 0, a query "
                         "that matches nothing still ran correctly)")
    ap.add_argument("--sheet-id", default=None)
    ap.add_argument("--tab", default=DEFAULT_TAB)
    return ap


def main() -> int:
    args = build_parser().parse_args()
    args.sheet_id = resolve_sheet_id(args.sheet_id)

    cols = [c.strip() for c in args.columns.split(",") if c.strip()]
    for c in cols:
        if c not in _KEYS:
            die(f"unknown column {c!r}. Valid: {', '.join(_KEYS)}", EXIT_USAGE)
    missing = [c.strip() for c in args.missing.split(",") if c.strip()]
    for c in missing:
        if c not in _KEYS:
            die(f"unknown column {c!r} in --missing. Valid: {', '.join(_KEYS)}", EXIT_USAGE)

    rows = read_existing_rows(get_sheets_service(), args.sheet_id, args.tab)
    rows = [r for r in rows if any(str(v).strip() for k, v in r.items() if k != "_row")]

    if args.audit:
        issues = audit(rows, _packages())
        counts = {}
        for cat, _ in issues:
            counts[cat] = counts.get(cat, 0) + 1
        wanted = {c.strip() for c in args.category.split(",") if c.strip()}
        if wanted:
            unknown = wanted - set(counts) - {"blank", "score", "duplicate", "status",
                                              "artifact-format", "artifact-missing",
                                              "orphan-package", "duplicate-package",
                                              "misplaced-package", "stray-package"}
            if unknown:
                die(f"unknown audit category: {', '.join(sorted(unknown))}", EXIT_USAGE)
            issues = [(c, m) for c, m in issues if c in wanted]
        if args.json or args.output:
            payload = json.dumps([{"category": c, "detail": d} for c, d in issues], indent=2)
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(payload, encoding="utf-8")
            else:
                print(payload)
        else:
            by_cat: dict[str, list[str]] = {}
            for cat, msg in issues:
                by_cat.setdefault(cat, []).append(msg)
            for cat in sorted(by_cat):
                print(f"\n  {cat}  ({len(by_cat[cat])})")
                for msg in by_cat[cat]:
                    print(f"    {msg}")
            print(f"\n  {len(rows)} rows audited, {len(issues)} issue(s) shown.")
            if counts:
                print("  by category: " + ", ".join(
                    f"{c}={n}" for c, n in sorted(counts.items(), key=lambda kv: -kv[1])))
                print("  narrow with --category <name>[,<name>]")
        return EXIT_NO if issues else EXIT_OK

    hits = filter_rows(rows, company=args.company, status=args.status,
                       sector=args.sector, link=args.link, missing=missing,
                       contains=args.contains)

    if args.json or args.output:
        payload = json.dumps([{c: r.get(c, "") for c in cols} | {"_row": r["_row"]}
                              for r in hits], indent=2)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(payload, encoding="utf-8")
            print(f"  {len(hits)} row(s) -> {args.output}")
        else:
            print(payload)
    else:
        widths = {c: max(len(c), *(len(str(r.get(c, ""))[:34]) for r in hits)) if hits
                  else len(c) for c in cols}
        print(f"  {'row':>4}  " + "  ".join(c.ljust(widths[c]) for c in cols))
        for r in hits:
            print(f"  {r['_row']:>4}  " + "  ".join(
                str(r.get(c, ""))[:34].ljust(widths[c]) for c in cols))
        print(f"\n  {len(hits)} of {len(rows)} row(s).")

    if args.require_match and not hits:
        return EXIT_NO
    return EXIT_OK


if __name__ == "__main__":
    run(main)
