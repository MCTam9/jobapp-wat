"""House style: one copy of every phrase rule, shared by every linter.

WHY THIS FILE EXISTS, AND IT IS NOT TIDINESS.

On 2026-09-10 `lint_prep_doc.py` was built. It needed the em-dash rule, and it
COPIED the constant (`_EM_DASH = "—"`) instead of importing it. Two days later
`rather than` was banned outright in `lint_application.py` at the user's
instruction. The prep-doc gate never saw it, because a copied constant does not
receive the next rule. Ten days after that a prep doc for a real interview went
out with sixteen uses of the banned phrase, eight of them inside lines the user
was meant to SAY.

One copy. The copy that drifts is always the one guarding the document nobody
re-reads.

WHAT BELONGS HERE: rules about WORDING. What does not: evidence data
(`KNOWN_TECH` stays in `lint_application`, it is a claim ledger), document
structure, and anything that needs to read a file.

This module imports nothing from the repo, on purpose. `lint_application`
already carries one lazy import to dodge a cycle with `audit_skill_drift`; a
leaf module of constants is the only shape that cannot add another edge.

SPOKEN IS NOT WRITTEN. The lower half of this file exists because the written
rules are wrong for speech. `interview_prep.md` says repeating yourself is GOOD
out loud and that written-prose rules against repetition do not apply. So the
spoken checks get their own vocabulary, measured against the user's actual
recorded speech rather than against what good prose sounds like.
"""
from __future__ import annotations

import re

# ---------------------------------------------------------------- written prose

BANNED_EM_DASH = "—"

AI_CLOSER_PATTERNS = [
    r"The broader lesson", r"The thing I care most", r"What I care most",
    r"outlives my attention", r"rather than what I assumed", r"is the start of the work",
]
MIRROR_OPENERS = [
    r"That is exactly the work", r"That's exactly the work",
    r"You are looking for someone", r"You're looking for someone",
]
INTENSIFIERS = [r"\bgenuinely\b", r"\bprecisely\b", r"\btruly\b", r"\bdeeply\b", r"\bvery\b"]

# Banned outright, at the user's instruction, given three times: "say the thing
# directly". House style, the same standing as the em-dash, so it is emitted as
# FORMAT (hard) and not as AI-NESS (advisory). The fix is never a synonym:
# delete the contrast and keep the half that carries the meaning. "I own them in
# production rather than handing them over" is "I own them in production".
BANNED_CONTRAST = r"\brather than\b"

HEDGE_OPENERS = [
    r"\bturned out to be that\b", r"\bthe principle (?:here )?is that\b",
    r"\bwhat I found was that\b", r"\bit(?:'s| is) worth noting\b",
    r"\bthe (?:thing|point) (?:here )?is that\b", r"\bI would say that\b",
    r"\bneedless to say\b", r"\bit should be noted\b",
    r"\bwhich means that\b", r"\bin order to\b",
]
HEDGE_MAX = 2
LONG_SENTENCE_WORDS = 45

CONTRAST_FRAMES = [
    r"\bnot just\b(?=[^.\n]{0,60}\b(?:but|it'?s|it is)\b)",
    r"\bnot only\b(?=[^.\n]{0,60}\bbut\b)",
    r"\b(?:is|are|was|were)n'?t [^.\n]{1,30}, (?:it'?s|they'?re|it is|they are)\b",
    r"\b(?:is|are) not [^.\n]{1,30}, (?:it is|they are)\b",
]
CONTRAST_MAX = 2

# ---------------------------------------------------------------------- speech

# THE APHORISM TELL, and it is the one that was actually caught by ear.
#
# On 2026-09-20 the user rejected two prepped lines with "this is not how I
# talk":
#     "Where a reference implementation exists, I check mine against it..."
#     "When the failure mode is silent rather than loud, I write the..."
# The obvious reading was that "rather than" was the problem. It was not.
# Measured against 125 of his own sentences from the 2026-09-15 screen
# transcript, he uses "rather than" at 3.4 per 1000 words and the prep doc used
# it at 4.0. Almost identical. It is not the discriminator.
#
# What IS: he opens ZERO of 125 sentences with a fronted subordinate clause.
# Not one When, Where, If, Because, While or Although. He coordinates with "So"
# instead. A fronted clause plus a balanced antithesis is the register of a
# written maxim, and a maxim is the one thing a nervous mouth will not say.
#
# So this fires on the CONSTRUCTION, not on the vocabulary, and it is the
# spoken-side check that the naive "ban the phrase" version would have missed.
FRONTED_CLAUSE = re.compile(
    r"(?:^|(?<=[.!?])\s+)(?:When|Where|If|Because|Given|While|Although|Once|Unless)\b"
    r"[^.!?\n]{6,},", re.M)

# His register, same transcript, per 1000 words: "So" at sentence start 27.0,
# "yeah" 16.1, "really" 10.3, "kind of"/"sort of" 7.5, "actually" 1.7.
# A spoken block carrying NONE of these is prose wearing quote marks. Advisory
# and deliberately generous: the floor is presence, never a rate, because a
# short cue line legitimately carries none.
DISCOURSE_MARKERS = re.compile(
    r"(?:^|(?<=[.!?])\s+)So\b|\byeah\b|\bkind of\b|\bsort of\b|\breally\b"
    r"|\bactually\b|\bI mean\b|\bI guess\b|\bto be honest\b|\bhonestly\b", re.I | re.M)
# Below this many words a block is a fragment and needs no markers at all.
MARKER_EXEMPT_WORDS = 25

# interview_prep.md's own substitutions, verbatim. Write what the thing DOES.
JARGON_SUBS = {
    "authenticated endpoints": "logins on the endpoints",
    "idempotent": "a script safe to run more than once",
    "days-of-supply ceiling": "a limit on days of supply",
}
# Terms whose follow-up is always "what do you mean by that?", and which are
# hard to unpack in one breath. These fire whatever the audience.
JARGON_CORE = [
    "idempotent", "orchestration layer", "eventual consistency", "backpressure",
    "serialisation", "serialization", "schema drift", "polymorphic",
    "denormalised", "denormalized", "middleware", "observability",
]
# These fire ONLY when the round declares a non-technical audience. Measured
# across the corpus they hit 13 of 19 artefacts unconditionally, which is
# wallpaper, and wallpaper gets switched off.
JARGON_PLAIN = [
    "schema", "repo", "endpoint", "RAG", "embedding", "vector store", "pipeline",
    "webhook", "latency", "fine-tune", "chunking", "retrieval", "migration",
    "refactor", "concurrency", "abstraction",
]

# "the agent organises", "get the agent to retrieve". In an answer about HIS
# reasoning, every one of these hands the reasoning to a model. Named in
# interview_prep.md:218 as cheap to check, and never checked until now.
AGENT_SUBJECT = re.compile(
    r"\bthe\s+(agent|model|system|bot|LLM|tool|script)\s+"
    r"(?:[a-z]+(?:s|ed)\b|is\b|was\b|does\b|can\b|will\b|handles\b|takes\b|gets\b)", re.I)
AGENT_CAUSATIVE = re.compile(
    r"\bget(?:ting)?\s+the\s+(agent|model|system|bot|LLM)\s+to\b", re.I)
