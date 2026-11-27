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

Two dimensions sit on top of density, both deterministic regex parsing:
  - LEVEL (`level_adjust`): years bar, seniority, salary band.
  - ROLE PROFILE (`role_adjust`, 2026-09-05): which behavioural traits the advert
    asks for, and which the master profile evidences. Density is blind to what KIND
    OF PERSON a role wants, so an advert written in behaviour rather than
    technology scored 24 while a structurally identical one scored 63.
    `fit_score = score + level_adjust + role_adjust`, clamped 0-100.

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
from _cli import EXIT_NO, EXIT_OK  # noqa: E402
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
# "N OR MORE years" sits between the figure and the noun, so the pattern has to
# allow it there as well as after (2026-09-15). "Five or more years of experience
# in Marketing Operations" parsed as NO bar at all, and a role wanting five years
# in a profession the candidate has never worked in scored as though it were open
# to anyone. "5 years or more" already matched, because there the figure and the
# noun are adjacent; the two phrasings mean the same thing and must score alike.
_YOE_OR_MORE = r"(?:or\s+(?:more|above|over|greater)\s*)?"
_YOE_RE = re.compile(
    r"(?:at least|minimum(?:\s+of)?|min\.?|over|more than)?\s*"
    rf"({_YOE_NUM})\s*\+?\s*{_YOE_OR_MORE}"
    rf"(?:(?:-|–|to)\s*(?:{_YOE_NUM})\s*)?\s*years?[’'s]*\b"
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
#
# THE FLOOR IS THE SIGNAL, NOT THE CEILING (fixed 2026-09-05). This rule read the
# LARGEST figure, which is the wrong end of a band that spans levels: a Design
# Engineer advert covering Junior through Staff paid £56k-£149k and took the full
# -20 for its Staff ceiling, on a posting whose entry rung is comfortably in range.
# A ceiling says what the role could pay someone else; the floor says whether the
# employer is willing to hire at this candidate's level at all.
_SALARY_RE = re.compile(r"£\s?(\d{2,3})(?:,(\d{3})|\s?k\b)", re.I)


def _salary_band(text: str) -> tuple[int | None, int | None]:
    """(floor, ceiling) of the plausible annual GBP figures in the JD. Ignores
    anything under £20k (day rates, per-hour figures, equipment budgets quoted in
    hundreds) and anything over £500k."""
    vals = []
    for whole, thousands in _SALARY_RE.findall(text or ""):
        v = int(whole) * 1000 + int(thousands or 0) if thousands else int(whole) * 1000
        if 20_000 <= v <= 500_000:
            vals.append(v)
    return (min(vals), max(vals)) if vals else (None, None)


# A band whose ceiling is 2x its floor is not one salary, it is several stacked.
# Ashby publishes FOUR bands for one advert (L3 London £123-149k, L3 elsewhere
# £114-138k, L2 London £72-88k, L2 elsewhere £56-69k) and LinkedIn flattens them to
# "Compensation Range: £56K - £149K". The floor of that flattened range belongs to a
# DIFFERENT LEVEL IN A DIFFERENT PLACE from the ceiling, so neither end says
# anything about what this candidate would be offered: the London mid rung is
# £72-88k, £16k above the advertised "floor". Reading the ceiling over-penalised;
# reading the floor of a flattened range under-penalises. Refuse to score it instead
# of guessing, and let the agent read min_salary/max_salary and decide.
_SALARY_SPAN_RATIO = 2.0


def _salary_spans_levels(floor: int | None, ceiling: int | None) -> bool:
    """True when the advertised range is too wide to be one level's band."""
    if not floor or not ceiling:
        return False
    return ceiling / floor >= _SALARY_SPAN_RATIO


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


# An advert that enumerates a LADDER is describing its whole job family, not this
# vacancy: "We've posted levels from Junior to Staff", "This posting covers both Mid
# and Senior levels", "hiring across all levels". Reading those seniority words as a
# statement about the role charged one advert -5 for "Senior" and credited it +10 for
# "Junior" in the same breath, from two lines of the same list. Where a ladder is
# declared, BODY seniority and junior framing are both unknowable, so neither scores.
# A senior TITLE still counts, EXCEPT when the title is itself a ladder (added
# 2026-09-15). The rule above assumed a title is unambiguous about its own posting,
# and a London practice broke that assumption by advertising "Assistant architect,
# architect or senior architect" as one posting. The title scored -15 for "senior"
# and +10 for "assistant" out of the same six words, netting -5 on a vacancy whose
# entry rung is exactly the candidate's. Two rungs from different tiers, separated
# by a comma, slash or "or", is a job family and neither end of it is knowable.
_TITLE_RUNGS = (
    (r"\b(?:assistant|junior|jr\.?|graduate|trainee|entry[- ]level|"
     r"part\s*(?:2|ii)|apprentice)\b", "junior"),
    (r"\b(?:senior|snr\.?|staff|principal|lead)\b", "senior"),
)
_TITLE_SEPARATOR_RE = re.compile(r",|/|\bor\b", re.I)


def title_declares_a_ladder(title: str) -> bool:
    """True when a TITLE enumerates more than one seniority rung, e.g.
    'Assistant architect, architect or senior architect'. Conservative on purpose:
    it needs a separator AND rungs from two different tiers, so an ordinary
    'Senior Full Stack Engineer - Managed Services' is untouched."""
    t = title or ""
    if not _TITLE_SEPARATOR_RE.search(t):
        return False
    tiers = {tier for pat, tier in _TITLE_RUNGS if re.search(pat, t, re.I)}
    return len(tiers) >= 2


_LEVEL_LADDER_RE = re.compile(
    r"(?:posted|posting|hiring|roles?|levels?)[^.\n]{0,40}\b(?:from\s+)?(?:junior|entry)\b"
    r"[^.\n]{0,40}\b(?:to|through|and)\b[^.\n]{0,20}\b(?:senior|staff|principal|lead)\b"
    r"|covers? both [^.\n]{0,30}levels"
    r"|across all levels"
    r"|at (?:all|every) levels?"
    r"|apply to the one that (?:sets|matches)"
    r"|(?:both|either) (?:the )?\w+ and (?:senior|staff|principal) (?:consultant|engineer|designer|level)",
    re.I)
# A compensation table tagged by level is a ladder too, and it does not use any of
# the sentence forms above: "L3 (Senior): UK - London £123K - £149K / L2 (Mid): UK -
# London £72K - £88K". TWO OR MORE tags are required, because a single "L3 (Senior)"
# band is a genuine statement that this posting is senior.
_LEVEL_TAG_RE = re.compile(r"\bL\d\s*\((?:junior|mid|senior|staff|principal)\)", re.I)


def extract_level(title: str, desc: str) -> dict:
    """Deterministic level signals from a JD. Returns min_years (int|None),
    senior_title/senior_body/junior (bool) and the level adjustment applied."""
    t, d = title or "", desc or ""
    d_years = _YOE_TEMPORAL.sub(" ", d)              # drop "the next five years" copy
    years = [n for n in (_yoe_int(m) for m in _YOE_RE.findall(d_years)) if n is not None]
    min_years = min(years) if years else None

    body = _SENIOR_BODY_EXCLUDE.sub(" ", d)          # drop the "work with senior…" uses
    # A body self-declaration counts as a title: same confidence, different place.
    title_ladder = title_declares_a_ladder(t)
    # A ladder TITLE cannot speak for its own posting, so the title half of the
    # seniority read is discarded; a seniority claim declared in the BODY still counts.
    senior_title = (bool(_SENIOR_TITLE_RE.search(t)) and not title_ladder) \
        or bool(_SENIOR_DECL_RE.search(body))
    senior_body = bool(_SENIOR_BODY_RE.search(body))
    d_junior = _JUNIOR_EXCLUDE.sub(" ", d)   # drop "mentor junior…" uses
    junior = bool(_JUNIOR_RE.search(t)) or bool(_JUNIOR_RE.search(d_junior))
    ladder = (title_ladder or bool(_LEVEL_LADDER_RE.search(d))
              or len(_LEVEL_TAG_RE.findall(d)) >= 2)
    if ladder:
        # The words describe the family, not this vacancy. A senior TITLE survives,
        # unless the title is the ladder.
        senior_body = False
        junior = bool(_JUNIOR_RE.search(t)) and not title_ladder
    min_salary, max_salary = _salary_band(d)
    spans_levels = _salary_spans_levels(min_salary, max_salary)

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
    if min_salary is not None and not spans_levels:
        # Priced above their band => pitched above their level, whatever it is called.
        # Keyed on the FLOOR: a wide band's ceiling is somebody else's salary.
        if min_salary >= 90_000:
            adj -= 20
        elif min_salary >= 70_000:
            adj -= 12
    return {"min_years": min_years, "senior_title": senior_title,
            "senior_body": senior_body, "junior": junior,
            "min_salary": min_salary, "max_salary": max_salary,
            "salary_spans_levels": spans_levels,
            "level_ladder": ladder, "level_adjust": adj}


def _norm(s: str) -> str:
    """Lower-case, collapse every run of non-[a-z0-9+#] to a single space."""
    return _NORM_RE.sub(" ", s.lower()).strip()


def _phrase_pattern(surface: str) -> str | None:
    """Bounded, spacing-tolerant regex for one normalised surface form."""
    toks = surface.split()
    if not toks:
        return None
    return r"(?<![a-z0-9])" + r"\s+".join(re.escape(t) for t in toks) + r"(?![a-z0-9])"


# --------------------------------------------------------------------------- #
# Role profiling. Keyword density measures whether a JD TALKS ABOUT things the
# candidate knows. It is blind to what KIND OF PERSON the role wants, and a job
# advert written in behaviour rather than technology scores near zero however well
# it fits: a Forward Deployed Engineer role on 2026-09-05 named three technologies
# in 2,986 characters and scored 24, while a structurally identical role at another
# company scored 63 purely because its writer happened to list LLM vocabulary.
#
# So: extract the traits the JD ASKS FOR, and the traits the PROFILE EVIDENCES, and
# adjust on the overlap. Two properties make this worth having rather than a second
# way to say the same thing:
#
#   1. The taxonomy deliberately includes traits this profile does NOT evidence
#      (team leadership, operating at scale, research depth). A dimension the
#      candidate always scores 100% on is a constant, not a signal.
#   2. The adjustment is WEIGHTED BY HOW TECHNICALLY SPECIFIED THE JD IS. Where a
#      JD names a real stack, density is informative and traits are a modifier.
#      Where it names almost nothing, density is noise and traits carry the signal.
#
# Both sides are regex over text, so this stays deterministic parsing, not judgment.
_TRAITS: dict[str, tuple[str, str]] = {
    # trait: (what the JD asks for, what the profile must show to evidence it)
    "ownership": (
        r"end[- ]to[- ]end|single point of ownership|own(?:s|ing)? (?:the )?(?:problem|project|feature|outcome)"
        r"|from (?:idea|conception|first conversation|problem definition|initial idea) (?:through|to)"
        # AEC phrasing for the same thing (added 2026-09-05: architecture adverts
        # matched almost no traits, so they fell back to bare density).
        r"|concept to completion|ownership of (?:project|design|the work)|all project stages"
        r"|run(?:ning)? (?:the )?projects?|RIBA (?:work )?stages? \d",
        r"end[- ]to[- ]end|owning .{0,20}end to end",
    ),
    "customer_facing": (
        r"directly with (?:customers|clients|users)|embed with (?:a )?customer|talk to (?:users|customers)"
        r"|client sites?|customer feedback|engage directly with customers"
        r"|liaise with clients?|client relationships?|point of contact|client meetings?",
        r"client liaison|stakeholder management|supplier negotiation|client-facing",
    ),
    "ambiguity": (
        r"ambiguity|no one hands you a spec|without a pre[- ]?defined solution|define the problem yourself"
        r"|first principles|imperfect information"
        r"|work(?:ing)? independently|self[- ]starter|use (?:your|their) (?:own )?initiative|take initiative",
        r"working in ambiguity|problem framing",
    ),
    "ships_own_work": (
        r"side projects?|open[- ]source repo|for yourself and for your friends|on weekends"
        r"|personal projects|track record of shipping|ship(?:s|ping)? daily|projects .{0,20}with .{0,12}users",
        r"shipped|open[- ]source|side project|personal project",
    ),
    "founder": (
        r"technical founder|ex[- ]founders?|entrepreneurial|start(?:ed)? a company|high agency",
        r"\b(?:co[- ])?founder\b",
    ),
    "design_taste": (
        r"\btaste\b|visual taste|design system|UI/UX|user experience|\bcraft\b|information hierarchy"
        r"|eye for detail|design ability|presentation skills|drawing skills|design quality",
        r"product design|design system|computational design|architectural designer|RIBA|UI design",
    ),
    "translation": (
        r"non[- ]technical stakeholder|translat(?:e|ing) (?:complex |business )?(?:user needs|requirements)"
        r"|partner with product|explain(?:ing)? a technical decision|work as equals with product"
        r"|coordination meetings|coordinat(?:e|ing) with consultants|design team meetings|multidisciplinary",
        r"visual \+ verbal communication|multidisciplinary coordination|stakeholder management",
    ),
    # --- the three below are the discriminators: this profile evidences none of
    # them, so a role weighted towards them correctly scores lower. ---
    "team_leadership": (
        r"mentor(?:ing)? (?:junior|other|the |our )|line manage|manage a team|lead(?:ing)? a team"
        r"|people management|level up those around you|grow(?:ing)? the (?:engineering )?team"
        r"|guidance (?:and support )?to less experienced|less experienced (?:members|technicians|colleagues)",
        r"line manage|people management|managed a team of|mentored \d+",
    ),
    # NOTE the exclusions here. Bare "at scale" and "millions of users" are almost
    # always PRODUCT copy ("engage experts at scale", "millions of candidates per
    # week") rather than an operating burden placed on the hire, and matching them
    # made this trait fire on 11 of 19 adverts in the 2026-09-05 batch, dragging
    # coverage down everywhere for no information. Same failure as reading "60+
    # senior executives" as a seniority bar: a phrase about the PRODUCT is not a
    # requirement on the CANDIDATE.
    "scale_reliability": (
        r"on[- ]call|incident (?:response|management)|\bSLOs?\b|\bSLAs?\b|uptime|high[- ]traffic"
        r"|distributed systems|scalability|reliability engineering|load balanc|observability",
        r"on[- ]call|\bSLOs?\b|high[- ]traffic|distributed systems|load balanc",
    ),
    "research_depth": (
        r"publication|research paper|\bPhD\b|novel (?:model|architecture)|fine[- ]tun|train(?:ing)? models"
        r"|reinforcement learning|state[- ]of[- ]the[- ]art|benchmark(?:ing)? models",
        r"\bPhD\b|published (?:a )?paper|fine[- ]tuned|trained (?:a|our) model",
    ),
}
_TRAIT_JD = {k: re.compile(v[0], re.I) for k, v in _TRAITS.items()}
_TRAIT_PROFILE = {k: re.compile(v[1], re.I) for k, v in _TRAITS.items()}

# A candidate-independent vocabulary, used ONLY to ask "how technically specified is
# this advert?". It must not depend on the profile: the question is about the JD.
_TECH_VOCAB = re.compile(
    r"\b(?:python|typescript|javascript|java|golang|go|rust|ruby|c\+\+|c#|scala|kotlin|swift|php|"
    r"react|vue|angular|svelte|next\.js|node\.js|django|flask|fastapi|rails|spring|express|nest(?:js)?|"
    r"postgres(?:ql)?|mysql|mongodb|dynamodb|redis|elasticsearch|snowflake|databricks|bigquery|kafka|"
    r"aws|gcp|azure|lambda|kubernetes|docker|terraform|pulumi|helm|graphql|grpc|rest api|"
    r"pytorch|tensorflow|scikit[- ]learn|pandas|numpy|spark|airflow|dbt|langchain|llamaindex|"
    r"datadog|grafana|prometheus|sentry|jenkins|github actions|circleci|revit|rhino|grasshopper|"
    r"navisworks|autocad|bim|qgis|arcgis|blender|figma|tailwind|sql)\b", re.I)

# Below this many DISTINCT named technologies, the density score is measuring
# almost nothing and the trait dimension should carry the weight instead. Four is
# where the batch of 2026-09-05 separated behaviour-written adverts (0-3 names)
# from stack-written ones (5-38).
_LOW_SIGNAL_TECH = 4
_ROLE_W_NORMAL = 12      # a modifier when density already means something
_ROLE_W_LOW_SIGNAL = 30  # the main signal when the JD names no stack
_ROLE_NEUTRAL = 0.35     # coverage that neither helps nor hurts


def profile_traits(profile: dict) -> frozenset[str]:
    """Which traits the master profile actually evidences. Derived from the profile
    text, never asserted: a profile that stops evidencing a trait stops scoring it."""
    blob = json.dumps(profile, ensure_ascii=False).lower()
    return frozenset(t for t, rx in _TRAIT_PROFILE.items() if rx.search(blob))


def role_profile(title: str, desc: str, evidenced: frozenset[str]) -> dict:
    """Traits the advert asks for, how many the profile covers, and the resulting
    adjustment. `wanted` under 2 yields no adjustment: too little to judge on."""
    text = f"{title or ''}\n{desc or ''}"
    wanted = sorted(t for t, rx in _TRAIT_JD.items() if rx.search(text))
    tech_named = len({m.group(0).lower() for m in _TECH_VOCAB.finditer(text)})
    low_signal = tech_named < _LOW_SIGNAL_TECH
    covered = sorted(t for t in wanted if t in evidenced)
    if len(wanted) < 2:
        return {"traits_wanted": wanted, "traits_covered": covered,
                "role_coverage": None, "jd_tech_named": tech_named,
                "low_signal_jd": low_signal, "role_adjust": 0}
    coverage = len(covered) / len(wanted)
    w = _ROLE_W_LOW_SIGNAL if low_signal else _ROLE_W_NORMAL
    return {"traits_wanted": wanted, "traits_covered": covered,
            "role_coverage": round(coverage, 2), "jd_tech_named": tech_named,
            "low_signal_jd": low_signal,
            "role_adjust": round(w * (coverage - _ROLE_NEUTRAL))}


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


# ---------------------------------------------------------------- how it is built
# Added 2026-09-08. Density says the JD talks about the right subjects and level says
# the seniority fits. Neither says whether the job is BUILT the way this candidate
# builds, or whether the interview is a classic CS gauntlet he would not clear.
#
# One sweep made the case. The highest-density role in it (81) advertised its own
# process as "a whiteboard-style interview with one of our senior team members" plus
# a one-hour technical challenge with a staff engineer. A role fifteen points below
# it carried a section headed "Working with AI" asking for repository-level
# instructions, reusable skills, and tool use over MCP, which is a description of
# what the candidate had already built. Ranking on density alone put the wrong one
# first, and no amount of keyword tuning would have fixed it: both JDs use the same
# vocabulary. The difference is in how the work is done and how it is assessed.
_AI_NATIVE = {
    "ai_tooling": r"\bAI[- ]?(?:coding|assisted|native|augmented)\b|\bcoding agents?\b|"
                  r"\bclaude code\b|\bcursor\b|\bcopilot\b|AI tooling",
    "agentic": r"\bagentic\b|\bMCPs?\b|model context protocols?\b|\btool[- ]calling\b",
    "evaluation": r"\bevals\b|evaluation (?:framework|harness|suite)|known[- ]answer",
    "context_eng": r"context engineering|prompt engineering|repository[- ]level instruction"
                   r"|reusable skills",
}

# Guarded so a metaphor is not read as a format, which is the mistake a first pass
# made by hand: "you'll go from whiteboard to production" is ownership language and
# "we meet to whiteboard and plan" is collaboration, while "a whiteboard-style
# interview" is a format. Likewise "smart matching algorithms" is product copy and
# "solid understanding of data structures and algorithms" is a bar on the candidate.
# Weighted, not counted. A stated interview FORMAT is decisive; "distributed
# systems" in a responsibilities list is a hint. Counting them equally rated a role
# that advertises a whiteboard round the same as one that merely mentions latency.
_TRAD_SWE = {
    "whiteboard": r"whiteboard[- ]?(?:style )?(?:interview|round|session|exercise|test)",
    "live_coding": r"live[- ]cod\w+|pair[- ]programming (?:interview|round|exercise)"
                   r"|coding (?:interview|exercise|challenge|test|assessment)"
                   # "technical challenge" is marketing copy in a responsibilities
                   # list ("enjoys solving complex technical challenges") and a stage
                   # when it names a duration or an interviewer. Only the second is a
                   # signal, so the pattern requires that context.
                   r"|technical (?:challenge|interview|screen)[^.\n]{0,40}"
                   r"(?:\(\s*\d+\s*(?:hr|hour|min)|with (?:one of )?our)",
    "algorithms": r"(?:understanding|knowledge|grasp|strong|solid|foundation)[^.\n]{0,40}"
                  r"\b(?:algorithms?|data structures)\b"
                  r"|\bdata structures\b[^.\n]{0,25}algorithms"
                  r"|leetcode|big[- ]?o\b|computational complexity",
    # "computer science degree" only bites when the JD does NOT open the equivalent-
    # experience door. Every career-changer clears the second kind and none the first.
    "cs_gate": r"(?:degree|bsc|b\.sc|msc)[^.\n]{0,40}computer science"
               r"(?![^.\n]{0,90}or equivalent)",
    "systems": r"distributed systems|low[- ]latency|high[- ]throughput",
}
_AI_W, _AI_CAP = 5, 15
_TRAD_WEIGHTS = {"whiteboard": 12, "live_coding": 10, "algorithms": 10,
                 "cs_gate": 8, "systems": 4}
_TRAD_CAP = 24


def workflow_profile(desc: str) -> dict:
    """How the work is done, and what the interview will test.

    Positive and negative are counted separately and both surfaced, because a role
    can be genuinely both (an AI-native team that still runs a coding round), and
    collapsing them into one number would hide exactly that case.
    """
    ai = sorted(k for k, rx in _AI_NATIVE.items() if re.search(rx, desc, re.I))
    trad = sorted(k for k, rx in _TRAD_SWE.items() if re.search(rx, desc, re.I))
    penalty = min(_TRAD_CAP, sum(_TRAD_WEIGHTS[k] for k in trad))
    adjust = min(_AI_CAP, _AI_W * len(ai)) - penalty
    return {"ai_signals": ai, "trad_swe_signals": trad, "ai_adjust": adjust}


def score_job(job: dict, matchers: list[tuple[str, re.Pattern]],
              evidenced: frozenset[str] | None = None) -> dict:
    title_norm = _norm(job.get("position") or "")
    desc = job.get("description") or ""
    has_jd = bool(desc.strip())
    # A SNIPPET is the ~160 characters some boards print under a search result
    # (Indeed embeds one per card in its results JSON). It is evidence and it is
    # not a JD: it counts toward the pre-rank so a generic title is not scored on
    # its title alone, but `has_jd` stays False, so the row is still reported as
    # title-only, still refused by --require-jd, and still fetched.
    snippet = "" if has_jd else (job.get("snippet") or "")
    has_snippet = bool(snippet.strip())
    body = desc or snippet
    full_norm = _norm((job.get("position") or "") + " " + body)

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
        "junior": False, "min_salary": None, "max_salary": None,
        "salary_spans_levels": False, "level_ladder": False, "level_adjust": 0}

    # Role profiling needs both a JD to read and a profile to compare against.
    # `evidenced=None` (the default) opts out entirely, so a caller holding only
    # matchers scores exactly as it did before this dimension existed.
    if has_jd and evidenced is not None:
        role = role_profile(job.get("position") or "", desc, evidenced)
    else:
        role = {"traits_wanted": [], "traits_covered": [], "role_coverage": None,
                "jd_tech_named": 0, "low_signal_jd": False, "role_adjust": 0}

    work = workflow_profile(desc) if has_jd else {
        "ai_signals": [], "trad_swe_signals": [], "ai_adjust": 0}

    fit_score = (max(0, min(100, score + level["level_adjust"] + role["role_adjust"]
                            + work["ai_adjust"]))
                 if has_jd else score)

    # Gaps: the JD's salient asks the profile doesn't evidence (boundary-matched, so
    # no spurious "covered" from a keyword buried inside an unrelated word).
    jd_keywords = job.get("jd_keywords", []) or []
    gaps = [k for k in jd_keywords if not _covers(_norm(k), matchers)]

    # Underscore-prefixed keys are pipeline metadata, not scoring inputs, and they
    # are carried through verbatim. score_match rebuilds each row from scratch, so
    # anything not named here is silently dropped: that is how cross_reference's
    # `_tracker` history (this company already rejected him) stopped reaching the
    # shortlist even after cross_reference was fixed to emit it.
    carried = {k: v for k, v in job.items() if k.startswith("_")}
    return {
        **carried,
        "link": job.get("link", ""),
        "position": job.get("position", ""),
        "company": job.get("company", ""),
        "source": job.get("source", ""),
        "location": job.get("location", ""),
        # `posted` and `salary` were dropped here until 2026-09-15, the same way
        # `_tracker` was. Freshness is the reason a sweep is run at all, and a
        # scored shortlist with no dates on it cannot tell a role posted yesterday
        # from one that has sat on an ATS board for four months. Both are facts the
        # board reported, not scoring inputs, so they travel unchanged.
        "posted": job.get("posted", ""),
        "salary": job.get("salary", ""),
        "score": score,
        "fit_score": fit_score,
        "raw": raw,
        "matched_keywords": sorted(all_hits),
        "title_keywords": sorted(title_hits),
        "jd_keywords": jd_keywords,
        "gaps": gaps,
        "has_jd": has_jd,
        "has_snippet": has_snippet,
        **level,
        **role,
        **work,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Score jobs against the master profile.")
    ap.add_argument("--input", type=Path, required=True, help="jobs JSON (stubs or JD-enriched)")
    ap.add_argument("--profile", type=Path, default=_REPO_ROOT / "profile" / "master_profile.json")
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--top", type=int, help="keep only the top N by score")
    ap.add_argument("--require-jd", action="store_true",
                    help="exit 1 if any scored row has no JD behind it. Use at the "
                         "FINAL scoring step: a title-only score is a guess off a "
                         "title, and once it is in the same table as a real one "
                         "nobody can tell them apart")
    args = ap.parse_args()

    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    profile_kw = [k.lower() for k in profile.get("keywords", [])]
    if not profile_kw:
        print("ERROR: profile has no keywords — build it via build_master_profile first.",
              file=sys.stderr)
        return 1
    matchers = build_matchers(profile_kw)
    evidenced = profile_traits(profile)

    jobs = load_jobs(args.input)
    scored = sorted((score_job(j, matchers, evidenced) for j in jobs),
                    key=lambda r: (r["fit_score"], r["score"]), reverse=True)
    if args.top:
        # A --top cut that lands INSIDE a tie is arbitrary, and on a title-only
        # pre-rank (four possible values) it almost always does: on 2026-09-15 the
        # top-15 boundary fell inside a 21-way tie at 33, so eight roles were
        # excluded by input order and nothing said so. Say so.
        cut, kept = scored[args.top:], scored[: args.top]
        if cut and kept and kept[-1]["fit_score"] == cut[0]["fit_score"]:
            v = kept[-1]["fit_score"]
            tied = sum(1 for r in scored if r["fit_score"] == v)
            in_cut = sum(1 for r in kept if r["fit_score"] == v)
            print(f"  ⚠ the --top {args.top} cut falls INSIDE a tie of {tied} at "
                  f"fit {v}: {in_cut} kept by input order, "
                  f"{tied - in_cut} dropped for no reason the score can defend.")
        scored = kept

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

    # Coverage, always printed. A fit_score with no JD behind it is a guess off a
    # title, and the two are indistinguishable once they are in the same table.
    stubs = [r for r in scored if not r["has_jd"]]
    if stubs:
        unfetched = sum(1 for r in stubs if r.get("_jd_unfetched"))
        blocked = sum(1 for r in stubs if r.get("_jd_blocked"))
        print(f"  coverage: {with_jd} of {len(scored)} carry a JD; {len(stubs)} are "
              f"TITLE-ONLY ({blocked} blocked, {unfetched} past a fetch cap). "
              f"Their scores are not comparable with the rest.")
    print(f"  → {args.output}")

    if args.require_jd and stubs:
        print(f"\n  REFUSING: --require-jd, and {len(stubs)} row(s) have no JD:",
              file=sys.stderr)
        for r in stubs[:25]:
            print(f"    {r.get('company','?')[:24]:26}{r.get('position','?')[:52]}",
                  file=sys.stderr)
        if len(stubs) > 25:
            print(f"    … and {len(stubs) - 25} more", file=sys.stderr)
        print("  Fetch them with job_scrape_listing.py --input, or score without "
              "--require-jd and label the output a pre-rank.", file=sys.stderr)
        return EXIT_NO
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
