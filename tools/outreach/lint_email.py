"""Quality gate for a cold email. Deterministic, and it runs before every draft.

The anti-fabrication half of this is NOT reimplemented here: `check_truth`,
`check_ai_ness` and `check_confidence` are imported straight from
tools/quality/lint_application.py, so the rule that caught "I use Cursor daily"
in a cover letter catches it in a cold email too, and there is still exactly one
place to fix when a rule changes. A second copy of those checks would drift
within a month, and the copy that drifted would be the one guarding the emails
going to firms they most wants to work for.

What this adds is the part specific to cold email, where the failure modes are
different from a cover letter's:

  ENVELOPE       front matter must carry `to:` and `subject:`, and every
                 `attach:` path must exist. A draft is built from this block, so
                 a typo here is a mail to nobody.
  LENGTH         180 words, 100 for a follow-up. A cold email is read in a gap
                 between two meetings; past a screenful it is archived unread,
                 and length is the one variable entirely within their control.
  ONE LINK       exactly one. A mail with three links reads as a newsletter and
                 gets filed as one.
  PERSONAL       the firm's name (or the contact's) must appear in the body. The
                 whole premise of this channel over a job board is that the mail
                 could only have been written to THEM; a body that would read
                 identically to fifty firms is a mailshot with extra steps.
  OPENERS        "I hope this email finds you well" and its relatives. They are
                 the tell that a template wrote it.

    python tools/outreach/lint_email.py --target data/outreach/Crossworks
    python tools/outreach/lint_email.py --file data/outreach/Crossworks/email.md --company Crossworks
    python tools/outreach/lint_email.py --target data/outreach/Crossworks --followup

Offline and fast: no network, no credentials. The recipient-matches-the-row
check needs the sheet, so it lives in create_draft.py, which is loading that row
anyway.

Exit: 0 PASS, 1 FAIL, 2 no such file.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(_REPO / "tools" / "quality"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _cli import EXIT_NO, EXIT_OK, EXIT_USAGE, die, run  # noqa: E402
from _gmail import parse_email_md, word_count  # noqa: E402
from lint_application import (canonical_corpus, check_ai_ness,  # noqa: E402
                              check_confidence, check_truth, learning_terms)

EMAIL_FILENAME = "email.md"
RESEARCH_FILENAME = "research.md"

MAX_WORDS = 180
MAX_WORDS_FOLLOWUP = 100
MAX_SUBJECT = 70

BANNED_OPENERS = [
    r"I hope (this|the) (email|message|note) finds you well",
    r"I hope (you are|you're) (doing )?well",
    r"To whom it may concern",
    r"Dear Sir(/| or )Madam",
    r"I am writing to (you )?(express|enquire|apply|introduce)",
    r"I am reaching out to",
    r"My name is .{0,40} and I am (a|an|currently)",
    r"I came across your (website|practice|studio|firm) and",
]

# A subject that fakes a prior thread. It gets opened once and remembered as a
# trick, which is a bad trade for one open.
FAKE_THREAD = [r"^\s*(re|fwd|fw)\s*:", r"^\s*\[?(re|fwd)\]?\s"]

_URL_RE = re.compile(r"https?://[^\s<>)\]]+")


def check_envelope(meta: dict, *, repo: Path = _REPO) -> list[str]:
    issues = []
    to = str(meta.get("to") or "").strip()
    if not to:
        issues.append("ENVELOPE: no `to:` in the front matter.")
    elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", to):
        issues.append(f"ENVELOPE: `to: {to}` is not an email address.")
    subject = str(meta.get("subject") or "").strip()
    if not subject:
        issues.append("ENVELOPE: no `subject:` in the front matter.")
    else:
        if len(subject) > MAX_SUBJECT:
            issues.append(f"ENVELOPE: subject is {len(subject)} chars (max "
                          f"{MAX_SUBJECT}); it will be truncated on a phone.")
        for pat in FAKE_THREAD:
            if re.search(pat, subject, re.I):
                issues.append(f"ENVELOPE: subject fakes a reply ({subject!r}). "
                              f"Open honestly.")
                break
    attach = meta.get("attach") or []
    if isinstance(attach, str):
        attach = [attach]
    for a in attach:
        p = Path(a)
        if not (p if p.is_absolute() else repo / p).is_file():
            issues.append(f"ENVELOPE: attachment does not exist: {a}")
    return issues


def check_shape(body: str, *, followup: bool = False) -> list[str]:
    issues = []
    cap = MAX_WORDS_FOLLOWUP if followup else MAX_WORDS
    n = word_count(body)
    if n > cap:
        issues.append(f"LENGTH: {n} words (max {cap}"
                      f"{' for a follow-up' if followup else ''}). Cut a "
                      f"paragraph; do not compress the sentences.")
    links = _URL_RE.findall(body)
    if len(links) > 1:
        issues.append(f"ONE LINK: {len(links)} links ({', '.join(l[:40] for l in links[:3])}). "
                      f"Keep the demo; drop the rest.")
    if not links and not followup:
        issues.append("ONE LINK: no link at all. The demo IS the pitch in this "
                      "channel; without it this is just a letter.")
    for pat in BANNED_OPENERS:
        m = re.search(pat, body, re.I)
        if m:
            issues.append(f"OPENER: {m.group(0)!r} is template boilerplate. Open "
                          f"with something true about THEM.")
    return issues


def check_personal(body: str, company: str, contact: str = "") -> list[str]:
    """The body must name the firm or the person. Anti-mailshot."""
    if not company and not contact:
        return []
    low = body.lower()
    if contact and contact.split()[0].lower() in low:
        return []
    # Match on the distinctive words of the name, so "Fairhaven Studio" is satisfied
    # by "Fairhaven" and a firm is not failed for dropping a legal suffix.
    tokens = [t for t in re.findall(r"[a-z0-9]+", (company or "").lower())
              if len(t) > 3 and t not in {"studio", "studios", "architects",
                                          "architecture", "design", "designs",
                                          "partners", "associates", "limited", "group"}]
    if not tokens or any(t in low for t in tokens):
        return []
    # The target list's `name` is a dedup key, and a dedup key routinely squashes a
    # space the firm's own name has ("Halliwellsearch" for a practice that writes
    # itself "Halliwell Search"). Comparing on the squashed form of BOTH sides
    # keeps that off the prose: without it the gate fails a correctly written
    # email and the only way to green it is to misspell the recipient's name in
    # the body, which is the exact opposite of what this check is for.
    squash = lambda s: re.sub(r"[^a-z0-9]+", "", s.lower())  # noqa: E731
    if squash(company) and squash(company) in squash(body):
        return []
    return [f"PERSONAL: the body never names {company!r} or the contact. If this "
            f"email would read the same sent to any other firm, it is a mailshot."]


def check_grounding(body: str, research: str) -> list[str]:
    """Advisory: does a research file exist to back the firm-specific claims?

    Deliberately weak. Judging WHICH sentence needs evidence is the agent's job,
    not a regex's; what a tool can usefully say is "you wrote specifics and there
    is no research file at all", which is the case worth catching.
    """
    if research.strip():
        return []
    if len(_URL_RE.sub("", body).split()) < 40:
        return []
    return [f"GROUNDING: no {RESEARCH_FILENAME} beside this email. The specifics in "
            f"it are unverifiable, and a wrong specific is worse than a generic "
            f"email. Write the research file first."]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--target", type=Path,
                    help=f"a data/outreach/<Company>/ directory holding {EMAIL_FILENAME}")
    ap.add_argument("--file", type=Path, help=f"lint one {EMAIL_FILENAME} directly")
    ap.add_argument("--company", help="firm name for the personalisation check "
                                      "(default: the target directory's name)")
    ap.add_argument("--followup", action="store_true",
                    help="tighter word cap; a follow-up may carry no new link")
    ap.add_argument("--strict", action="store_true",
                    help="fail on advisories too")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if bool(args.target) == bool(args.file):
        die("pass either --target <dir> or --file <email.md>", EXIT_USAGE)

    if args.target:
        if not args.target.is_dir():
            print(f"  error: --target is not a directory: {args.target}", file=sys.stderr)
            return EXIT_USAGE
        path = args.target / EMAIL_FILENAME
        research = args.target / RESEARCH_FILENAME
        company = args.company or args.target.name.replace("_", " ")
    else:
        path = args.file
        research = path.parent / RESEARCH_FILENAME
        company = args.company or path.parent.name.replace("_", " ")

    if not path.is_file():
        print(f"  error: no {path}", file=sys.stderr)
        return EXIT_USAGE

    meta, body = parse_email_md(path.read_text(encoding="utf-8"))
    research_text = research.read_text(encoding="utf-8") if research.is_file() else ""

    issues = check_envelope(meta)
    issues += check_shape(body, followup=args.followup)
    issues += check_personal(body, company, str(meta.get("contact") or ""))
    # The imported gates. TRUTH is hard here for the same reason it is hard on a
    # cover letter: a cold email is a pure claim document.
    issues += check_truth({path.name: body}, canonical_corpus(), learning_terms())
    issues += check_ai_ness(body)
    issues += check_confidence(body)

    advisories = check_grounding(body, research_text)

    if args.json:
        print(json.dumps({"file": str(path), "words": word_count(body),
                          "issues": issues, "advisories": advisories,
                          "pass": not issues}, indent=2))
        return EXIT_NO if issues or (args.strict and advisories) else EXIT_OK

    print(f"lint_email — {path.parent.name}/{path.name}")
    print("=" * 62)
    print(f"  to       {meta.get('to') or '(none)'}")
    print(f"  subject  {meta.get('subject') or '(none)'}")
    print(f"  words    {word_count(body)}"
          f"  (max {MAX_WORDS_FOLLOWUP if args.followup else MAX_WORDS})")
    print()
    for i in issues:
        print(f"  ! {i}")
    for a in advisories:
        print(f"  ? {a}")
    if not issues and not advisories:
        print("  envelope / length / personalisation / truth / tone: clean")
    print()
    if issues:
        print(f"  FAIL: {len(issues)} issue(s). Fix before drafting.")
        return EXIT_NO
    if args.strict and advisories:
        print("  FAIL (strict).")
        return EXIT_NO
    print("  PASS")
    return EXIT_OK


if __name__ == "__main__":
    run(main)
