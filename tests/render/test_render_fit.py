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

# A committed CV of realistic near-page length. This used to read the owner's real
# master CVs out of the gitignored output/ tree, which meant the render tests could
# not run on a clone AND false-failed whenever a real CV was edited — a content
# change looked like a renderer regression.
FIXTURE_CV = Path(__file__).parent / "fixtures" / "cv_master_example.md"


@chrome_only
def test_a_full_length_cv_renders_one_page_unscaled(tmp_path):
    pdf = tmp_path / "fixture_cv.pdf"
    pages, scale = cv.render(str(FIXTURE_CV), str(pdf))
    assert pages == 1
    assert scale == 1.0            # a real-length CV fits without shrinking


@chrome_only
@pytest.mark.owner
@pytest.mark.parametrize("master", ["CV_Master_Tech.md", "CV_Master_PartII.md"])
def test_the_real_masters_still_render_one_page(master):
    """The owner's actual masters, which live in the gitignored output/ tree.
    Deselected by default; run with `python -m pytest -m owner`."""
    md = ROOT / "output" / master
    if not md.exists():
        pytest.skip(f"{master} not present (gitignored)")
    pages, scale = cv.render(str(md), str(tmp_pdf_for(master)))
    assert pages == 1
    assert scale == 1.0


def tmp_pdf_for(master: str) -> Path:
    return ROOT / ".tmp" / master.replace(".md", "_test.pdf")


@chrome_only
def test_overlong_cv_autofits_to_one_page(tmp_path):
    # A realistic near-overflow: the fixture CV plus a few extra bullets.
    base = FIXTURE_CV.read_text().splitlines()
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


# ---- concurrency: the temp-HTML collision that shipped another package's CV ----
#
# On 2026-09-02 a batch of 13 packages was tailored in parallel. `_chrome_print`
# wrote its intermediate HTML to `.tmp/<basename>.html`, so every CV.md in the repo
# shared `.tmp/CV.html`: a sibling render overwrote the file between the write and
# Chrome's read. The auto-fit scale jittered 0.85-1.00 on unchanged input, and worse,
# PDFs were produced carrying ANOTHER package's content (Bridewell's CV.pdf held
# Charlotte Tilbury's CV; an already-sent ECD Architects package held a Data Scientist
# CV). A wrong-content PDF passes every other gate in this repo, because each one reads
# the markdown rather than the rendered artifact. These guard the filename, which is
# the only thing that made it impossible.

def test_chrome_print_html_path_is_unique_per_call(monkeypatch, tmp_path):
    """Two renders of the SAME basename must never share an intermediate HTML path."""
    seen = []

    def fake_run(cmd, **kwargs):
        html_path = [c for c in cmd if c.startswith("file://")][0]
        seen.append(html_path)
        # Chrome would write the PDF; the caller only needs the file to exist.
        out = [c for c in cmd if c.startswith("--print-to-pdf=")][0].split("=", 1)[1]
        Path(out).write_bytes(b"%PDF-1.4\n")
        class R: returncode = 0
        return R()

    monkeypatch.setattr(rc.subprocess, "run", fake_run)
    rc._chrome_print("<html>A</html>", str(tmp_path / "CV.md"), str(tmp_path / "a.pdf"))
    rc._chrome_print("<html>B</html>", str(tmp_path / "CV.md"), str(tmp_path / "b.pdf"))

    assert len(seen) == 2
    assert seen[0] != seen[1], (
        "two renders of CV.md reused one temp HTML path; a concurrent render can "
        "overwrite it between write and read and ship another package's content")


def test_chrome_print_cleans_up_its_temp_html(monkeypatch, tmp_path):
    """The intermediate HTML is removed, so a stale file can never be served."""
    captured = {}

    def fake_run(cmd, **kwargs):
        captured["path"] = [c for c in cmd if c.startswith("file://")][0][len("file://"):]
        assert Path(captured["path"]).exists(), "HTML must exist while Chrome reads it"
        out = [c for c in cmd if c.startswith("--print-to-pdf=")][0].split("=", 1)[1]
        Path(out).write_bytes(b"%PDF-1.4\n")
        class R: returncode = 0
        return R()

    monkeypatch.setattr(rc.subprocess, "run", fake_run)
    rc._chrome_print("<html>x</html>", str(tmp_path / "CV.md"), str(tmp_path / "o.pdf"))
    assert not Path(captured["path"]).exists(), "temp HTML left behind after render"
