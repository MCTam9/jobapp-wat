"""Tests for the inline markdown that reaches every rendered PDF.

Why these exist (2026-09-02): `inline()` handled **bold** and nothing else, so a
`*phrase*` written inside a bullet arrived in the PDF with its asterisks printed
literally. Nothing failed, nothing warned, and the only way to notice was to open
the render and read it. These pin both markers and the escaping around them.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from _render_common import inline  # noqa: E402


def test_bold_becomes_strong():
    assert inline("a **b** c") == "a <strong>b</strong> c"


def test_italic_becomes_em_and_leaves_no_asterisks():
    out = inline("say it *slowly* now")
    assert out == "say it <em>slowly</em> now"
    assert "*" not in out, "a literal asterisk in the PDF is the bug this prevents"


def test_bold_and_italic_on_one_line_do_not_collide():
    out = inline("**Structure first:** *I looked at three things.*")
    assert out == ("<strong>Structure first:</strong> "
                   "<em>I looked at three things.</em>")


def test_html_is_still_escaped_first():
    """Markup runs on escaped text, so a stray angle bracket can't inject a tag."""
    out = inline("orders named <script> and **kept**")
    assert "&lt;script&gt;" in out
    assert "<script>" not in out
