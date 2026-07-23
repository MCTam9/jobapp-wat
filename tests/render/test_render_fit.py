"""Tests for the CV/letter auto-fit renderer (tools/_render_common.py + the two
render_*_pdf.py front-ends).

Two layers:
  * pure — `scale_css` pt-scaling and `page_count`'s raw-byte fallback (no Chrome);
  * Chrome integration (skipped if system Chrome is absent) — the two master CVs and
    the example letter render to EXACTLY one page, and a deliberately-overlong CV is
    auto-fit down to one page (scale < 1) rather than silently spilling to page 2.
    This is the regression guard for "content keeps leaking onto page 2".
"""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import _render_common as rc  # noqa: E402
import render_cv_pdf as cv   # noqa: E402

CHROME_PRESENT = os.path.exists(rc.CHROME)
chrome_only = pytest.mark.skipif(not CHROME_PRESENT, reason="system Chrome not installed")


# ---- pure unit tests (no Chrome) ----

def test_scale_css_multiplies_only_pt():
    css = "body { font-size: 10pt; line-height: 1.55; } @page { margin: 22mm; }"
    out = rc.scale_css(css, 0.9)
    assert "9.0pt" in out            # 10pt -> 9.0pt
    assert "1.55" in out             # unitless line-height untouched
    assert "22mm" in out             # mm untouched (printable box constant)


def test_scale_css_identity_at_one():
    css = "body { font-size: 9.1pt; }"
    assert rc.scale_css(css, 1.0) == css


def test_scale_css_handles_decimals():
    assert "2.52pt" in rc.scale_css("li { margin: 2.8pt; }", 0.9)


def test_page_count_raw_fallback(tmp_path, monkeypatch):
    # Force the pypdf path to fail so the raw-byte counter is exercised.
    import builtins
    real_import = builtins.__import__

    def _no_pypdf(name, *a, **k):
        if name == "pypdf":
            raise ImportError("blocked for test")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", _no_pypdf)
    pdf = tmp_path / "two.pdf"
    pdf.write_bytes(b"%PDF-1.4\n/Type /Page\n/Type /Page\n/Type /Pages\n%%EOF")
    assert rc.page_count(str(pdf)) == 2   # two /Page objects, /Pages tree node ignored


# ---- Chrome integration (golden one-page) ----

@chrome_only
@pytest.mark.parametrize("master", ["CV_Master_Tech.md", "CV_Master_PartII.md"])
def test_masters_render_one_page_unscaled(master):
    md = ROOT / "output" / master
    pdf = ROOT / ".tmp" / (master.replace(".md", "_test.pdf"))
    pages, scale = cv.render(str(md), str(pdf))
    assert pages == 1
    assert scale == 1.0            # masters fit without shrinking


@chrome_only
def test_overlong_cv_autofits_to_one_page(tmp_path):
    # A realistic near-overflow: the Tech master plus a few extra bullets.
    base = (ROOT / "output" / "CV_Master_Tech.md").read_text().splitlines()
    out, added = [], 0
    for line in base:
        out.append(line)
        if line.startswith("- ") and added < 4:
            out.append("- Engineered an extra retrieval pipeline and evaluation "
                       "harness to benchmark agent output against a held-out set.")
            added += 1
    md = tmp_path / "overlong.md"
    md.write_text("\n".join(out))
    pdf = tmp_path / "overlong.pdf"
    pages, scale = cv.render(str(md), str(pdf))
    assert pages == 1              # auto-fit rescued it
    assert scale < 1.0             # by shrinking, not by luck
