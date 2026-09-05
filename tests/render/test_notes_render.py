"""Tests for tools/render_notes_pdf.py.

The prep docs used to go through the letter renderer, which has no concept of a
heading, a bullet or a block quote, so they reached the PDF with their markdown
syntax printed and with bold split across line wraps. These pin the constructs the
prep docs actually contain.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import render_notes_pdf as N  # noqa: E402


def test_headings_become_tags_not_hashes():
    html = N.parse("# Title\n\n## Section\n\n### Story A\n")
    assert "<h1>Title</h1>" in html
    assert "<h2>Section</h2>" in html
    assert "<h3>Story A</h3>" in html
    assert "#" not in html


def test_wrapped_paragraph_is_joined_so_bold_survives():
    html = N.parse("They are grading **whether the reasoning\nwould still be sound**.\n")
    assert "<strong>whether the reasoning would still be sound</strong>" in html
    assert "*" not in html


def test_bullets_become_a_list_and_wrapped_bullets_stay_in_their_item():
    html = N.parse("- first item that runs\n  onto a second line\n- second item\n")
    assert html.count("<li>") == 2
    assert "<li>first item that runs onto a second line</li>" in html
    assert "-" not in html.replace("<li>", "").replace("</li>", "")


def test_block_quote_becomes_a_quote_not_a_greater_than_sign():
    html = N.parse("> A merchant may recommend.\n> A merchant may not consent.\n")
    assert "<blockquote>" in html
    assert "A merchant may recommend. A merchant may not consent." in html
    assert "&gt;" not in html and ">" in html  # tags only, no literal marker


def test_table_rows_render_as_a_table_with_a_header():
    html = N.parse("| Period | Role |\n|---|---|\n| 2013 | Credit Risk |\n")
    assert "<th>Period</th>" in html
    assert "<td>Credit Risk</td>" in html
    assert "|" not in html


def test_numbered_list_keeps_its_order_semantics():
    html = N.parse("1. Signpost\n2. Name what you rejected\n")
    assert "<ol>" in html and html.count("<li>") == 2


def test_bold_wrapping_onto_a_bullets_second_line_survives():
    """The real shape from the prep: a quoted, bolded achievement that wraps."""
    html = N.parse('- **"Delivered a 50% productivity improvement\n'
                   '  through AI coding assistants."**\n')
    assert ("<li><strong>&quot;Delivered a 50% productivity improvement "
            "through AI coding assistants.&quot;</strong></li>") in html
    assert "*" not in html
