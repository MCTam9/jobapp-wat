"""Match a job description's requirements against the user's project index.

    python tools/matching/match_stories.py --package output/2_active/Acme_AIEngineer
    python tools/matching/match_stories.py --jd JD.md --top 3 --output .tmp/match.md

WHY THIS EXISTS (2026-11-18). Interview prep picked its three stories from memory
of what had worked last time. For a design-to-CAD AI role it chose a database
permissions demo over a project whose whole point is encoding hard constraints as
checks that refuse to ship, and it left the role's FIRST requirement (polished,
user-facing applications) answered by no story at all. The user caught it by asking
"are those the best examples in my portfolio". The fix is not a better memory, it is
an index of what each project actually solved, matched mechanically against the
advert every time, so the choice starts from coverage, not recall.

WHAT IT DOES. `profile/project_index.json` holds a tag vocabulary (tag -> regexes)
and, per project, the problems it solved, each tagged, plus a retell sentence and a
truth ceiling. This tool tags every requirement line of the JD with the same
vocabulary, then greedily picks the N projects that cover the most requirement
weight (lines under a "useful / nice to have / bonus" heading count half). It
reports the pick, which requirement each story answers, the requirements no project
covers (gaps: never claim them), and the requirement lines no tag recognised
(vocabulary gaps: extend the index).

It RECOMMENDS. The agent still reads the JD and decides; a story the matcher ranks
fourth can be the right one for a particular interviewer. What it removes is the
silent case where the best project is never considered.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _cli import EXIT_OK, REPO_ROOT, die, read_json, run  # noqa: E402

DEFAULT_INDEX = REPO_ROOT / "profile" / "project_index.json"
JD_FILENAME = "JD.md"
OUT_FILENAME = "StoryMatch.md"

# Section headings decide what a line is worth. A short line matching one of these
# switches the weight for everything after it, and is not itself a requirement.
# CONTEXT (company blurb, benefits, logistics) is worth nothing: matching a story to
# "we raised a seed round" is how a broad project outranks the right one.
_CONTEXT_HEAD = re.compile(r"^about\b(?!\s+(the\s+)?(role|you|job|position))|\b(who we are|why now|"
                           r"what we offer|benefits|logistics|compensation|our interview|"
                           r"equal opportunit|how to apply|interested\?)", re.I)
_SOFT_HEAD = re.compile(r"\b(useful|nice to have|bonus|a plus|desirable|stand out|"
                        r"preferred|would be great)\b", re.I)
_HARD_HEAD = re.compile(r"\b(what we need|requirements?|must have|essential|you have|"
                        r"what you.ll do|responsibilit|the role|looking for|great fit|"
                        r"what matters|who are we looking for)\b", re.I)
# Before any heading: a line is probably the role summary, worth half.
_DEFAULT_WEIGHT = 0.5


def jd_body(text: str) -> str:
    """Drop save_jd.py's provenance header (same contract as lint_application.jd_body)."""
    head, sep, body = text.partition("\n---\n")
    if sep and head.lstrip().startswith("# ") and "**Captured:**" in head:
        return body
    return text


def compile_vocab(vocab: dict[str, list[str]]) -> dict[str, list[re.Pattern]]:
    out = {}
    for tag, pats in vocab.items():
        try:
            out[tag] = [re.compile(p, re.I) for p in pats]
        except re.error as e:
            die(f"index vocabulary tag {tag!r} has a bad regex: {e}")
    return out


def tag_text(text: str, vocab: dict[str, list[re.Pattern]]) -> set[str]:
    return {tag for tag, pats in vocab.items() if any(p.search(text) for p in pats)}


def requirement_lines(jd_text: str) -> list[tuple[str, float]]:
    """(line, weight) for every line that reads like a requirement.

    Weight follows the last heading seen: 1.0 under a requirements heading, 0.5 under
    a nice-to-have heading or before any heading, 0 under company context (dropped).
    """
    out, weight = [], _DEFAULT_WEIGHT
    for raw in jd_body(jd_text).splitlines():
        line = raw.strip(" -*•\t#")
        if not line:
            continue
        if len(line) < 45:
            if _CONTEXT_HEAD.search(line):
                weight = 0.0
            elif _SOFT_HEAD.search(line):
                weight = 0.5
            elif _HARD_HEAD.search(line):
                weight = 1.0
            continue
        if len(line) > 400 or weight == 0.0:
            continue
        out.append((line, weight))
    return out


def project_tags(project: dict) -> set[str]:
    return {t for p in project.get("problems", []) for t in p.get("tags", [])}


def match(jd_text: str, index: dict, top: int = 3) -> dict:
    vocab = compile_vocab(index.get("vocabulary", {}))
    projects = index.get("projects", [])
    if not vocab or not projects:
        die("project index has no vocabulary or no projects", fix="see profile/project_index.sample.json")
    reqs = []
    for line, w in requirement_lines(jd_text):
        reqs.append({"line": line, "weight": w, "tags": tag_text(line, vocab)})

    def credit(proj: dict, req: dict) -> float:
        """Share of the requirement's tags this project evidences (0..1).

        A fraction, not a yes/no: a requirement tagged {cad_geometry, frontend_ui,
        agents_tools} is answered better by a project hitting all three than by one
        that shares a single generic tag, which is what made broad projects win."""
        if not req["tags"]:
            return 0.0
        return len(project_tags(proj) & req["tags"]) / len(req["tags"])

    scored = []
    for proj in projects:
        scored.append((round(sum(r["weight"] * credit(proj, r) for r in reqs), 2),
                       proj["name"], proj))
    # Ties go to the project with more evidenced problems: two projects with the
    # same tags (a placement and the tool that grew out of it) should surface the
    # one with more to say.
    scored.sort(key=lambda s: (-s[0], -len(s[2].get("problems", [])), s[1]))

    # Greedy cover on the RESIDUAL: each pick earns only what the earlier picks left
    # unanswered, so the stories are complementary, never three versions of one.
    chosen, best_so_far = [], [0.0] * len(reqs)
    pool = [s[2] for s in scored]
    for _ in range(min(top, len(pool))):
        best, gain = None, 0.0
        for proj in pool:
            g = sum(r["weight"] * max(0.0, credit(proj, r) - best_so_far[i])
                    for i, r in enumerate(reqs))
            if g > gain + 1e-9:
                best, gain = proj, g
        if best is None:
            # One broad project can answer every tagged requirement on its own, and
            # stopping there left a prep with a single story (2026-11-19). The slots
            # still need filling: take the next-highest scorer, which adds depth on the
            # same requirements, and report its residual gain as 0.
            best = pool[0]
        chosen.append((best, round(gain, 2)))
        best_so_far = [max(b, credit(best, r)) for b, r in zip(best_so_far, reqs)]
        pool.remove(best)

    def covers(proj: dict, req: dict) -> bool:
        return credit(proj, req) > 0

    # Two different things, and the report used to call both "gaps: never claim
    # these". A requirement the three picks miss but another project answers is a
    # story-choice decision; only one NO project answers is a gap. Conflating them
    # told a prep (2026-11-27) that a built RAG pipeline was a gap.
    covered = {i for i, b in enumerate(best_so_far) if b > 0}
    missed = [(r, [p["name"] for p in projects if covers(p, r)])
              for i, r in enumerate(reqs) if i not in covered and r["tags"]]
    return {
        "requirements": reqs,
        "ranking": [(w, n) for w, n, _ in scored],
        "chosen": chosen,
        "uncovered": [r for r, who in missed if not who],
        "unpicked": [(r, who) for r, who in missed if who],
        "untagged": [r for r in reqs if not r["tags"]],
    }


def render(result: dict, top: int) -> str:
    reqs = result["requirements"]
    lines = ["# Story match", "",
             "Generated by tools/matching/match_stories.py from JD.md and "
             "profile/project_index.json. A recommendation: read the JD and decide.", "",
             f"## Recommended {top}, picked for complementary coverage", ""]
    for n, (proj, gain) in enumerate(result["chosen"], 1):
        lines.append(f"### {n}. {proj['name']} (adds {gain:g} requirement weight)")
        if proj.get("retell"):
            lines.append(f"**Retell:** {proj['retell']}")
        answered = [r for r in reqs if project_tags(proj) & r["tags"]]
        lines.append("Answers:")
        for r in answered:
            why = [p["problem"] for p in proj.get("problems", [])
                   if set(p.get("tags", [])) & r["tags"]]
            lines.append(f"- {r['line'][:110]}  \n  via: {why[0][:120]}")
        if proj.get("not_true"):
            lines.append(f"**Truth ceiling:** {proj['not_true']}")
        lines.append("")
    lines += ["## Full ranking (requirement weight each project touches)", ""]
    lines += [f"- {w:g}  {name}" for w, name in result["ranking"]]
    lines += ["", "## Requirements no project covers (gaps: never claim these)", ""]
    lines += [f"- {r['line'][:140]}" for r in result["uncovered"]] or ["- none"]
    lines += ["", "## Requirements the picks miss but another project covers "
              "(consider an override)", ""]
    lines += [f"- {r['line'][:140]}  \n  covered by: {', '.join(who)}"
              for r, who in result["unpicked"]] or ["- none"]
    lines += ["", "## Requirement lines no tag recognised (extend the index vocabulary)", ""]
    lines += [f"- {r['line'][:140]}" for r in result["untagged"]] or ["- none"]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--package", type=Path, help="package dir holding JD.md")
    src.add_argument("--jd", type=Path, help="a JD text/markdown file")
    ap.add_argument("--index", type=Path, default=DEFAULT_INDEX, help="project index JSON")
    ap.add_argument("--top", type=int, default=3, help="stories to recommend (default 3)")
    ap.add_argument("--output", type=Path,
                    help=f"write the report here (default: <package>/{OUT_FILENAME}; "
                         f"stdout with --jd)")
    args = ap.parse_args()

    jd_path = args.jd or (args.package / JD_FILENAME)
    if not jd_path.exists():
        die(f"no JD at {jd_path}", fix="capture it with tools/generate/save_jd.py")
    index = read_json(args.index, "--index")
    result = match(jd_path.read_text(encoding="utf-8"), index, args.top)
    report = render(result, args.top)

    out = args.output or (args.package / OUT_FILENAME if args.package else None)
    if out:
        out.write_text(report, encoding="utf-8")
        print(f"  wrote {out}")
    else:
        print(report)
    picks = ", ".join(p["name"] for p, _ in result["chosen"])
    print(f"  recommended: {picks}")
    print(f"  {len(result['uncovered'])} uncovered requirement(s), "
          f"{len(result['unpicked'])} covered only outside the picks, "
          f"{len(result['untagged'])} untagged line(s)")
    return EXIT_OK


if __name__ == "__main__":
    run(main)
