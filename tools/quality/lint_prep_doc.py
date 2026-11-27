"""Gate an interview prep doc against the contract in workflows/interview_prep.md.

    python tools/quality/lint_prep_doc.py --package output/2_active/Acme_AIEngineer
    python tools/quality/lint_prep_doc.py --package output/2_active/Acme_AIEngineer --json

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
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _cli import EXIT_NO, EXIT_OK, die, run  # noqa: E402
from _style import (AGENT_CAUSATIVE, AGENT_SUBJECT, BANNED_CONTRAST,  # noqa: E402
                    BANNED_EM_DASH, DISCOURSE_MARKERS, FRONTED_CLAUSE,
                    JARGON_CORE, JARGON_PLAIN, JARGON_SUBS,
                    MARKER_EXEMPT_WORDS)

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
# _EM_DASH used to be a COPY of lint_application's constant. That copy is why
# this gate never received the "rather than" ban added two days later.
_EM_DASH = BANNED_EM_DASH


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


# ------------------------------------------------------------------- texture
#
# Everything above gates STRUCTURE: is the must-say line there, are both salary
# branches written, does the question set open on the work. A doc can pass all
# of it and still be unusable, and on 2026-09-20 one was: the user read a doc
# that passed every check above and said the prepped lines were "not how I
# talk", and that prep docs keep going technical when interviewers ask about
# thought process.
#
# That defect had been fixed FOUR TIMES in workflow prose (09-02, 09-04, 09-05,
# 09-08) and reproduced every time. The docstring at the top of this file says
# why: a lesson is read after the doc is written, a check is read before. It
# then exempted depth as "a judgement this tool cannot make", which was half
# right and is the reason the defect survived. Whether a story is GOOD is a
# judgement. Whether a line uses a construction the user never uses, whether a
# spoken block is a paragraph, whether the think-aloud section exists at all:
# those are mechanical, and mechanical is exactly what kept being missed.
#
# All of it ships ADVISORY. Hard-failing a doc two days before a real interview
# is how a gate gets bypassed permanently. --strict-texture promotes them.

_BQ_RUN = re.compile(r"(?:^>.*\n?)+", re.M)
_ITALIC_Q = re.compile(r'\*"([^"]{40,})"\*', re.S)
# Blocks attributed to the OTHER person are their speech, not the user's voice,
# and must never be style-checked. The doc for 2026-09-22 quotes the CTO saying
# "it's a conversation rather than a test"; a VOICE check without this would
# hard-fail the doc for accurately recording what she said.
_THEM_CUE = re.compile(
    r"in (?:her|his|their) own words|(?:her|his|their) words|(?:she|he|they) said"
    r"|their email|the JD says|the advert|\bquote|interviewer|recruiter"
    r"|\bTheir\b|\*\*Them", re.I)


def _unwrap(s: str) -> str:
    """Strip the markdown that wraps spoken lines, so the WORDS get measured.

    These docs write speech as `> *"So one thing..."*`. Leaving the `*"` on means
    a block opening with "So" never matches a start-of-sentence pattern, and the
    discourse-marker check then reports every single block as toneless. The
    check would have been measuring its own formatting.
    """
    s = s.strip()
    s = re.sub(r'^[\s>*_"\u201c\u2018]+', "", s)
    s = re.sub(r'[\s*_"\u201d\u2019]+$', "", s)
    return re.sub(r'\*\*|\*|`', "", s).strip()


class Spoken(NamedTuple):
    line: int
    text: str
    words: int


def spoken_blocks(text: str) -> list[Spoken]:
    """The lines the user is meant to SAY, de-duplicated and de-attributed.

    A run of consecutive `>` lines is ONE block: a four-line blockquote is one
    thing said, not four. A BARE `>` line inside the run does split it, because
    that renders as a paragraph break and a paragraph break is a new utterance;
    without that, splitting a long answer into three sayable sentences did not
    move the measurement at all. An italic-quoted span counts too, but NOT when it sits
    inside a blockquote, because these docs write spoken lines as `> *"..."*`
    and a naive reading counts every one of them twice. That double-count is not
    hypothetical: it inflated the 2026-09-22 doc from 1,907 spoken words to
    3,714 and produced a confident, wrong "27 minutes of script" finding.
    """
    lines = text.splitlines(keepends=True)
    starts, pos = [], 0
    for ln in lines:
        starts.append(pos)
        pos += len(ln)

    def line_of(idx: int) -> int:
        return text.count("\n", 0, idx) + 1

    out: list[Spoken] = []
    spans: list[tuple[int, int]] = []
    for m in _BQ_RUN.finditer(text):
        spans.append((m.start(), m.end()))
        before = text[max(0, m.start() - 200):m.start()]
        attributed = _THEM_CUE.search(before.rsplit("\n\n", 1)[-1])
        off = 0
        for para in re.split(r"\n>\s*\n", m.group()):
            body = _unwrap(re.sub(r"^>\s?", "", para, flags=re.M))
            if body and not attributed and not _THEM_CUE.search(body[:60]):
                out.append(Spoken(line_of(m.start()) + off, body, len(body.split())))
            off += para.count("\n") + 1
    for m in _ITALIC_Q.finditer(text):
        if any(a <= m.start() < b for a, b in spans):
            continue
        body = _unwrap(m.group(1))
        before = text[max(0, m.start() - 200):m.start()]
        if _THEM_CUE.search(before.rsplit("\n", 1)[-1]) or _THEM_CUE.search(body[:60]):
            continue
        out.append(Spoken(line_of(m.start()), body, len(body.split())))
    return [s for s in out if s.words >= 8]


# Calibrated 2026-09-20 across the 14 prep docs and 5 cue cards under
# the then sent/ folder. Prep-doc longest blocks run 0/30/50/65/92/111/125/154/180/187/
# 238/251/763/926; 80 sits in the empty gap between the cue-sized cluster and
# the paragraph cluster. Cards run 21/34/66/81/96, a different population.
SCRIPT_MAX_WORDS = 80
SCRIPT_MAX_WORDS_CARD = 50
# 150 wpm unhurried; 45% of the slot is his, because they ask, answer and
# listen too. Deliberately the generous end: the budget should flag a script,
# not a well-prepared doc.
SPEAKING_WPM = 150
YOUR_SHARE = 0.45

_ROUND = re.compile(r"^\*\*Round:\*\*\s*(\d{1,3})\s*(?:minutes?|mins?)\b", re.I | re.M)
_MINS_LOOSE = re.compile(r"(\d{1,3})[\s-]*(?:minute|min)\b", re.I)
_AUDIENCE = re.compile(r"^\*\*Audience:\*\*\s*(non[- ]technical|technical|mixed|panel)",
                       re.I | re.M)
_BEHAVIOURAL = re.compile(r"^\*\*Shape:\*\*.*\bbehavioural\b", re.I | re.M)
_THINKALOUD = re.compile(r"think[- ]aloud|FRAME\b.*STAKES\b|five moves", re.I)
_STORY_HEAD = re.compile(r"^#{2,4}\s.*\bstory\b", re.I | re.M)


def round_minutes(text: str) -> tuple[int | None, str]:
    """(minutes, source). A declared header wins; prose is a fallback."""
    m = _ROUND.search(text)
    if m:
        return int(m.group(1)), "declared"
    head = text.split("\n## ", 1)[0]
    m = _MINS_LOOSE.search(head)
    return (int(m.group(1)), "inferred") if m else (None, "none")


def check_slot(text: str, name: str) -> list[str]:
    """ADVISORY: spoken material has to fit the half of the slot that is yours."""
    mins, src = round_minutes(text)
    if mins is None:
        return [f"HEADER: no '**Round:** N minutes' line, so the spoken budget cannot "
                f"be measured. A 90-second opener is right for 20 minutes and wrong "
                f"for 60, and nothing can tell which without being told.  [{name}]"]
    spoken = sum(s.words for s in spoken_blocks(text))
    budget = int(mins * SPEAKING_WPM * YOUR_SHARE)
    if spoken <= budget:
        return []
    return [f"SLOT: {spoken} words of spoken material for a {mins}-minute call "
            f"({src}). That is about {spoken / SPEAKING_WPM:.0f} minutes of talking in "
            f"a slot where they also ask, answer and listen. Budget is ~{budget}. "
            f"Cut whole answers; do not compress sentences.  [{name}]"]


def _must_say_blocks(text: str) -> list[Spoken]:
    """The must-say line is quoted verbatim by contract, so it is never a script."""
    out = []
    for m in re.finditer(r"^#{2,4}\s.*must[ -]?say.*$", text, re.I | re.M):
        end = re.search(r"^#{2,4}\s", text[m.end():], re.M)
        seg = text[m.end():m.end() + (end.start() if end else len(text))]
        off = text.count("\n", 0, m.end())
        out += [Spoken(b.line + off, b.text, b.words) for b in spoken_blocks(seg)]
    return out


def check_script(text: str, name: str, is_card: bool = False) -> list[str]:
    """ADVISORY: cue lines, not scripts (interview_prep.md)."""
    cap = SCRIPT_MAX_WORDS_CARD if is_card else SCRIPT_MAX_WORDS
    exempt = {b.line for b in _must_say_blocks(text)}
    out = []
    for s in spoken_blocks(text):
        if s.words > cap and s.line not in exempt:
            head = " ".join(s.text.split()[:8])
            out.append(f"SCRIPT: a {s.words}-word spoken block at line {s.line} "
                       f"({head}...). The workflow asks for 5 to 7 fragments, short "
                       f"enough for a sticky note. A block this long gets READ, and "
                       f"reading aloud is audible.  [{name}]")
    return out


def check_voice(text: str, name: str) -> list[str]:
    """ADVISORY: the lines have to sound like the person who will say them.

    Two rules, and the SECOND one is the one that was caught by ear. Banning
    'rather than' alone would be wrong: measured against 125 of the user's own
    recorded sentences he uses it at 3.4 per 1000 words and the offending prep
    doc used it at 4.0. The discriminator is the CONSTRUCTION. He opens zero of
    125 sentences with a fronted subordinate clause; the prep doc opened six.
    """
    out = []
    for s in spoken_blocks(text):
        for m in re.finditer(BANNED_CONTRAST, s.text, re.I):
            out.append(f"VOICE: 'rather than' at line {s.line}, inside a line you are "
                       f"meant to SAY. Banned in house style since 2026-09-12. Delete "
                       f"the contrast, keep the half that carries the meaning; never a "
                       f"synonym.  [{name}]")
            break
        for m in FRONTED_CLAUSE.finditer(s.text):
            out.append(f"VOICE: a fronted subordinate clause at line {s.line} "
                       f"({m.group()[:44].strip()}...). Across 125 of his own recorded "
                       f"sentences he opens ZERO this way; he coordinates with 'So'. "
                       f"This is the aphorism register, and it is the shape he rejected "
                       f"on sight.  [{name}]")
            break
        if s.words >= MARKER_EXEMPT_WORDS and not DISCOURSE_MARKERS.search(s.text):
            out.append(f"VOICE: a {s.words}-word spoken block at line {s.line} carries "
                       f"no discourse marker (So/yeah/really/kind of). In his own speech "
                       f"those run at 27/16/10/7 per 1000 words. Prose in quote marks "
                       f"does not get said.  [{name}]")
    return out


def check_agent_subject(text: str, name: str) -> list[str]:
    """ADVISORY: every verb takes "I" (interview_prep.md, never checked until now)."""
    out = []
    for s in spoken_blocks(text):
        m = AGENT_SUBJECT.search(s.text) or AGENT_CAUSATIVE.search(s.text)
        if m:
            out.append(f"AGENT: \"{m.group().strip()}\" at line {s.line}. In an answer "
                       f"about YOUR reasoning that hands the reasoning to a model. "
                       f"Every verb takes 'I', or names the mechanism and why you chose "
                       f"it.  [{name}]")
    return out


def check_jargon(text: str, name: str) -> list[str]:
    """ADVISORY: no term you cannot unpack in one breath."""
    m = _AUDIENCE.search(text)
    audience = (m.group(1).lower().replace("-", " ") if m else "technical")
    terms = list(JARGON_CORE)
    if audience.startswith("non"):
        terms += JARGON_PLAIN
    out = []
    for s in spoken_blocks(text):
        low = s.text.lower()
        for t in terms:
            if re.search(r"(?<![\w])" + re.escape(t) + r"(?![\w])", low):
                sub = JARGON_SUBS.get(t)
                fix = f' Say "{sub}".' if sub else " Say what the thing does."
                out.append(f"JARGON: \"{t}\" at line {s.line}, audience declared "
                           f"{audience}.{fix} The follow-up is always \"what do you mean "
                           f"by that?\"  [{name}]")
                break
    return out


def check_think_aloud(text: str, name: str) -> list[str]:
    """ADVISORY: the section the workflow calls the largest, present in 1 of 8 docs.

    interview_prep.md step 4.3: for any round that is not purely behavioural the
    think-aloud flow is the LARGEST section, "because it is the part they lose
    points on". Measured 2026-09-20: seven of eight prep docs had no such
    section at all, including every doc written after the rule was added. The
    rule had never once been followed, which is what a prose rule does.
    """
    if _BEHAVIOURAL.search(text) or _THINKALOUD.search(text):
        return []
    return [f"THINKALOUD: no think-aloud / decision-reasoning section. A 2026-09-05 "
            f"rejection named this exactly: \"your answer read more as a prepared list "
            f"of steps than working through the problem in the moment.\" Walk FRAME / "
            f"STAKES / SHAPE / EDGES / DELIVER, or declare '**Shape:** behavioural'.  "
            f"[{name}]"]


def check_retell(text: str, name: str) -> list[str]:
    """ADVISORY: one plain sentence per story a listener could repeat."""
    out = []
    heads = list(_STORY_HEAD.finditer(text))
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        if not re.search(r"\*\*Retell:?\*\*", text[m.start():end], re.I):
            out.append(f"RETELL: the story at line {text.count(chr(10), 0, m.start()) + 1} "
                       f"carries no '**Retell:**' line. Write the one sentence a "
                       f"non-technical listener could repeat afterwards; a story that "
                       f"cannot survive that compression will not survive the room.  "
                       f"[{name}]")
    return out


HARD = ("MUST-SAY", "OPENER", "SALARY", "QUESTIONS", "AI-NESS")
TEXTURE = ("SLOT", "SCRIPT", "VOICE", "AGENT", "JARGON", "THINKALOUD", "RETELL",
           "HEADER")


def lint(package: Path, strict_texture: bool = False) -> tuple[list[str], list[str], dict]:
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
        issues += check_slot(t, p.name)
        issues += check_script(t, p.name)
        issues += check_voice(t, p.name)
        issues += check_agent_subject(t, p.name)
        issues += check_jargon(t, p.name)
        issues += check_think_aloud(t, p.name)
        issues += check_retell(t, p.name)
    for c in cards:
        t = c.read_text(encoding="utf-8")
        issues += check_card_carries_must_say(t, c.name)
        issues += check_em_dash(t, c.name)
        issues += check_script(t, c.name, is_card=True)
        issues += check_voice(t, c.name)
    gates = HARD + TEXTURE if strict_texture else HARD
    hard = [i for i in issues if i.startswith(gates)]
    soft = [i for i in issues if i not in hard]
    return hard, soft, {"prep": [p.name for p in preps], "cards": [c.name for c in cards]}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--package", type=Path, required=True,
                    help="output/<state>/<Company>_<Role>/")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict-texture", action="store_true",
                    help="promote SLOT/SCRIPT/VOICE/AGENT/JARGON/THINKALOUD/RETELL "
                         "from advisory to hard. Advisory by default because "
                         "hard-failing a doc two days before a real call is how a "
                         "gate gets bypassed permanently.")
    args = ap.parse_args()

    if not args.package.is_dir():
        die(f"--package not found: {args.package}")

    hard, soft, found = lint(args.package, strict_texture=args.strict_texture)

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
