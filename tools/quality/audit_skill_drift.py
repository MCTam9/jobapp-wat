"""Find tools/libraries named in a CV or letter but absent from the master profile.

lint_application.py gates a package at WRITE time against the claim corpus, but it
never asked the inverse question: has the profile fallen BEHIND the documents? It
had. A sweep on 2026-08-14 found 17 tool nouns claimed across output/ that the
profile did not carry (V-Ray in 19 documents, including CV_Master_PartII.md
itself), so the profile was not the superset it is supposed to be. That matters in
both directions: a real skill missing from the profile cannot be reused by the
scorer or defended in an interview, and an invented one has nothing to catch it.

Reports two severities, because they need different fixes:

  DRIFT   the term is claimed FLAT ("V-Ray, Enscape, Adobe Suite"). Either it is
          real and belongs in skills/, or it is a fabrication. Exit 1.
  LEARNING  the term appears only behind "Currently building:" or an explicit
          honest-gap sentence. That framing is correct per cv-jd-learnable-skills;
          it just needs declaring in the profile's currently_learning list.

    python tools/quality/audit_skill_drift.py
    python tools/quality/audit_skill_drift.py --dir output/pending --verbose
    python tools/quality/audit_skill_drift.py --json

Exit 0 clean / 1 drift found. No network, no credentials.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # sibling imports (lint_application) when spec-loaded
from _cli import EXIT_NO, EXIT_OK, EXIT_USAGE, die, run  # noqa: E402

_REPO = Path(__file__).resolve().parents[2]
DEFAULT_PROFILE = _REPO / "profile" / "master_profile.json"
DEFAULT_DIR = _REPO / "output"

# ONE watchlist, shared with the write-time gate. Two lists would drift, and the
# drift would be silent in the worst direction: a term the audit knows about but
# lint_application does not is a fabrication this tool reports and that one waves
# through. That is precisely how ArcGIS/CrewAI/LlamaIndex reached sent CVs -- they
# were absent from KNOWN_TECH, so the gate never checked them at all.
#
# The list is deliberately CLOSED rather than an attempt to extract skills from
# prose: an open extractor drowns the signal in false positives ("design",
# "analysis"). Add a term when a new stack shows up in a JD; that is the whole
# maintenance cost, and it is cheap.
from lint_application import (KNOWN_TECH as WATCHLIST,  # noqa: E402
                              LEARNING_KEY, strip_notes)

# A term behind one of these is FRAMED as a to-do, which is the honest framing the
# cv-jd-learnable-skills rule requires. It is not a fabrication; it is an
# undeclared learning item.
LEARNING_CUES = re.compile(
    r"currently (?:building|learning)|building .{0,40}fluency|levelling up|"
    r"appetite to learn|working through|extending into|picking up|picked up|"
    r"rather than .{0,40}specifically|earlier in my career|"
    # Outright negations. "I have not used ArchiCAD" is the single most honest
    # sentence in the corpus and must never be reported as a false claim.
    r"have not used|has not used|not used .{0,30}specifically|new to me|"
    r"actively learning|areas i am|be honest about the gap|"
    r"with training|would take up|no hands-on|not yet|"
    # The terse CV form: "ArchiCAD: learning." / "Revit (learning)". Anchored to
    # the punctuation so it cannot swallow "deep learning" or "machine learning".
    r"[:(]\s*learning\b", re.I)

# Naming a tool to POSITION against it is not claiming it, and this is some of the
# strongest writing in the corpus: "having built the layer that LangGraph
# abstracts" says more than "LangGraph" ever would. Reporting it as a false claim
# would push the CVs toward vaguer, worse prose -- the opposite of the point.
CONTRAST_CUES = re.compile(
    r"[-\s]style\b|same paradigm|follow the same|the layer that|abstracts\b|"
    r"rather than borrowed|instead of|as opposed to|equivalent|comparable to|"
    r"transfers? directly|paradigm i already", re.I)


# Some hedges attach to the TERM, not the sentence: "Learning Power BI / DAX",
# "I am putting Vectorworks in place now". A line-level regex cannot see those
# without also swallowing "deep learning", so this one is anchored to the text
# immediately preceding the term.
LEAD_IN_CUES = re.compile(
    # "deep/machine learning pipelines in PyTorch" is a CLAIM about PyTorch that
    # happens to contain the word "learning". Excluded explicitly, or the cue
    # meant to catch honesty would launder every ML CV in the corpus.
    r"(?:(?<!deep )(?<!machine )(?<!reinforcement )learning|learn|adopting|adding|"
    r"putting|taking up|training in|moving to|building fluency in|"
    r"getting up to speed on|levelling up on)"
    r"\s+(?:\w+\s+){0,2}$", re.I)


# Stating that a skill is being EXTENDED is honest framing, not a claim of
# experience, and the user ruled on 2026-08-19 that it is allowed: "it's okay to
# state that I'm extending my skills, just log it as a to-do for that role."
# Anchored to first person so "extending the API" stays a flat claim about the API.
# The verb can sit a few words from the term ("I am extending that side through
# Rhino.Inside.Revit"), which is why this is sentence-level and not a lead-in cue.
PROGRESS_CUES = re.compile(
    r"\b(?:i am|i'm|i have been|i've been)\s+(?:\w+\s+){0,2}"
    r"(?:extending|deepening|broadening|strengthening|expanding)\b", re.I)


def is_hedged(line: str, term: str) -> bool:
    """Public: does `line` frame `term` as a to-do rather than as experience?

    THE one definition. lint_application.py imports it so the two gates cannot
    drift apart: until 2026-08-19 the linter accepted only a line-level
    "Currently building:" prefix while this audit accepted in-sentence cues, so
    the same sentence passed one gate and failed the other.
    """
    return _hedged(line, term)


def _hedged(line: str, term: str) -> bool:
    if PROGRESS_CUES.search(line):
        return True
    if LEARNING_CUES.search(line) or CONTRAST_CUES.search(line):
        return True
    low = _norm(line)
    m = re.search(rf"(?<![a-z0-9]){re.escape(_norm(term).strip())}(?![a-z0-9])", low)
    return bool(m and LEAD_IN_CUES.search(low[:m.start()]))


def _load(path: Path) -> dict:
    try:
        raw = path.read_text()
    except OSError as e:
        die(f"cannot read the profile: {e}", EXIT_USAGE,
            fix=f"expected {DEFAULT_PROFILE.relative_to(_REPO)}")
    try:
        return json.loads(raw)               # shape check: a truncated profile
    except json.JSONDecodeError as e:        # would silently report total drift
        die(f"profile is not valid JSON: {e}", EXIT_USAGE)


def profile_corpus(path: Path) -> str:
    """The profile's EVIDENCE as normalised text: notes and to-dos excluded.

    Membership is a substring test over everything that survives strip_notes,
    not just skills/, because a tool is legitimately evidenced by an experience
    bullet or a project description too. Conservative on purpose: it under-reports
    drift rather than crying wolf on a skill recorded somewhere unexpected.

    `currently_learning` is dropped for the same reason lint_application drops it:
    a to-do is not evidence. Keeping it would make declaring an intention to learn
    n8n silently license "n8n" as a flat skills-line entry — the exact overreach
    this audit exists to catch. Declaring it earns the HEDGED framing, nothing more.
    """
    data = _load(path)
    data.pop(LEARNING_KEY, None)
    return _norm(json.dumps(strip_notes(data)))


def learning_terms(path: Path) -> list[str]:
    """Declared to-dos, as written. A hedged mention of one is fully resolved and
    needs no report; a hedged mention of anything else still needs declaring.

    Returned whole rather than tokenised because the entries carry their scope --
    "vector databases (Pinecone, pgvector)", "Rhino.Inside.Revit", "AWS Bedrock" --
    and that scope is the useful part. Matching is done per-term against each
    entry, so "Pinecone" resolves against the parenthesised form.
    """
    return [str(t) for t in _load(path).get(LEARNING_KEY, [])]


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9.+#]+", " ", s.lower())


def _rel(p: Path) -> str:
    """Repo-relative when possible. --dir may legitimately point outside the repo
    (a scratch tree, a tmp fixture), and relative_to() raises rather than coping."""
    try:
        return str(p.relative_to(_REPO))
    except ValueError:
        return str(p)


def _mentions(text: str, term: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(_norm(term).strip())}(?![a-z0-9])",
                     _norm(text)) is not None


def scan(docs: list[Path], corpus: str,
         learning: list[str] | tuple[()] = ()) -> dict[str, dict]:
    """term -> {'flat': [paths], 'learning': [paths]}, for terms absent from the profile.

    `learning` holds the declared to-dos. A term in it is RESOLVED once hedged, so
    only its flat mentions are reported: the cv-jd-learnable-skills rule says a
    learnable, adjacent tool BELONGS on the CV behind a "Currently building:" line.
    What stays banned is stating it flat, as experience they does not have.
    """
    declared = {t for t in WATCHLIST if any(_mentions(e, t) for e in learning)}
    absent = [t for t in WATCHLIST if not _mentions(corpus, t)]
    found: dict[str, dict] = {}
    for doc in docs:
        try:
            text = doc.read_text(errors="ignore")
        except OSError:
            continue
        lines = text.splitlines()
        # A letter TO OpenAI names OpenAI on every other line. That is the
        # addressee, not a tool claim, so a term matching the package's own
        # company folder is not drift.
        package = _norm(doc.parent.name)
        tokens = [t for t in package.split() if len(t) > 3]
        for term in absent:
            t = _norm(term).strip()
            if t in package:
                continue
            # ...and the employer's PRODUCT is not a skill claim either. "the
            # due-diligence workflows Orbital Copilot transforms" names their
            # product, not GitHub Copilot. Only "<company> <term>" is suppressed,
            # so a bare "Copilot" elsewhere in the same document still counts.
            product = re.compile("|".join(rf"{tok}\s+{re.escape(t)}" for tok in tokens)) \
                if tokens else None
            hits = [ln for ln in lines if _mentions(ln, term)
                    and not (product and product.search(_norm(ln)))]
            if not hits:
                continue
            # A pure CONTRAST needs nothing: positioning against a tool is not a
            # claim and never requires declaring an intent to learn it.
            if all(CONTRAST_CUES.search(h) for h in hits):
                continue
            # One flat mention anywhere outranks any number of hedged ones: the
            # flat claim is the one a screener probes.
            bucket = "learning" if all(_hedged(h, term) for h in hits) else "flat"
            if bucket == "learning" and term in declared:
                continue                     # declared and hedged: nothing to fix
            found.setdefault(term, {"flat": [], "learning": []})[bucket].append(_rel(doc))
    return found


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", type=Path, default=DEFAULT_DIR,
                    help=f"tree of CVs/letters to scan (default: {DEFAULT_DIR.name}/)")
    ap.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    ap.add_argument("--json", action="store_true", help="machine-readable report")
    ap.add_argument("--verbose", action="store_true", help="list every document")
    args = ap.parse_args()

    if not args.dir.is_dir():
        die(f"--dir is not a directory: {args.dir}", EXIT_USAGE)

    docs = sorted(p for p in args.dir.rglob("*.md")
                  if p.name.startswith(("CV", "CoverLetter", "FollowUp")))
    corpus = profile_corpus(args.profile)
    found = scan(docs, corpus, learning_terms(args.profile))

    flat = {t: r for t, r in found.items() if r["flat"]}
    learning = {t: r for t, r in found.items() if not r["flat"]}

    if args.json:
        print(json.dumps({"scanned": len(docs), "drift": flat, "learning": learning},
                         indent=2))
        return EXIT_NO if flat else EXIT_OK

    print(f"audit_skill_drift — {len(docs)} document(s) under {args.dir}")
    print("=" * 62)
    for label, group in (("DRIFT (claimed flat, not in the profile)", flat),
                         ("LEARNING (hedged; declare in currently_learning)", learning)):
        if not group:
            continue
        print(f"\n  {label}")
        for term, rec in sorted(group.items(), key=lambda kv: -len(kv[1]["flat"] + kv[1]["learning"])):
            where = rec["flat"] or rec["learning"]
            shown = where if args.verbose else where[:2]
            print(f"    {term:<18} {len(where):>3} doc(s)  " + ", ".join(shown)
                  + ("" if args.verbose or len(where) <= 2 else f", +{len(where) - 2} more"))

    if not found:
        print("\n  PASS: every watchlisted term in these documents is in the profile.")
        return EXIT_OK
    if not flat:
        print("\n  PASS: no flat claims. Declare the hedged terms in currently_learning.")
        return EXIT_OK
    print(f"\n  {len(flat)} term(s) claimed flat with no profile backing. Each is either "
          f"a real skill missing from profile/master_profile.json, or a fabrication. "
          f"Resolve it in the profile — never by quietly editing the sent document.")
    return EXIT_NO


if __name__ == "__main__":
    run(main)
