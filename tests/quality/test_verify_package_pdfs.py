"""Tests for tools/quality/verify_package_pdfs.py.

The tool exists because a PDF carrying ANOTHER package's CV passed every other gate
in this repo (2026-09-02: parallel renders collided on a shared temp HTML, and an
already-sent architecture package held a Data Scientist CV). These tests pin the
two verdicts that matter: a swapped document is caught, and an ordinary render,
whose extracted text is always lossy, is not called swapped.
"""
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools" / "quality"))

pytest.importorskip("pypdf")
import verify_package_pdfs as v  # noqa: E402


CV_SOURCE = """# MAN CHENG (VINCENT) TAM
**Applied AI Engineer**
London, UK / a@b.com / +44 0000

## EXPERIENCE
### Founder, Torq
- Built Python agents that cut ad-set launch from two to three days to twenty minutes.
- Engineered an eight table PostgreSQL schema consumed by seven Python services.
- Automated deployment with four GitHub Actions workflows and continuous integration.
"""

OTHER_CV = """MAN CHENG (VINCENT) TAM
ARCHITECTURAL ASSISTANT
London, UK / a@b.com / +44 0000
EXPERIENCE
ECADI
Scripted Grasshopper definitions for a masterplan of one hundred thousand square metres.
Produced competition graphics in InDesign and rendered views in V-Ray for review.
"""


def _pkg(tmp_path: Path, md_text: str) -> tuple[Path, Path]:
    md, pdf = tmp_path / "CV.md", tmp_path / "CV.pdf"
    md.write_text(md_text, encoding="utf-8")
    pdf.write_bytes(b"%PDF-1.4\n")
    return md, pdf


def test_swapped_document_is_caught(tmp_path, monkeypatch):
    """The PDF holds a different package's CV: the failure that shipped."""
    md, pdf = _pkg(tmp_path, CV_SOURCE)
    monkeypatch.setattr(v, "pdf_text", lambda p: OTHER_CV)
    verdict, cov, detail = v.check_doc(md, pdf)
    assert verdict == "SWAPPED", f"got {verdict} at coverage {cov:.0%}"
    assert "ARCHITECTURAL ASSISTANT" in detail, "report must name what the PDF IS"


def test_faithful_render_is_ok_despite_lossy_extraction(tmp_path, monkeypatch):
    """Extraction drops ligatures/line-breaks, so a good PDF never scores 100%.
    Measured over 302 real documents: 58%-100%. It must still read as OK."""
    md, pdf = _pkg(tmp_path, CV_SOURCE)
    lines = CV_SOURCE.splitlines()
    lossy = "\n".join(lines[:-1])          # drop a bullet entirely
    lossy = lossy.replace("eight table", "eight  table")   # spacing noise
    monkeypatch.setattr(v, "pdf_text", lambda p: lossy)
    verdict, cov, _ = v.check_doc(md, pdf)
    assert verdict == "OK", f"false alarm on a good render (coverage {cov:.0%})"


def test_stale_pdf_is_flagged_by_mtime_not_by_text(tmp_path, monkeypatch):
    """A one-word edit is textually invisible, so staleness is an mtime question."""
    md, pdf = _pkg(tmp_path, CV_SOURCE)
    monkeypatch.setattr(v, "pdf_text", lambda p: CV_SOURCE)
    old = time.time() - 600
    os.utime(pdf, (old, old))              # PDF rendered before the markdown edit
    verdict, _, detail = v.check_doc(md, pdf)
    assert verdict == "STALE"
    assert "re-render" in detail


def test_unreadable_pdf_reports_rather_than_raising(tmp_path, monkeypatch):
    md, pdf = _pkg(tmp_path, CV_SOURCE)

    def boom(_):
        raise ValueError("not a PDF")

    monkeypatch.setattr(v, "pdf_text", boom)
    verdict, _, detail = v.check_doc(md, pdf)
    assert verdict == "UNREADABLE"
    assert "not a PDF" in detail
