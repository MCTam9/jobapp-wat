"""Gate an interview prep doc against the contract in workflows/interview_prep.md.

    python tools/quality/lint_prep_doc.py --package output/sent/Acme_AIEngineer
    python tools/quality/lint_prep_doc.py --package output/sent/Acme_AIEngineer --json

WHY THIS EXISTS AS A TOOL AND NOT A PARAGRAPH. Three prep docs in three days each
went into a real call carrying the same class of defect, and each time the fix was
written into the workflow as a lesson and each time the next doc reproduced a
sibling of it. A lesson appended below `## Tools` is read after the doc has already
been written. A check that refuses is read before.

This is a DIFFERENT contract from lint_application.py, which is why it is a
different tool. That one gates what is SENT to an employer: truth, fit on the page,
no placeholders. This one gates what is USED IN A CALL, where the failure modes are
completeness and ORDER, not accuracy: a number that was never said, a fallback with
no counterpart, a question set that reads as careerism.

The checks are structural on purpose. Whether a story is good is a judgement this
tool cannot make and should not pretend to. Whether the doc contains a marked
must-say line, both branches of the salary answer, and a question about the work
before a question about the process, is mechanical, and mechanical is exactly what
kept being missed under time pressure.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _cli import EXIT_NO, EXIT_OK, die, run  # noqa: E402

# Prep artifacts this gate applies to. Mirrors the rehearsal names that
# lint_application.is_internal() excuses from the sent-document gate: the two
# lists are the same population seen from opposite sides, which is the point.
PREP_STEMS = ("callprep", "voiceprep", "videoprep", "testprep", "callsheet")
CARD_STEMS = ("cuecard", "voicecuecard")

# A line the user must say unprompted, marked as such. The causaLens screen
# (2026-09-09) ran twelve minutes with no number and no named project spoken,
# because the recruiter never asked for one and the doc waited for the question.
_MUST_SAY = re.compile(r"must[ -]?(?:be )?say|MUST SAY|must be said", re.I)

# Salary needs BOTH branches. The doc that went into that call scripted only the
# push case ("if pushed, say X"), so when the deflection SUCCEEDED and they named
# their band first, the prepped number came out anyway with nothing to replace it.
_SALARY = re.compile(r"salary|\bband\b|\bcomp\b", re.I)
_SAL_SUCCESS = re.compile(
    r"(?:they|she|he)\s+(?:answer|give|name|quote)s?\s+first"
    r"|answers?\s+first|gives?\s+(?:you\s+)?the\s+band(?:\s+first)?"
    r"|name\s+no\s+number|no\s+number", re.I)
_SAL_PUSH = re.compile(r"if\s+(?:she|he|they)\s+push|only\s+if\s+push|if\s+pushed", re.I)

# Questions to ask, and what the FIRST one is about. An invitation that offers to
# answer questions "about the position and company" has named the subject; a set
# that opens on stages and process reads as interest in getting the job rather
# than doing it (2026-09-10).
# "ask her" covers a human; "ask it" covers a voice agent, which is a real round
# in this corpus and which the first version of this pattern silently missed.
_ASK_HEAD = re.compile(
    r"^#{2,4}\s.*\b(?:ask (?:her|him|them|it)|questions to ask|what to ask)\b.*$",
    re.I | re.M)
_PROCESS_WORDS = re.compile(
    r"\bstages?\b|\btimeline\b|\bprocess\b|\bnext (?:step|round|conversation)\b"
    r"|\bhiring manager will want\b|\bmore detail on\b|\btake[- ]home\b"
    r"|\bwhat (?:level|band)\b|\bseparated? the (?:ones|people|candidates)\b", re.I)

# The opener has to exist AS SPOKEN WORDS. A doc that says "ninety seconds:
# designer by training, two years running the company, then the must-say line"
# has described an opener without writing one, and under pressure a description
# gets improvised from rather than delivered. Caught by hand on 2026-09-10, on a
# doc that otherwise passed every check here.
_OPENER_HEAD = re.compile(
    r"^#{2,4}\s.*\b(?:opener|tell me about yourself|introduc\w*|who i am)\b.*$",
    re.I | re.M)
# Spoken material is written as a blockquote or in italics, per the workflow's
# "written for the MOUTH" rule. Either shape counts; prose alone does not.
_SPOKEN = re.compile(r"^>\s*\S|^\s*\*\"|\*\"[^\"]{60,}", re.M)

_TRUTH_HEADERS = ("claim", "evidence")
_EM_DASH = "—"


def find_docs(package: Path) -> tuple[list[Path], list[Path]]:
    """(prep docs, cue cards) in a package, by filename stem."""
    def norm(p: Path) -> str:
        return p.stem.lower().replace("_", "").replace("-", "").replace(" ", "")
    md = sorted(p for p in package.glob("*.md"))
    preps = [p for p in md if any(k in norm(p) for k in PREP_STEMS)]
    cards = [p for p in md if any(k in norm(p) for k in CARD_STEMS)]
    return preps, cards


def numbered_questions(section: str) -> list[str]:
    """The questions in an ask-them section, in the order they are listed.

    Takes numbered items and bolded-letter items ("**A.** ..."), which are the two
    shapes these docs use, and ignores a trailing bench paragraph, since a bench is
    explicitly not the order of asking.
    """
    out = []
    for line in section.splitlines():
        s = line.strip()
        if re.match(r"^(?:\d+\.|\*\*[A-D]\.)", s):
            out.append(s)
        elif re.match(r"^\*\*Bench", s, re.I):
            break
    return out


def check_must_say(text: str, name: str) -> list[str]:
    """HARD: exactly one line marked as the thing to say unprompted."""
    if not _MUST_SAY.search(text):
        return [f"MUST-SAY: no line is marked as the one to say unprompted. A screen "
                f"can run its whole length without asking for a project, so the doc "
                f"must name one sentence to volunteer early.  [{name}]"]
    return []


def check_salary_branches(text: str, name: str) -> list[str]:
    """HARD: if salary is covered at all, both branches must be written."""
    if not _SALARY.search(text):
        return []
    issues = []
    if not _SAL_SUCCESS.search(text):
        issues.append(
            f"SALARY: no branch for when THEY name the band first. A fallback with no "
            f"counterpart is not a fallback, it is a script, and the prepped number "
            f"comes out even when the deflection worked.  [{name}]")
    if not _SAL_PUSH.search(text):
        issues.append(
            f"SALARY: no branch for being pushed. Write the range and the framing, so "
            f"it is a decision rather than an improvisation.  [{name}]")
    return issues


def check_question_order(text: str, name: str) -> list[str]:
    """HARD: the first question to ask must be about the work, not the process."""
    m = _ASK_HEAD.search(text)
    if not m:
        return [f"QUESTIONS: no 'questions to ask' section.  [{name}]"]
    section = text[m.end():]
    nxt = re.search(r"^#{2}\s", section, re.M)
    if nxt:
        section = section[:nxt.start()]
    qs = numbered_questions(section)
    if not qs:
        return [f"QUESTIONS: the section lists no numbered questions.  [{name}]"]
    if _PROCESS_WORDS.search(qs[0]):
        return [f"QUESTIONS: the FIRST question is about process or the hiring bar. "
                f"What is asked first is what the candidate appears to care about, so "
                f"open on the work and close on the process.  [{name}]"]
    return []


def check_opener(text: str, name: str) -> list[str]:
    """HARD: an opener section exists and contains words to actually say."""
    m = _OPENER_HEAD.search(text)
    if not m:
        return [f"OPENER: no opener or 'tell me about yourself' section. It is the "
                f"only ninety seconds whose content is fully predictable, so it is "
                f"the cheapest thing in the doc to get right.  [{name}]"]
    section = text[m.end():]
    nxt = re.search(r"^#{2}\s", section, re.M)
    if nxt:
        section = section[:nxt.start()]
    if not _SPOKEN.search(section):
        return [f"OPENER: the opener is described but not written. Put the words "
                f"down as spoken sentences, quoted or in a blockquote; a summary of "
                f"what to cover gets improvised from, not delivered.  [{name}]"]
    return []


def check_truth_ledger(text: str, name: str) -> list[str]:
    """ADVISORY: a prep doc should carry one claim/evidence table."""
    for line in text.splitlines():
        low = line.lower()
        if line.lstrip().startswith("|") and all(h in low for h in _TRUTH_HEADERS):
            return []
    return [f"LEDGER: no truth ledger table (Claim / project / Evidence / what is NOT "
            f"true). Blending two real systems into one claim is the likeliest "
            f"failure under a follow-up.  [{name}]"]


def check_em_dash(text: str, name: str) -> list[str]:
    n = text.count(_EM_DASH)
    return [f"AI-NESS: {n} em-dash(es).  [{name}]"] if n else []


def check_card_carries_must_say(card: str, name: str) -> list[str]:
    """ADVISORY: the card is what is actually in front of them during the call."""
    if not _MUST_SAY.search(card):
        return [f"CARD: the cue card does not carry the must-say line. The prep doc is "
                f"read the night before; the card is read during.  [{name}]"]
    return []


HARD = ("MUST-SAY", "OPENER", "SALARY", "QUESTIONS", "AI-NESS")


def lint(package: Path) -> tuple[list[str], list[str], dict]:
    preps, cards = find_docs(package)
    if not preps:
        die(f"no prep doc in {package}: expected one of {', '.join(PREP_STEMS)}*.md",
            EXIT_NO)
    issues: list[str] = []
    for p in preps:
        t = p.read_text(encoding="utf-8")
        issues += check_must_say(t, p.name)
        issues += check_opener(t, p.name)
        issues += check_salary_branches(t, p.name)
        issues += check_question_order(t, p.name)
        issues += check_truth_ledger(t, p.name)
        issues += check_em_dash(t, p.name)
    for c in cards:
        t = c.read_text(encoding="utf-8")
        issues += check_card_carries_must_say(t, c.name)
        issues += check_em_dash(t, c.name)
    hard = [i for i in issues if i.startswith(HARD)]
    soft = [i for i in issues if i not in hard]
    return hard, soft, {"prep": [p.name for p in preps], "cards": [c.name for c in cards]}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--package", type=Path, required=True,
                    help="output/sent/<Company>_<Role>/")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if not args.package.is_dir():
        die(f"--package not found: {args.package}")

    hard, soft, found = lint(args.package)

    if args.json:
        print(json.dumps({"package": args.package.name, **found,
                          "hard": hard, "advisory": soft,
                          "ok": not hard}, indent=2))
        return EXIT_NO if hard else EXIT_OK

    print(f"lint_prep_doc — {args.package.name}")
    print("=" * 62)
    for n in found["prep"] + found["cards"]:
        print(f"  gating  {n}")
    print()
    for i in hard:
        print(f"  ! {i}")
    for i in soft:
        print(f"  ? {i}")
    if not hard and not soft:
        print("  must-say / salary branches / question order / ledger: clean")
    print()
    if hard:
        print(f"  FAIL: {len(hard)} hard issue(s). Fix before the call.")
        return EXIT_NO
    print("  PASS")
    return EXIT_OK


if __name__ == "__main__":
    run(main)
