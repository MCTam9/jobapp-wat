"""Phase 3 (deterministic): score each job against profile/master_profile.json.

Pure keyword overlap — transparent and reproducible. The numeric score is the
tool's job; the holistic fit DECISION (which to apply for, the commentary in
`notes`) is the agent's, in match_and_score. No LLM here.

Matching (fixed 2026-07-29 — see the scoring notes in match_and_score.md):
  - Keywords match on WORD BOUNDARIES over a normalised string, so a short token
    like `ai` no longer matches inside "detail"/"email"/"chair", and punctuation/
    spacing variants align ("next.js" == "nextjs" == "next js", "full-stack" ==
    "full stack").
  - A small, high-precision SYNONYMS map lets JD surface forms count as evidence
    for a profile keyword the candidate genuinely has (e.g. bare "ai" / "artificial
    intelligence" evidence his "ai agents"; "reactjs" evidences "react"). Synonyms
    only ADD real coverage; they never invent a skill he lacks.

Two modes, auto-detected per job:
  - pre-rank (title only): stubs → score from profile keywords hit in the TITLE.
    Cheap relevance ranking to pick a shortlist before fetching JDs.
  - full (has `description`): score from profile keywords hit across the whole JD,
    with the matcher above. Because the title bonus is ADDITIVE (not a multiplier)
    and TARGET is calibrated for a full JD, a strong JD behind a generic title
    (e.g. "Product Engineer") is no longer structurally under-scored — desc hits
    alone reach a fair score.

Score (0-100), title-weighted because the title is the strongest role signal:
    raw   = 2*(profile kw in title) + 1*(profile kw in description-only)
    score = round(100 * min(1, raw / TARGET))       # TARGET_WITH_JD or _TITLE_ONLY

`gaps` = the JD's salient asks (`jd_keywords`) the profile does not evidence — a
truthful surface, never fabricated away. NOTE: YAKE emits noisy multi-word
fragments (proper nouns, sentence slices), so gaps are a rough signal for the agent,
not a clean requirement list; they are deliberately NOT folded into the score.

    python tools/matching/score_match.py --input .tmp/jobs_raw.json \
        --profile profile/master_profile.json --output .tmp/prerank.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _jobio import load_jobs  # noqa: E402  (shared loud loader + title<->position)

_REPO_ROOT = Path(__file__).resolve().parents[2]

# Saturation points: how much weighted evidence ≈ a perfect score. Title-only
# saturates fast (few keywords fit in a title). TARGET_WITH_JD lowered from the old
# 24 → 10 so a genuinely strong full-JD fit lands in a "clearly a contender" band
# instead of the teens (the old 24 made near-perfect fits read like rejects).
_TARGET_TITLE_ONLY = 6
_TARGET_WITH_JD = 10

# High-precision synonyms: JD surface forms that legitimately evidence a profile
# keyword the candidate HAS. Keys are exact profile keywords (lower-case); values
# are extra surface forms. Deliberately conservative — no "machine learning"/"ml"
# (he does LLM/agentic AI, not classic ML), nothing that would overclaim.
_SYNONYMS: dict[str, list[str]] = {
    "ai agents": ["ai", "artificial intelligence", "genai", "generative ai", "ai-powered", "ai powered"],
    "llm": ["llms", "large language model", "large language models"],
    "agentic": ["agentic ai", "ai agent"],
    "react": ["reactjs", "react.js"],
    "next.js": ["nextjs", "next js"],
    "real estate investment": ["real estate", "commercial real estate", "cre"],
    "property development": ["property developer", "real estate development"],
    "full-stack": ["full stack"],
    "retrieval-augmented generation (rag) / grounding agents on external data sources & databases": ["rag", "retrieval augmented generation"],
}

_NORM_RE = re.compile(r"[^a-z0-9+#]+")


def _norm(s: str) -> str:
    """Lower-case, collapse every run of non-[a-z0-9+#] to a single space."""
    return _NORM_RE.sub(" ", s.lower()).strip()


def _phrase_pattern(surface: str) -> str | None:
    """Bounded, spacing-tolerant regex for one normalised surface form."""
    toks = surface.split()
    if not toks:
        return None
    return r"(?<![a-z0-9])" + r"\s+".join(re.escape(t) for t in toks) + r"(?![a-z0-9])"


def build_matchers(profile_kw: list[str]) -> list[tuple[str, re.Pattern]]:
    """One compiled matcher per profile keyword, matching the keyword OR any of its
    synonyms as a whole bounded phrase."""
    matchers = []
    for kw in profile_kw:
        surfaces = {_norm(kw)} | {_norm(s) for s in _SYNONYMS.get(kw, [])}
        pats = [p for p in (_phrase_pattern(s) for s in surfaces) if p]
        if pats:
            matchers.append((kw, re.compile("|".join(pats))))
    return matchers


def _covers(text_norm: str, matchers: list[tuple[str, re.Pattern]]) -> bool:
    return any(rx.search(text_norm) for _, rx in matchers)


def score_job(job: dict, matchers: list[tuple[str, re.Pattern]]) -> dict:
    title_norm = _norm(job.get("position") or "")
    desc = job.get("description") or ""
    has_jd = bool(desc.strip())
    full_norm = _norm((job.get("position") or "") + " " + desc)

    title_hits = [kw for kw, rx in matchers if rx.search(title_norm)]
    all_hits = [kw for kw, rx in matchers if rx.search(full_norm)]
    desc_only_hits = [kw for kw in all_hits if kw not in title_hits]

    raw = 2 * len(title_hits) + len(desc_only_hits)
    target = _TARGET_WITH_JD if has_jd else _TARGET_TITLE_ONLY
    score = round(100 * min(1.0, raw / target))

    # Gaps: the JD's salient asks the profile doesn't evidence (boundary-matched, so
    # no spurious "covered" from a keyword buried inside an unrelated word).
    jd_keywords = job.get("jd_keywords", []) or []
    gaps = [k for k in jd_keywords if not _covers(_norm(k), matchers)]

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
    matchers = build_matchers(profile_kw)

    jobs = load_jobs(args.input)
    scored = sorted((score_job(j, matchers) for j in jobs),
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
