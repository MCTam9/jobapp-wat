"""Tests for how render_letter_pdf groups body lines into paragraphs.

Why (2026-09-02): every non-blank line used to become its own <p>. Real cover
letters are written one line per paragraph, so nobody noticed, but a hard-wrapped
source (the call prep notes) rendered every wrapped line as a separate paragraph
AND left any `**bold**` spanning a line break unmatched, so the PDF printed literal
asterisks. Grouping fixes both, and must NOT disturb the sign-off block, where the
name and contact lines are adjacent on purpose.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

import render_letter_pdf as R  # noqa: E402
from persona import DISPLAY_NAME, FULL_NAME  # noqa: E402


LETTERHEAD = f"# {DISPLAY_NAME}\nLondon, UK / a@b.com\n---\n"


def test_wrapped_bold_survives_the_line_break():
    html = R.parse(LETTERHEAD + "Dear Hiring Team,\n\n"
                   "I built **a schema that seven\nservices read from** last year.\n")
    assert "<strong>a schema that seven services read from</strong>" in html
    assert "*" not in html, "literal asterisks in the PDF are the bug this prevents"


def test_blank_line_still_separates_paragraphs():
    html = R.parse(LETTERHEAD + "Dear Hiring Team,\n\nFirst para.\n\nSecond para.\n")
    assert "<p>First para.</p>" in html
    assert "<p>Second para.</p>" in html


def test_signoff_name_and_contact_stay_separate():
    """The three sign-off lines are adjacent by design; joining them would merge
    the candidate's name into the contact line."""
    html = R.parse(LETTERHEAD + "Dear Hiring Team,\n\nBody.\n\n"
                   f"Yours sincerely,\n{FULL_NAME}\n+44 7700 900123\n")
    assert f'<div class="sig-name">{FULL_NAME}</div>' in html
    assert '<div class="sig-contact">+44 7700 900123</div>' in html
