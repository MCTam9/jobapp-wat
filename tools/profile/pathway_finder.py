"""Profile → non-obvious career pathways.

Reads profile/master_profile.json, distils it into a deterministic *capability
brief* (the rare cross-domain combinations and an evidence index — done in code,
not by an LLM), then makes ONE structured Claude call to generate scored,
evidence-grounded career pathways Vincent likely HASN'T considered. Every
pathway is constrained by tools/_schemas/pathways.json so output is parseable.

This is the rare tool that legitimately needs an LLM: "suggest unthought-of
pathways" is generative reasoning, not keyword work. The split honours WAT — the
deterministic distillation/evidence-indexing is the tool's job; the creative leap
is the model's, fenced to the profile's evidence and forced through a schema.

Design choices:
  - Model: claude-opus-4-8 (adaptive thinking), via the official anthropic SDK.
  - The model is explicitly told to AVOID the tracks already in the profile
    (computational design, Part II architecture, property/dev analytics) — the
    point is lateral, adjacent, or emerging pathways — and to surface skill gaps
    honestly (learnable only, never un-attainable blockers).
  - --dry-run prints the deterministic brief + the exact prompt WITHOUT calling
    the API, so the whole non-LLM half is testable offline (no credits spent).

Usage:
    # offline — inspect what would be sent, no API call / no credits:
    python tools/profile/pathway_finder.py --dry-run

    # live — generate pathways (needs ANTHROPIC_API_KEY in .env):
    python tools/profile/pathway_finder.py --count 8 --output .tmp/pathways.json

    # steer toward a theme:
    python tools/profile/pathway_finder.py --focus "remote-first, climate tech"
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_PROFILE = _REPO_ROOT / "profile" / "master_profile.json"
_SCHEMA_PATH = _REPO_ROOT / "tools" / "_schemas" / "pathways.json"

sys.path.insert(0, str(_REPO_ROOT / "tools"))
from _cli import load_env  # noqa: E402

MODEL = "claude-opus-4-8"
MAX_TOKENS = 16000

# Tracks Vincent already actively pursues — the model must propose pathways
# ADJACENT to these, not restate them. Kept here (not in the prompt string) so
# it's easy to update as his search evolves. See memory: vincent-job-search.
KNOWN_TRACKS = [
    "computational design / design technology / computational designer",
    "RIBA Part II architectural assistant / architecture practice",
    "property & development analytics / real-estate investment / GDV-RLV appraisal",
    "generic data scientist / AI-ML engineer / Python developer at IT consultancies",
]


# ----------------------------------------------------------------------------
# Deterministic distillation (the tool's real work — no LLM here)
# ----------------------------------------------------------------------------
def build_capability_brief(profile: dict) -> dict:
    """Turn the raw profile into a compact, signal-dense brief for the model.

    Computes the things a flat profile dump doesn't make obvious: which skills
    are repeatedly evidenced across roles (load-bearing vs aspirational), and a
    map from each capability to where it actually shows up. This evidence index
    is what lets the model ground pathways instead of inventing them."""
    skills = profile.get("skills", {}) or {}
    all_skills = []
    for bucket in ("technical", "tools", "domain", "soft"):
        all_skills.extend(skills.get(bucket, []) or [])

    experience = profile.get("experience", []) or []
    projects = profile.get("projects", []) or []

    # How often each role-tagged skill recurs across the career — a rough proxy
    # for "demonstrated repeatedly" vs "listed once".
    role_skill_counts: Counter[str] = Counter()
    for entry in experience:
        for s in entry.get("skills", []) or []:
            role_skill_counts[s.lower()] += 1

    # Evidence index: capability -> the roles/projects that demonstrate it.
    evidence_index: dict[str, list[str]] = {}
    for entry in experience:
        label = f"{entry.get('title', '?')} @ {entry.get('company', '?')}"
        for s in entry.get("skills", []) or []:
            evidence_index.setdefault(s.lower(), []).append(label)
    for proj in projects:
        label = f"project: {proj.get('name', '?')}"
        for s in proj.get("skills", []) or []:
            evidence_index.setdefault(s.lower(), []).append(label)

    # The rare cross-domain combination is Vincent's real moat — name it explicitly
    # so the model reasons from the intersection, not from any single skill.
    cross_domain_signals = [
        "architect (RIBA Part II) who SHIPS production Python/LLM-agent systems",
        "runs a real commercial operation (Torq: budgets, supplier negotiation, delivery)",
        "fluent Mandarin + Cantonese + English + conversational French",
        "commercial property finance (GDV/RLV) layered on a design background",
        "sustainability / net-zero / material-ecology depth (timber, hempcrete, CEB)",
        "full UK driving licence + British & Portuguese citizenship (no sponsorship)",
    ]

    return {
        "headline": profile.get("headline", ""),
        "summary": profile.get("summary", ""),
        "location": profile.get("location", ""),
        "work_authorisation": profile.get("work_authorisation", ""),
        "skill_inventory": sorted(set(all_skills)),
        "most_evidenced_skills": [s for s, _ in role_skill_counts.most_common(12)],
        "cross_domain_signals": cross_domain_signals,
        "evidence_index": evidence_index,
        "experience": [
            {
                "title": e.get("title"),
                "company": e.get("company"),
                "bullets": e.get("bullets", []),
            }
            for e in experience
        ],
        "projects": [
            {"name": p.get("name"), "description": p.get("description")}
            for p in projects
        ],
        "certifications": profile.get("certifications", []),
        "languages": profile.get("languages", []),
        "education": profile.get("education", []),
    }


def build_prompt(brief: dict, *, count: int, focus: str | None) -> tuple[str, str]:
    """Return (system, user) prompt strings."""
    system = (
        "You are a sharp, honest career strategist for a London-based professional. "
        "Your job is to surface career pathways the person almost certainly has NOT "
        "considered — lateral moves, hybrid roles, adjacent industries, and emerging "
        "niches — that genuinely fit their demonstrated experience.\n\n"
        "Hard rules:\n"
        "1. GROUND every pathway in the evidence provided. Cite specific roles, "
        "projects, skills, or certs. Never invent experience he doesn't have.\n"
        "2. Be ADJACENT, not obvious. Do NOT propose any of the tracks he already "
        "pursues (listed below) — propose things off to the side of them. The whole "
        "point is 'unthought-of'.\n"
        "3. Surface skill gaps HONESTLY, but only realistically-learnable ones (with "
        "rough effort). Never list an un-attainable blocker as if it were a to-do.\n"
        "4. Favour pathways where his rare COMBINATION of strengths is a moat, not "
        "ones where he'd be an average applicant competing on a single skill.\n"
        "5. UK-relevant where possible; respect that he needs full-time roles and no "
        "visa sponsorship.\n"
        "6. Rank strongest-fit first. Be specific and concrete, never generic."
    )
    user = {
        "instruction": (
            f"Generate {count} non-obvious career pathways for this person, "
            "strongest fit first. Return ONLY the structured object."
        ),
        "tracks_he_ALREADY_pursues_do_not_repeat": KNOWN_TRACKS,
        "focus_steer": focus or "none — range widely",
        "capability_brief": brief,
    }
    return system, json.dumps(user, ensure_ascii=False, indent=2)


# ----------------------------------------------------------------------------
# LLM call (the generative half)
# ----------------------------------------------------------------------------
def _load_schema() -> dict:
    return json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))


def generate_pathways(system: str, user: str, *, model: str) -> dict:
    """One structured Claude call. Schema-constrained → parseable output."""
    try:
        import anthropic
    except ImportError:
        sys.exit(
            "error: the 'anthropic' SDK is not installed.\n"
            "       pip install anthropic   (and set ANTHROPIC_API_KEY in .env)"
        )

    load_env()  # repo convention: secrets live in .env, resolved from the repo root
    client = anthropic.Anthropic()  # resolves ANTHROPIC_API_KEY from env

    schema = _load_schema()
    # Stream (large structured output + thinking) and take the final message —
    # gives timeout protection without hand-handling events.
    with client.messages.stream(
        model=model,
        max_tokens=MAX_TOKENS,
        thinking={"type": "adaptive"},
        system=system,
        messages=[{"role": "user", "content": user}],
        output_config={"format": {"type": "json_schema", "schema": schema}},
    ) as stream:
        message = stream.get_final_message()

    if message.stop_reason == "refusal":
        sys.exit("error: request was declined by safety classifiers — nothing to show.")

    text = next((b.text for b in message.content if b.type == "text"), None)
    if not text:
        sys.exit("error: no text block in response; cannot parse pathways.")
    return json.loads(text)


# ----------------------------------------------------------------------------
# Presentation
# ----------------------------------------------------------------------------
def print_report(report: dict) -> None:
    pathways = report.get("pathways", [])
    print(f"\n=== {len(pathways)} non-obvious pathway(s) ===\n")
    for i, p in enumerate(pathways, 1):
        print(f"{i}. {p.get('title')}  [{p.get('category')}]  "
              f"(confidence {p.get('confidence')})")
        print(f"   why unobvious : {p.get('why_unobvious')}")
        print(f"   fit           : {p.get('fit_rationale')}")
        if p.get("evidence"):
            print(f"   evidence      : {', '.join(p['evidence'])}")
        if p.get("skill_gaps"):
            print(f"   gaps to close : {', '.join(p['skill_gaps'])}")
        if p.get("example_titles"):
            print(f"   search titles : {', '.join(p['example_titles'])}")
        if p.get("example_employers"):
            print(f"   who hires     : {', '.join(p['example_employers'])}")
        print(f"   salary signal : {p.get('salary_signal')}")
        if p.get("first_moves"):
            print("   first moves   :")
            for m in p["first_moves"]:
                print(f"       - {m}")
        print()
    if report.get("cross_cutting_note"):
        print(f"through-line: {report['cross_cutting_note']}\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--profile", type=Path, default=_DEFAULT_PROFILE,
                    help="path to master_profile.json")
    ap.add_argument("--count", type=int, default=8, help="how many pathways to generate")
    ap.add_argument("--focus", default=None,
                    help="optional theme to steer toward (e.g. 'climate tech, remote')")
    ap.add_argument("--model", default=MODEL, help="Claude model id")
    ap.add_argument("--output", type=Path, help="write the JSON report here")
    ap.add_argument("--dry-run", action="store_true",
                    help="build + print the deterministic brief and prompt; no API call")
    args = ap.parse_args()

    if not args.profile.exists():
        sys.exit(f"error: profile not found: {args.profile}")
    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    brief = build_capability_brief(profile)
    system, user = build_prompt(brief, count=args.count, focus=args.focus)

    if args.dry_run:
        print("=== SYSTEM PROMPT ===\n" + system)
        print("\n=== USER PROMPT (capability brief) ===\n" + user)
        print(f"\n[dry-run] would call {args.model} with the above; no API call made.")
        return 0

    report = generate_pathways(system, user, model=args.model)
    print_report(report)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False),
                               encoding="utf-8")
        print(f"saved → {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
