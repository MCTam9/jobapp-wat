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
    intelligence" evidence their "ai agents"; "reactjs" evidences "react"). Synonyms
    only ADD real coverage; they never invent a skill they lacks.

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
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _jobio import load_jobs  # noqa: E402  (shared loud loader + title<->position)

_REPO_ROOT = Path(__file__).resolve().parents[2]

# Saturation points: how much weighted evidence ≈ a perfect score. Title-only
# saturates fast (few keywords fit in a title).
_TARGET_TITLE_ONLY = 6
_TARGET_WITH_JD = 10

# --------------------------------------------------------------------------- #
# Density curve (2026-08-08). The full-JD score used `min(1, raw/TARGET)`, whose
# HARD CLIP was the real defect, not the value of TARGET:
#
#   measured over 137 real JDs (one day's scrape): TARGET=10 clipped 24% of roles
#   to exactly 100. A batch of "jobs similar to X" is homogeneous by construction,
#   so 26 roles tied at 100 and the number could not rank anything. Raising TARGET
#   only trades that for the OPPOSITE failure the 24 → 10 change fixed in July,
#   where strong fits scored in the teens and read like rejects.
#
# So: replace the clip with an asymptotic curve. score = 100·(1 − e^(−raw/K)).
# It approaches 100 without ever reaching it, so MORE evidence always scores
# higher and ties become impossible by construction. K=11 keeps the July
# calibration intuition intact — raw 10, "a solid fit", still lands ~60 — while
# spreading the top decile that used to be one flat line:
#
#   raw   4    6    8   10   12   15   17   19        (19 = the max observed)
#   old  40   60   80  100  100  100  100  100        <- everything ≥10 ties
#   new  30   42   52   60   66   75   79   82
#
# Re-measure K if the profile's keyword list grows a lot: more keywords means more
# hits per JD, which shifts the whole raw distribution up.
_DENSITY_K = 11.0

# High-precision synonyms: JD surface forms that legitimately evidence a profile
# keyword the candidate HAS. Keys are exact profile keywords (lower-case); values
# are extra surface forms. Deliberately conservative — no "machine learning"/"ml"
# (they does LLM/agentic AI, not classic ML), nothing that would overclaim.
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

# --------------------------------------------------------------------------- #
# Level extraction. Keyword density measures TOPIC overlap and is blind to LEVEL,
# which is the axis the user actually gets filtered on: a £120–150k "AI Product
# Engineer" matches their stack almost perfectly and is unreachable. Measured on the
# 2026-08-08 batch, the top-scoring band was ~40% roles demanding 4+ years.
#
# This is deterministic PARSING (regex over the JD), not judgment — which of these
# to apply for stays the agent's call in match_and_score. The components are all
# emitted separately so a number can always be traced back to its cause.

# "3+ years", "3-5 years", "minimum of 4 years" — but ONLY where the number is
# actually about the CANDIDATE's experience. A bare `\d+ years` match reads company
# copy as a hiring bar: Monzo's "our product offering has grown a lot in the last 10
# years" and "accounts for 16-17 year olds" both parsed as "requires 10 years", which
# demoted three real roles by up to 41 points for nothing. So the figure must be
# followed, within one clause, by an experience cue.
_YOE_CUE = r"(?=[^.\n]{0,60}?\b(?:experience|experienced|working|worked|commercial|" \
           r"industry|professional|background|track record|in a similar|building|" \
           r"developing|hands[- ]on)\b)"
# The figure is often SPELLED OUT, especially in architecture ads: TEO Architects
# (2026-08-11) asked for "a minimum of three years' post-Part 2 experience" and the
# digits-only pattern read no bar at all, so the role kept a +10 junior bonus for
# saying "Part 2" and scored 57 when its real bar is a year above their.
_YOE_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
              "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
              "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15}
_YOE_NUM = r"\d{1,2}|" + "|".join(_YOE_WORDS)
_YOE_RE = re.compile(
    r"(?:at least|minimum(?:\s+of)?|min\.?|over|more than)?\s*"
    rf"({_YOE_NUM})\s*\+?\s*(?:(?:-|–|to)\s*(?:{_YOE_NUM})\s*)?\s*years?[’'s]*\b"
    + _YOE_CUE, re.I)
# A years figure also turns up in FORWARD- and BACKWARD-looking company copy, where
# the experience cue is satisfied by an unrelated noun in the same clause: "over the
# next five years, the industry is set to grow 3x" reads as a five-year bar because
# "industry" is a cue word. That cost an AI Engineer role at a fund-technology
# startup 24 points on 2026-09-05 for a bar its JD never states. A figure introduced
# by next/last/past/coming/first measures a PERIOD, never a candidate, so strip those
# spans before looking for a bar.
_YOE_TEMPORAL = re.compile(
    rf"\b(?:next|last|past|coming|previous|first|recent)\s+(?:few\s+)?"
    rf"(?:{_YOE_NUM})\s*\+?\s*years?", re.I)


def _yoe_int(token: str) -> int | None:
    """A `_YOE_RE` capture ('3' or 'three') as an int, or None if out of range."""
    t = token.strip().lower()
    n = _YOE_WORDS.get(t, int(t) if t.isdigit() else 0)
    return n if 0 < n <= 15 else None

# Seniority in the TITLE is a hard signal about the role. In the BODY it is weak
# and often not about the candidate at all ("work alongside senior engineers",
# "report to the Principal", "present to senior stakeholders") — the phrases below
# are excluded outright, because that false positive is what made Bionic's
# "Junior Full Stack Software Engineer" read as senior on the first pass.
_SENIOR_TITLE_RE = re.compile(r"\b(senior|snr|staff|principal|lead|head of|director|vp)\b", re.I)
_SENIOR_BODY_RE = re.compile(r"\b(senior|staff|principal)\b", re.I)
_SENIOR_BODY_EXCLUDE = re.compile(
    r"(?:alongside|with|from|to|by|our|the|other|more|reporting to|guidance of|"
    r"team of|support(?:ed)? by|mentor(?:ed|ship)? (?:by|from))\s+\w{0,12}\s*"
    r"(senior|staff|principal)|(senior)\s+(?:stakeholder|leadership|management|"
    r"team|colleague|executive|engineer\w*\s+(?:will|who|to)\b)|"
    # A COUNT in front of the word is always other people being tallied, never the
    # vacancy: "backed by 60+ senior executives from the industry" is an investor
    # list in an About-us paragraph.
    r"\d+\s*\+?\s*(senior|staff|principal)", re.I)

# The role DECLARING itself senior in the body. Aggregator titles are truncated or
# rewritten — LinkedIn listed Geomiq's "Senior AI Automation Engineer" as plain "AI
# Automation Engineer", and Unitary's "Senior Software Engineer" as "Software
# Engineer" — so a title-only check under-reads seniority on exactly the roles most
# worth filtering out. A self-declaration in the body is as strong as a title.
_SENIOR_DECL_RE = re.compile(
    r"\b(?:as an?|we(?:'| a)re (?:looking for|hiring|seeking)|seeking|hiring)\s+"
    r"(?:an?\s+)?(?:experienced\s+)?(senior|staff|principal|lead)\b", re.I)

# Salary as a LEVEL signal. Some JDs carry no seniority word at all yet advertise a
# band that says it outright: Cuvva's "Full Stack Engineer" reads junior-neutral and
# pays £72,000–82,500. The user's band tops out around £50k, so a floor far above it
# means the role is pitched above them whatever it calls itself.
_SALARY_RE = re.compile(r"£\s?(\d{2,3})(?:,(\d{3})|\s?k\b)", re.I)


def _max_salary(text: str) -> int | None:
    """Largest plausible annual GBP figure in the JD, or None. Ignores anything
    under £20k (day rates, per-hour figures, bonuses quoted in hundreds)."""
    vals = []
    for whole, thousands in _SALARY_RE.findall(text or ""):
        v = int(whole) * 1000 + int(thousands or 0) if thousands else int(whole) * 1000
        if 20_000 <= v <= 500_000:
            vals.append(v)
    return max(vals) if vals else None


# Explicitly junior framing — the strongest positive signal available, because it
# says the employer expects to hire at their level.
_JUNIOR_RE = re.compile(
    r"\b(junior|graduate|entry[- ]level|trainee|apprentice|intern(?:ship)?|"
    r"part\s*(?:2|ii)|architectural assistant|early[- ]career|no experience required)\b", re.I)
# ...but "mentor junior engineers" describes the TEAM the candidate would lead, not
# the candidate. Both &Dine and Tecknuovo got the +10 junior credit from exactly
# that phrase on 2026-08-10, ranking two mid-level roles as junior — the mirror
# image of the "work alongside senior engineers" false positive above. Strip these
# uses before testing for junior framing.
_JUNIOR_EXCLUDE = re.compile(
    r"\b(?:mentor(?:ing)?|support(?:ing)?|coach(?:ing)?|guide?(?:ing)?|grow(?:ing)?|"
    r"develop(?:ing)?|manag(?:e|ing)|lead(?:ing)?|review(?:ing)?|help(?:ing)?|"
    r"train(?:ing)?|onboard(?:ing)?)\s+(?:\w+\s+){0,3}?(junior|graduate|"
    r"less experienced|early[- ]career)\b", re.I)


def extract_level(title: str, desc: str) -> dict:
    """Deterministic level signals from a JD. Returns min_years (int|None),
    senior_title/senior_body/junior (bool) and the level adjustment applied."""
    t, d = title or "", desc or ""
    d_years = _YOE_TEMPORAL.sub(" ", d)              # drop "the next five years" copy
    years = [n for n in (_yoe_int(m) for m in _YOE_RE.findall(d_years)) if n is not None]
    min_years = min(years) if years else None

    body = _SENIOR_BODY_EXCLUDE.sub(" ", d)          # drop the "work with senior…" uses
    # A body self-declaration counts as a title: same confidence, different place.
    senior_title = bool(_SENIOR_TITLE_RE.search(t)) or bool(_SENIOR_DECL_RE.search(body))
    senior_body = bool(_SENIOR_BODY_RE.search(body))
    d_junior = _JUNIOR_EXCLUDE.sub(" ", d)   # drop "mentor junior…" uses
    junior = bool(_JUNIOR_RE.search(t)) or bool(_JUNIOR_RE.search(d_junior))
    max_salary = _max_salary(d)

    adj = 0
    if min_years is not None:
        # Two years is the bar they clears (Torq, Aug 2024–). Every year beyond it is
        # a real filter, so charge for it — capped, so a "10+ years" ad is dismissed
        # but cannot drag a score below what the density earned by more than 24.
        adj -= min(24, 8 * max(0, min_years - 2))
    if senior_title:
        adj -= 15                                     # the role IS senior
    elif senior_body:
        adj -= 5                                      # weaker, body-only hint
    if junior:
        adj += 10
    if max_salary is not None:
        # Priced above their band => pitched above their level, whatever it is called.
        if max_salary >= 90_000:
            adj -= 20
        elif max_salary >= 70_000:
            adj -= 12
    return {"min_years": min_years, "senior_title": senior_title,
            "senior_body": senior_body, "junior": junior,
            "max_salary": max_salary, "level_adjust": adj}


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
    if has_jd:
        # Asymptotic: always discriminates, never ties at the ceiling.
        score = round(100 * (1 - math.exp(-raw / _DENSITY_K)))
    else:
        # Title-only stays a coarse CLIPPED pre-rank on purpose. It exists to pick
        # a shortlist cheaply, and a title carries too few keywords for a curve to
        # mean anything. Never compare a title-only score with a full-JD one.
        score = round(100 * min(1.0, raw / _TARGET_TITLE_ONLY))

    # Level is only knowable from a real JD; a stub has nothing to parse.
    level = extract_level(job.get("position") or "", desc) if has_jd else {
        "min_years": None, "senior_title": False, "senior_body": False,
        "junior": False, "max_salary": None, "level_adjust": 0}
    fit_score = max(0, min(100, score + level["level_adjust"])) if has_jd else score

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
        "fit_score": fit_score,
        "raw": raw,
        "matched_keywords": sorted(all_hits),
        "title_keywords": sorted(title_hits),
        "jd_keywords": jd_keywords,
        "gaps": gaps,
        "has_jd": has_jd,
        **level,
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
                    key=lambda r: (r["fit_score"], r["score"]), reverse=True)
    if args.top:
        scored = scored[: args.top]

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(scored, indent=2), encoding="utf-8")

    with_jd = sum(1 for r in scored if r["has_jd"])
    print(f"score_match: scored {len(jobs)} job(s) ({with_jd} with full JD) → {len(scored)} written")
    if scored:
        ties = max(sum(1 for r in scored if r["fit_score"] == v) for v in {r["fit_score"] for r in scored})
        print(f"  fit range: {scored[-1]['fit_score']}–{scored[0]['fit_score']}  "
              f"(density {min(r['score'] for r in scored)}–{max(r['score'] for r in scored)}); "
              f"largest tie: {ties}")
    else:
        print("  (none)")
    print(f"  → {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
