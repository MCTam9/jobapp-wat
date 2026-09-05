"""Assemble the cold-outreach target list, deduped against everything already done.

Three sources, because the best targets are already sitting in this repo unread:

  --from-config    config/outreach.yaml `firms:` — the hand-curated list.
  --from-letters   data/profile/Letters/ — 120+ tailored cover letters, each one a
                   firm already researched once, in a voice already calibrated to
                   it. Wasting that and starting the target list from a blank page
                   would be the expensive mistake here.
  --from-tracker   Tracker v2 rows sitting at New/Interested — firms logged as
                   worth approaching that never actually got approached.

THE DEDUP IS THE POINT. Emailing a firm that already rejected you, or that is
mid-process with you, is the one outcome that costs more than not writing at all.
Every candidate is bucketed against the tracker BEFORE it reaches the list:

  active      company has an Applied/Interview/Offer row     -> excluded
  closed      company has a Rejected/Withdrawn/Closed row    -> excluded
  targeted    already on the Outreach tab                    -> excluded
  warm        interviewed or replied before                  -> KEPT, flagged first
  new         not seen anywhere                              -> kept

    python tools/outreach/build_targets.py --from-config --from-letters --output .tmp/outreach_targets.json
    python tools/outreach/build_targets.py --from-tracker --sector A,Tech --json

Company matching is normalised (shared with cross_reference.py), so "Cross Works"
and "Crossworks" are one firm. Acronyms are still hard: RSHP will not match
Rogers Stirk Harbour, so spot-check the marquee names before a batch goes out.

Env: GOOGLE_APPLICATION_CREDENTIALS, JOB_TRACKER_SHEET_ID (or --sheet-id).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _cli import EXIT_OK, EXIT_USAGE, die, run  # noqa: E402
from _sheets import (DEFAULT_TAB, get_sheets_service,  # noqa: E402
                     read_existing_rows, resolve_sheet_id)
from _outreach import (DEFAULT_OUTREACH_TAB, load_config,  # noqa: E402
                       outreach_key, read_outreach_rows)

_REPO = Path(__file__).resolve().parents[2]
LETTERS_DIR = _REPO / "data" / "profile" / "Letters"
LETTER_RE = re.compile(r"^TAM[_ ]Cover[_ ]Letter[_ ](?P<company>.+)$", re.I)

# Tracker statuses that mean "do not cold-email this firm".
_ACTIVE = {"applied", "interview", "offer"}
_CLOSED = {"rejected", "withdrawn", "closed", "ghosted"}
# Tracker statuses that mean the firm is fair game and already vetted.
_OPEN = {"new", "interested", ""}


def company_from_letter(stem: str) -> str | None:
    """'Cover Letter_Fairhaven Studio' -> 'Fairhaven Studio'. None if not a letter.

    Files whose name starts with an underscore are logs and templates
    (_Follow Up.docx), not applications, and must not become targets.
    """
    if stem.startswith("_"):
        return None
    m = LETTER_RE.match(stem.strip())
    if not m:
        return None
    name = re.sub(r"\s*\((?:copy|final|v\d+)\)\s*$", "", m.group("company"), flags=re.I)
    name = re.sub(r"\s+-\s+.*$", "", name).strip()      # "Foo - Part II Role" -> "Foo"
    return name or None


def targets_from_letters(letters_dir: Path = LETTERS_DIR) -> list[dict]:
    if not letters_dir.is_dir():
        return []
    seen, out = set(), []
    for p in sorted(letters_dir.iterdir()):
        name = company_from_letter(p.stem if p.suffix else p.name)
        if not name:
            continue
        key = outreach_key(name)
        if key in seen:
            continue
        seen.add(key)
        out.append({"company": name, "source": "letters",
                    "notes": "Previously written to; tone already calibrated."})
    return out


def targets_from_config(config: dict) -> list[dict]:
    out = []
    for firm in (config.get("firms") or []):
        if not isinstance(firm, dict) or not str(firm.get("name") or "").strip():
            continue
        t = {"company": str(firm["name"]).strip(), "source": "config"}
        for key in ("website", "email", "contact", "sector", "notes"):
            if firm.get(key):
                t[key] = firm[key]
        if firm.get("warm"):
            t["_warm"] = True
        if firm.get("priority"):
            t["_priority"] = firm["priority"]
        out.append(t)
    return out


def targets_from_tracker(rows: list[dict], sectors: set[str] | None = None) -> list[dict]:
    """Firms logged as worth a look that never got an application."""
    out, seen = [], set()
    for r in rows:
        if (r.get("status") or "").strip().lower() not in _OPEN:
            continue
        sector = (r.get("sector") or "").strip()
        if sectors and sector.lower() not in sectors:
            continue
        name = (r.get("company") or "").strip()
        key = outreach_key(name)
        if not key or key in seen:
            continue
        seen.add(key)
        t = {"company": name, "source": "tracker", "sector": sector}
        if r.get("position"):
            t["notes"] = f"Tracker row: {r['position']} ({r.get('status') or 'New'})."
        out.append(t)
    return out


def bucket(targets: list[dict], tracker_rows: list[dict],
           outreach_rows: list[dict]) -> dict[str, list[dict]]:
    """Split candidates by what the tracker already knows. Pure, no network."""
    status_by_key: dict[str, set[str]] = {}
    for r in tracker_rows:
        key = outreach_key(r.get("company"))
        if key:
            status_by_key.setdefault(key, set()).add(
                (r.get("status") or "").strip().lower())
    targeted = {outreach_key(r.get("company")) for r in outreach_rows}

    out: dict[str, list[dict]] = {"warm": [], "new": [], "active": [],
                                  "closed": [], "targeted": []}
    seen: set[str] = set()
    for t in targets:
        key = outreach_key(t.get("company"))
        if not key or key in seen:
            continue
        seen.add(key)
        statuses = status_by_key.get(key, set())
        # Carry the tracker's verdict through, so the agent writing the email
        # knows they said no in March and can open accordingly. Re-approaching
        # someone as though you had never spoken is worse than not writing.
        t = {**t, "_tracker_status": sorted(statuses)} if statuses else t

        if key in targeted:
            out["targeted"].append(t)
        elif statuses & _ACTIVE and "interview" not in statuses:
            # Mid-process. A marketing email while they are reading your
            # application is noise at best.
            out["active"].append(t)
        elif "interview" in statuses:
            # Having interviewed is the single best reason to make contact, not a
            # reason to exclude. They have met them; the workflow writes it warm.
            out["warm"].append({**t, "_warm": True})
        elif t.get("_warm"):
            # An explicit `warm: true` in config BEATS a closed tracker row, and
            # this is the case the whole channel was built for. Crossworks reads
            # as "Closed" and Divercity as "Rejected", but those record a role
            # that ended, not a person who was turned down: Crossworks stalled on
            # project alignment and Divercity was the most positive conversation
            # of the search. Letting the tracker's verdict win here dropped both
            # of the highest-conversion contacts in the entire list, silently,
            # into a bucket nobody reads.
            out["warm"].append(t)
        elif statuses & _CLOSED:
            out["closed"].append(t)
        else:
            out["new"].append(t)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--from-config", action="store_true")
    ap.add_argument("--from-letters", action="store_true")
    ap.add_argument("--from-tracker", action="store_true")
    ap.add_argument("--sector", help="with --from-tracker: comma-separated codes, e.g. A,Tech")
    ap.add_argument("--config", type=Path, help="default: config/outreach.yaml")
    ap.add_argument("--output", type=Path, default=Path(".tmp/outreach_targets.json"))
    ap.add_argument("--limit", type=int)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--sheet-id", default=None,
                    help="tracker spreadsheet id (default: $JOB_TRACKER_SHEET_ID)")
    ap.add_argument("--tab", default=DEFAULT_TAB, help="the Tracker v2 tab to dedup against")
    ap.add_argument("--outreach-tab", default=DEFAULT_OUTREACH_TAB)
    args = ap.parse_args()

    if not (args.from_config or args.from_letters or args.from_tracker):
        die("pass at least one source: --from-config, --from-letters, --from-tracker",
            EXIT_USAGE)

    config = load_config(args.config)
    candidates: list[dict] = []
    if args.from_config:
        candidates += targets_from_config(config)
    if args.from_letters:
        candidates += targets_from_letters()

    args.sheet_id = resolve_sheet_id(args.sheet_id)
    svc = get_sheets_service()
    tracker_rows = read_existing_rows(svc, args.sheet_id, args.tab)
    outreach_rows = read_outreach_rows(svc, args.sheet_id, args.outreach_tab)

    if args.from_tracker:
        sectors = ({s.strip().lower() for s in args.sector.split(",")}
                   if args.sector else None)
        candidates += targets_from_tracker(tracker_rows, sectors)

    buckets = bucket(candidates, tracker_rows, outreach_rows)
    # Warm first, then by configured priority: the list is worked top-down, and
    # the highest-conversion contacts should not be at the bottom of it.
    keep = buckets["warm"] + sorted(
        buckets["new"], key=lambda t: (int(t.get("_priority") or 2), t["company"]))
    if args.limit:
        keep = keep[:args.limit]

    payload = [{k: v for k, v in t.items() if not k.startswith("_")} for t in keep]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    sidecar = args.output.with_suffix(".buckets.json")
    sidecar.write_text(json.dumps(
        {k: [t.get("company") for t in v] for k, v in buckets.items()}, indent=2),
        encoding="utf-8")

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"  {len(candidates)} candidate(s) from "
              f"{', '.join(s for s, on in (('config', args.from_config), ('letters', args.from_letters), ('tracker', args.from_tracker)) if on)}")
        print(f"    warm      {len(buckets['warm']):>4}  (met them already; write these first)")
        print(f"    new       {len(buckets['new']):>4}")
        print(f"    excluded: active {len(buckets['active'])}, "
              f"closed {len(buckets['closed'])}, already targeted {len(buckets['targeted'])}")
        for t in keep[:15]:
            flag = "warm" if t.get("_warm") else "    "
            print(f"    {flag}  {t['company']}")
        if len(keep) > 15:
            print(f"    ... and {len(keep) - 15} more")
    print(f"  wrote {len(payload)} target(s) -> {args.output}")
    print(f"  buckets -> {sidecar}")
    return EXIT_OK


if __name__ == "__main__":
    run(main)
