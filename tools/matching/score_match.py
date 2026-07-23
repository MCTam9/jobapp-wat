"""Phase 3 (deterministic): score each job against profile/master_profile.json.

Pure keyword overlap — transparent and reproducible. The numeric score is the
tool's job; the holistic fit DECISION (which to apply for, the commentary in
`notes`) is the agent's, in match_and_score. No LLM here.

Two modes, auto-detected per job:
  - pre-rank (title only): jobs are stubs → score from profile keywords hit in
    the TITLE. Cheap relevance ranking to pick a shortlist before fetching JDs.
  - full (has `description`): score from the whole JD, and (if `jd_keywords`
    present from extract_jd_keywords.py) compute gaps = JD asks the profile lacks.

Score (0-100), title-weighted because the title is the strongest role signal:
    raw   = 2 * (profile kw in title) + 1 * (profile kw in description-only)
    score = round(100 * min(1.0, raw / TARGET))           # TARGET below
A job with no description is capped by what the title alone can evidence.

    python tools/matching/score_match.py --input .tmp/jobs_raw.json \
        --profile profile/master_profile.json --output .tmp/prerank.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _jobio import load_jobs  # noqa: E402  (shared loud loader + title<->position)

_REPO_ROOT = Path(__file__).resolve().parents[2]

# Saturation points: how much evidence ≈ a perfect score. Title-only saturates
# fast (few keywords fit in a title); full JDs have room for more.
_TARGET_TITLE_ONLY = 6
_TARGET_WITH_JD = 24


def _load_jobs(path: Path) -> list[dict]:
    # Shared loud loader: accepts list / {'jobs':[...]} / a single bare job dict, and
    # mirrors title->position so a --url JD fetch scores instead of collapsing to 0.
    return load_jobs(path)


def score_job(job: dict, profile_kw: list[str]) -> dict:
    title = (job.get("position") or "").lower()
    desc = (job.get("description") or "")
    has_jd = bool(desc.strip())
    full = (title + " " + desc).lower()

    title_hits = [kw for kw in profile_kw if kw in title]
    all_hits = [kw for kw in profile_kw if kw in full]
    desc_only_hits = [kw for kw in all_hits if kw not in title_hits]

    raw = 2 * len(title_hits) + len(desc_only_hits)
    target = _TARGET_WITH_JD if has_jd else _TARGET_TITLE_ONLY
    score = round(100 * min(1.0, raw / target))

    # Gaps: salient JD terms the profile doesn't evidence (truthful gap surfacing).
    jd_keywords = job.get("jd_keywords", []) or []
    profile_blob = " ".join(profile_kw)
    gaps = [k for k in jd_keywords
            if not any(pk in k or k in pk for pk in profile_kw) and k not in profile_blob]

    return {
        "link": job.get("link", ""),
        "position": job.get("position", ""),
        "company": job.get("company", ""),
        "source": job.get("source", ""),
        "location": job.get("location", ""),
        "score": score,
        "matched_keywords": sorted(all_hits),
        "title_keywords": sorted(title_hits),
        "jd_keywords": jd_keywords,
        "gaps": gaps,
        "has_jd": has_jd,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Score jobs against the master profile.")
    ap.add_argument("--input", type=Path, required=True, help="jobs JSON (stubs or JD-enriched)")
    ap.add_argument("--profile", type=Path, default=_REPO_ROOT / "profile" / "master_profile.json")
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--top", type=int, help="keep only the top N by score")
    args = ap.parse_args()

    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    profile_kw = [k.lower() for k in profile.get("keywords", [])]
    if not profile_kw:
        print("ERROR: profile has no keywords — build it via build_master_profile first.",
              file=sys.stderr)
        return 1

    jobs = _load_jobs(args.input)
    scored = sorted((score_job(j, profile_kw) for j in jobs),
                    key=lambda r: r["score"], reverse=True)
    if args.top:
        scored = scored[: args.top]

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(scored, indent=2), encoding="utf-8")

    with_jd = sum(1 for r in scored if r["has_jd"])
    print(f"score_match: scored {len(jobs)} job(s) ({with_jd} with full JD) → {len(scored)} written")
    print(f"  score range: {scored[-1]['score']}–{scored[0]['score']}" if scored else "  (none)")
    print(f"  → {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
