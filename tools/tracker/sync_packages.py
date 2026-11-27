"""Make output/ agree with the tracker: move packages into 1_pending/, 2_active/ or 3_closed/.

The tracker's Status column decides where a package lives; the filesystem is a
projection of it (see state_for_status in tools/_sheets.py). 1_pending/ holds roles
not yet sent, 2_active/ holds sent roles that are still live, 3_closed/ holds every
finished role. A person browses 1_pending/ and 2_active/; 3_closed/ is the archive.

    python tools/tracker/sync_packages.py                 # dry-run (the default)
    python tools/tracker/sync_packages.py --apply
    python tools/tracker/sync_packages.py --package Steer_GeospatialDataAnalytics

DRY-RUN IS THE DEFAULT and --apply is required to touch anything. Every other
tracker tool defaults to writing; this one does not, deliberately, because it is
the only tool that mutates ~100 filesystem objects per call and its value depends
on being run casually and often.

There is no separate migration script. Run against a flat output/, or the
retired sent/ folder (LEGACY_PACKAGE_STATES), this IS the migration: a one-shot
script is one nobody tests and nobody deletes.

Idempotent and resumable by construction. The plan is recomputed from (disk,
sheet) every run, so a half-finished run needs no journal: re-run it. Renames go
first because the directory layout is what the human looks at; the cell rewrites
follow in a single batchUpdate.

Blockers (exit 3, nothing moves):
    unlinked   no tracker row carries this package, so its status is unknown
    conflict   two rows claim one package at statuses wanting different states
    collision  the same package name exists in two state folders

Env: GOOGLE_APPLICATION_CREDENTIALS, JOB_TRACKER_SHEET_ID (or --sheet-id).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _cli import EXIT_NO, EXIT_OK, EXIT_REFUSED, die, run  # noqa: E402
from _sheets import (resolve_sheet_id,  # noqa: E402
                     COLUMNS, DEFAULT_TAB, LEGACY_PACKAGE_STATES, PACKAGE_STATES, PENDING,
                     _col_letter,
                     looks_like_package,
                     artifact_package, get_sheets_service, read_existing_rows,
                     state_for_status)

_REPO = Path(__file__).resolve().parents[2]
_OUT = _REPO / "output"
_COL = {key: i for i, (_, key) in enumerate(COLUMNS)}


def scan_packages(out: Path = _OUT) -> list[tuple[str | None, str]]:
    """[(state|None, package name)] for every package dir. None = stray at root."""
    if not out.is_dir():
        return []
    found: list[tuple[str | None, str]] = []
    for child in sorted(out.iterdir()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        if child.name in PACKAGE_STATES + LEGACY_PACKAGE_STATES:
            found += [(child.name, p.name) for p in sorted(child.iterdir())
                      if p.is_dir() and not p.name.startswith(".")]
        elif looks_like_package(child):
            found.append((None, child.name))
    return found


_LEGACY_RE = re.compile(r"^output/(?P<package>[^/]+)/[^/]+\.(pdf|docx)$")
_LEGACY_STATE_RE = re.compile(
    r"^output/(?P<state>" + "|".join(LEGACY_PACKAGE_STATES)
    + r")/(?P<package>[^/]+)/[^/]+\.(pdf|docx)$")


def read_artifact(value) -> tuple[str | None, str] | None:
    """(state|None, package) tolerating the pre-migration flat form.

    The migration cannot bootstrap from the strict parser alone: every cell still
    reads `output/<Package>/CV.pdf`, which CV_ARTIFACT_RE now correctly refuses,  # layout-exempt
    so no row would claim any package and everything would look unlinked.

    This tolerance lives HERE and nowhere else. The validators in _sheets.py,
    set_fields.py and sheets_upsert_job.py stay strict, so the legacy shape can be
    read for the purpose of migrating away from it but can never be written back.
    Once migrated, no cell matches this and the fallback is inert.
    """
    val = str(value or "").strip()
    parsed = artifact_package(val)
    if parsed:
        return parsed
    m = _LEGACY_STATE_RE.match(val)
    if m:
        return (m.group("state"), m.group("package"))
    m = _LEGACY_RE.match(val)
    return (None, m.group("package")) if m else None


def plan_moves(rows: list[dict], packages: list[tuple[str | None, str]],
               *, unlinked: str = "refuse") -> dict:
    """Pure. Decide where each package belongs and which cells need rewriting.

    Emits `moves` and `cells` INDEPENDENTLY from current state, so "folder already
    right, cell still wrong" is expressible. That is what makes a half-finished
    run converge on re-run rather than merely not crash.
    """
    # package -> [(wanted state, row, status)]
    claims: dict[str, list[tuple[str, dict, str]]] = {}
    for r in rows:
        status = str(r.get("status") or "").strip()
        for key in ("cv_version", "cover_letter"):
            parsed = read_artifact(r.get(key))
            if parsed:
                claims.setdefault(parsed[1], []).append(
                    (state_for_status(status), r, status))

    moves, cells, blockers = [], [], []
    seen: dict[str, str | None] = {}
    for state, name in packages:
        if name in seen:
            blockers.append(("collision",
                             f"{name} exists in both {seen[name]}/ and {state}/"))
            continue
        seen[name] = state

        want = {c[0] for c in claims.get(name, [])}
        if not want:
            if unlinked == "pending":
                want = {PENDING}
            else:
                blockers.append(("unlinked",
                                 f"{name}: no tracker row carries this package"))
                continue
        if len(want) > 1:
            rowlist = ", ".join(f"row {c[1].get('_row')} ({c[2] or 'blank'})"
                                for c in claims[name])
            blockers.append(("conflict",
                             f"{name}: {rowlist} want different states"))
            continue
        target = want.pop()
        if state != target:
            moves.append({"package": name, "from": state, "to": target})

    # Cell rewrites: any artifact cell whose state segment disagrees with where
    # the package will end up after the moves above.
    after = {name: state for state, name in packages}
    for m in moves:
        after[m["package"]] = m["to"]
    for r in rows:
        for key in ("cv_version", "cover_letter"):
            val = str(r.get(key) or "").strip()
            parsed = read_artifact(val)
            if not parsed:
                continue
            state, name = parsed
            want = after.get(name)
            if not want or want == state:
                continue
            old_prefix = f"output/{state}/" if state else "output/"
            cells.append({"row": r["_row"], "key": key, "old": val,
                          "new": val.replace(old_prefix, f"output/{want}/", 1)})
    return {"moves": moves, "cells": cells, "blockers": blockers}


def _print_plan(plan: dict, n_rows: int, n_pkgs: int) -> None:
    print(f"sync_packages — plan against the tracker "
          f"({n_rows} rows, {n_pkgs} packages on disk)\n")
    moves = plan["moves"]
    by_state = "   ".join(f"{s}/ {sum(1 for m in moves if m['to'] == s)}"
                           for s in PACKAGE_STATES)
    print(f"  MOVE  {len(moves)}    {by_state}")
    for m in moves[:14]:
        src = f"output/{m['from']}/" if m["from"] else "output/"
        print(f"    {src}{m['package']}  ->  {m['to']}/")
    if len(moves) > 14:
        print(f"    ... and {len(moves) - 14} more")
    print(f"\n  CELLS {len(plan['cells'])}   (one batchUpdate)")
    for c in plan["cells"][:6]:
        print(f"    row {c['row']:>4}  {c['key']}  {c['old']}  ->  {c['new']}")
    if len(plan["cells"]) > 6:
        print(f"    ... and {len(plan['cells']) - 6} more")
    if plan["blockers"]:
        print(f"\n  BLOCKERS {len(plan['blockers'])}   (nothing will move)")
        for kind, msg in plan["blockers"]:
            print(f"    {kind:10} {msg}")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true",
                    help="actually move directories and rewrite cells "
                         "(default is a dry run)")
    ap.add_argument("--dry-run", action="store_true",
                    help="explicit no-op form of the default, for symmetry with "
                         "the other tracker tools")
    ap.add_argument("--unlinked", choices=("refuse", "pending"), default="refuse",
                    help="a package no tracker row carries: refuse (default) or "
                         "place it in 1_pending/ for triage")
    ap.add_argument("--package", help="limit the plan to one package name")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--sheet-id", default=None)
    ap.add_argument("--tab", default=DEFAULT_TAB)
    return ap


def main() -> int:
    args = build_parser().parse_args()
    args.sheet_id = resolve_sheet_id(args.sheet_id)

    svc = get_sheets_service()
    rows = read_existing_rows(svc, args.sheet_id, args.tab)
    rows = [r for r in rows if any(str(v).strip() for k, v in r.items() if k != "_row")]
    packages = scan_packages()
    if args.package:
        packages = [p for p in packages if p[1] == args.package]
        if not packages:
            die(f"no package directory named {args.package!r}", EXIT_REFUSED)

    plan = plan_moves(rows, packages, unlinked=args.unlinked)

    if args.json:
        print(json.dumps(plan, indent=2))
    else:
        _print_plan(plan, len(rows), len(packages))

    # Under --json, stdout carries the plan and NOTHING else: a trailer appended
    # here made the output unparseable, which is the whole point of --json.
    say = (lambda m: print(m, file=sys.stderr)) if args.json else print

    if plan["blockers"]:
        say(f"\n  refusing: {len(plan['blockers'])} blocker(s). Resolve them, or "
            f"pass --unlinked pending.")
        return EXIT_REFUSED
    if not (plan["moves"] or plan["cells"]):
        say("\n  in sync: nothing to do.")
        return EXIT_OK
    if not args.apply:
        say("\n  dry-run: nothing moved. Re-run with --apply.")
        return EXIT_NO

    # Renames FIRST: atomic per directory, so dying mid-run leaves a partially
    # migrated tree that the next run simply finishes.
    for m in plan["moves"]:
        src = (_OUT / m["from"] / m["package"]) if m["from"] else (_OUT / m["package"])
        dst_dir = _OUT / m["to"]
        dst_dir.mkdir(parents=True, exist_ok=True)
        src.rename(dst_dir / m["package"])
    print(f"\n  moved {len(plan['moves'])} package(s)")
    # A retired state folder emptied by the moves above goes too, so the old
    # layout cannot linger as an empty directory that invites writes.
    for legacy in LEGACY_PACKAGE_STATES:
        d = _OUT / legacy
        if d.is_dir() and not any(p for p in d.iterdir() if p.name != ".DS_Store"):
            for junk in d.iterdir():
                junk.unlink()
            d.rmdir()
            print(f"  removed the empty retired folder output/{legacy}/")

    if plan["cells"]:
        data = [{"range": f"{args.tab}!{_col_letter(_COL[c['key']])}{c['row']}",
                 "values": [[c["new"]]]} for c in plan["cells"]]
        svc.spreadsheets().values().batchUpdate(
            spreadsheetId=args.sheet_id,
            body={"valueInputOption": "USER_ENTERED", "data": data}).execute()
        print(f"  rewrote {len(plan['cells'])} cell(s)")
    return EXIT_OK


if __name__ == "__main__":
    run(main)
