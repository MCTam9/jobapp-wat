"""Phase 3 (deterministic): pull salient keywords out of a job description with
YAKE, so score_match.py can measure what each JD actually asks for and surface
gaps against the profile.

Operates on a jobs JSON (list of stubs, or {"jobs":[...]}) where some entries
have a `description` (filled by job_scrape_listing.py). Writes the same jobs back
with a `jd_keywords` list added to each that has a description. No judgment — just
keyword extraction.

    python tools/matching/extract_jd_keywords.py --input .tmp/shortlist_jd.json \
        --output .tmp/shortlist_kw.json --top 20
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yake

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _jobio import load_jobs  # noqa: E402  (shared loud loader + title<->position)


def _load_jobs(path: Path) -> list[dict]:
    return load_jobs(path)


def extract_keywords(text: str, top: int) -> list[str]:
    """Top-N deduped 1-3 word keyphrases, lower-cased. Deterministic (YAKE has no
    randomness)."""
    if not text or not text.strip():
        return []
    kw = yake.KeywordExtractor(lan="en", n=3, top=top * 2, dedupLim=0.8)
    out, seen = [], set()
    for phrase, _score in kw.extract_keywords(text):
        p = re.sub(r"\s+", " ", phrase.strip().lower())
        if len(p) < 3 or p in seen:
            continue
        seen.add(p)
        out.append(p)
        if len(out) >= top:
            break
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract JD keywords (YAKE).")
    ap.add_argument("--input", type=Path, required=True, help="jobs JSON (with descriptions)")
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--top", type=int, default=20, help="keywords per JD")
    args = ap.parse_args()

    jobs = _load_jobs(args.input)
    enriched = 0
    for j in jobs:
        desc = j.get("description", "")
        if desc and desc.strip():
            j["jd_keywords"] = extract_keywords(desc, args.top)
            enriched += 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(jobs, indent=2), encoding="utf-8")
    print(f"extract_jd_keywords: {enriched}/{len(jobs)} job(s) had a JD → keywords added")
    print(f"  → {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
