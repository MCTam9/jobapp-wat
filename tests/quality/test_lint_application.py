"""Unit tests for the writing-quality gate (tools/quality/lint_application.py).

The pure checks are tested against synthetic documents, so a regression in the gate
fails HERE rather than by letting another fabrication reach a submitted application.
Fit measurement is excluded: it shells out to Chrome and is covered by live use.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "quality"))

import lint_application as L  # noqa: E402


# --------------------------------------------------------------------------- #
# TRUTH — the check that would have caught Cursor, the AWS certification and OpenAI
# --------------------------------------------------------------------------- #
def test_truth_flags_tech_absent_from_canon():
    docs = {"CV.md": "I use Cursor daily and deploy on AWS."}
    canon = "python react next.js claude code gemini vercel"
    issues = L.check_truth(docs, canon)
    joined = " ".join(issues)
    assert "Cursor" in joined and "AWS" in joined
    assert all(i.startswith("TRUTH:") for i in issues)


def test_truth_passes_when_evidenced():
    docs = {"CV.md": "I build with React, Next.js and Claude Code."}
    canon = "react next.js claude code python"
    assert L.check_truth(docs, canon) == []


def test_truth_is_word_bounded_not_substring():
    # 'React' must not be satisfied by, nor flagged from, an unrelated longer word
    docs = {"CV.md": "The reaction was positive."}
    assert L.check_truth(docs, "python") == []


def test_truth_catches_openai_specifically():
    # The real 31/07/2026 case: OpenAI claimed across 20 files, never used.
    docs = {"CV.md": "LLM applications against the OpenAI and Anthropic APIs."}
    canon = "anthropic claude gemini python"
    assert any("OpenAI" in i for i in L.check_truth(docs, canon))


# --------------------------------------------------------------------------- #
# AI-NESS
# --------------------------------------------------------------------------- #
def test_em_dash_is_flagged():
    issues = L.check_ai_ness("A sentence — with an em-dash.")
    assert any("em-dash" in i for i in issues)


def test_en_dash_numeric_range_is_allowed():
    issues = L.check_ai_ness("It cut a 2–3 day process to 20 minutes.")
    assert not any("em-dash" in i for i in issues)


def test_aphoristic_closer_flagged():
    issues = L.check_ai_ness("The broader lesson I took from it is that shipping is the start.")
    assert any("aphoristic closer" in i for i in issues)


def test_mirror_jd_opener_flagged():
    issues = L.check_ai_ness("You are looking for someone hands-on. That is exactly the work I do.")
    assert any("mirror-the-JD" in i for i in issues)


def test_clean_letter_has_no_ai_ness_issues():
    assert L.check_ai_ness("I built the pipeline in Python. It runs in production.") == []


# --------------------------------------------------------------------------- #
# CONFIDENCE
# --------------------------------------------------------------------------- #
def test_gap_confession_flagged():
    issues = L.check_confidence("I am keen to work under the guidance of senior engineers.")
    assert any("gap confession" in i for i in issues)


def test_currently_extending_flagged_in_letter():
    # The invented "Currently extending: AWS certification" class of claim.
    issues = L.check_confidence("Currently extending into cloud certification.")
    assert any("gap confession" in i for i in issues)


def test_hedge_flagged():
    issues = L.check_confidence("I would welcome the chance to discuss the role.")
    assert any("hedge" in i for i in issues)


def test_confident_letter_passes():
    assert L.check_confidence("I built it and I keep it running. I'd like to walk you through it.") == []


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def test_strip_markdown_drops_headings_and_bold_leadins():
    out = L.strip_markdown("# NAME\n\n---\n\n**Lead-in:** body text here")
    assert "NAME" not in out and "Lead-in" not in out and "body text here" in out


def test_jd_match_reports_covered_and_missing():
    docs = {"CV.md": "Python SQL retrieval augmented generation agent workflows"}
    jd = ("Strong Python and SQL across data pipelines and retrieval workflows\n"
          "Experience deploying Kubernetes clusters at scale in production\n")
    covered, missing = L.check_jd_match(docs, jd)
    assert any("Python" in c for c in covered)
    assert any("Kubernetes" in m for m in missing)


# --------------------------------------------------------------------------- #
# Multi-letter packages — a package may hold one letter per employer
# (CoverLetter_BailyGarner.md, CoverLetter_POD.md). Matching only the exact name
# "CoverLetter.md" skipped them entirely, and a hedge shipped in one unchecked.
# --------------------------------------------------------------------------- #
def _pkg(tmp_path, files):
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    return tmp_path


def test_every_letter_in_the_package_is_checked(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(L, "measure_fit", lambda p: (1, 1.0))
    monkeypatch.setattr(L, "canonical_corpus", lambda: "python rhino grasshopper")
    _pkg(tmp_path, {
        "CV.md": "Rhino and Grasshopper work.",
        "CoverLetter_Clean.md": "I built the thing in Rhino.",
        "CoverLetter_Hedged.md": "I would welcome the chance to discuss the role.",
    })
    monkeypatch.setattr(sys, "argv", ["lint", "--package", str(tmp_path)])
    rc = L.main()
    out = capsys.readouterr().out
    assert rc == 1, "a hedge in a per-employer letter must still fail the gate"
    assert "CoverLetter_Hedged.md" in out, "the failing letter must be named"


def test_letter_filename_is_appended_not_prepended(tmp_path, monkeypatch, capsys):
    """The hard-fail test keys off the CATEGORY prefix, so prefixing the filename
    would silently downgrade a CONFIDENCE failure to advisory."""
    monkeypatch.setattr(L, "measure_fit", lambda p: (1, 1.0))
    monkeypatch.setattr(L, "canonical_corpus", lambda: "python")
    _pkg(tmp_path, {
        "CV.md": "Python work.",
        "CoverLetter_A.md": "Straightforward Python delivery.",
        "CoverLetter_B.md": "I would welcome the chance to discuss this.",
    })
    monkeypatch.setattr(sys, "argv", ["lint", "--package", str(tmp_path)])
    L.main()
    line = next(l for l in capsys.readouterr().out.splitlines() if "hedge" in l)
    assert line.strip().startswith("! CONFIDENCE:")


def test_single_letter_message_is_unchanged(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(L, "measure_fit", lambda p: (1, 1.0))
    monkeypatch.setattr(L, "canonical_corpus", lambda: "python")
    _pkg(tmp_path, {"CV.md": "Python.", "CoverLetter.md": "I would welcome the chance."})
    monkeypatch.setattr(sys, "argv", ["lint", "--package", str(tmp_path)])
    L.main()
    assert "[CoverLetter.md]" not in capsys.readouterr().out
