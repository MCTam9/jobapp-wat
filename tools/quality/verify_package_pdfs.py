#!/usr/bin/env python3
"""Verify each package's rendered PDF actually carries THAT package's document.

WHY THIS EXISTS (2026-09-02). Every other gate in this repo reads the MARKDOWN:
lint_application.py checks truth/AI-ness/confidence/JD-match against CV.md and
CoverLetter.md, and its FIT check renders a *throwaway* PDF just to read a scale.
Nothing ever looked at the PDF that actually gets sent. So when `_chrome_print`
wrote its intermediate HTML to a shared `.tmp/<basename>.html` and 13 packages
rendered in parallel, PDFs came out holding OTHER candidates' CVs and passed the
entire gate stack looking perfect: Bridewell's CV.pdf held Charlotte Tilbury's CV,
and an already-SENT architecture package held a Data Scientist CV.

The race is fixed (unique per-render filenames, guarded in tests/render), but the
blind spot was the real defect: a wrong-content PDF was unfalsifiable. This tool
closes it by comparing the rendered artifact against its own source.

Two failure modes, reported separately because they differ in severity:
  * SWAPPED  - the PDF is a different document entirely. Never send it.
  * STALE    - the right document, rendered before the markdown's last edit.
               Re-render; nothing was mixed up.

Exit codes: 0 all good, 1 at least one SWAPPED or STALE, 2 bad usage/unreadable.
"""
from __future__ import annotations

import argparse
import re
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
from _sheets import PACKAGE_STATES, PENDING  # noqa: E402

try:
    from pypdf import PdfReader
except ImportError:  # pragma: no cover
    print("  verify_package_pdfs: pypdf not installed (pip install pypdf)", file=sys.stderr)
    raise SystemExit(2)

DOCS = ("CV", "CoverLetter")
# Below this share of sampled source phrases present in the PDF, the document is a
# DIFFERENT one, not merely an edited one.
#
# CALIBRATED, not guessed (2026-09-02, 302 rendered documents across 155 packages,
# every PDF known-good at the time): coverage ran 58%-100%, median 92%. It never
# reaches 100% because PDF text extraction loses phrases to ligatures, line breaks
# and bullet glyphs, so a high threshold flags healthy packages by the dozen. The
# one genuinely swapped document measured 0%. 0.35 sits in the empty gap between
# those populations. Re-measure if the CV template changes a lot.
SWAP_THRESHOLD = 0.35
# Staleness is NOT a text question: a re-render after a one-word edit is textually
# ~identical. mtime answers it exactly, so it is checked separately and cheaply.


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def pdf_text(p: Path) -> str:
    return "\n".join((pg.extract_text() or "") for pg in PdfReader(str(p)).pages)


def source_phrases(md: str, n: int = 24, size: int = 7) -> list[str]:
    """Evenly-spaced word n-grams from the source, used as presence probes."""
    words = norm(md).split()
    if len(words) < size:
        return [" ".join(words)] if words else []
    step = max(1, (len(words) - size) // n)
    return [" ".join(words[i:i + size]) for i in range(0, len(words) - size, step)][:n]


def check_doc(md_path: Path, pdf_path: Path) -> tuple[str, float, str]:
    """Return (verdict, coverage, detail) for one markdown/PDF pair."""
    try:
        body = pdf_text(pdf_path)
    except Exception as e:
        return "UNREADABLE", 0.0, str(e)
    haystack = norm(body)
    probes = source_phrases(md_path.read_text(encoding="utf-8"))
    if not probes:
        return "EMPTY", 0.0, "source markdown has no prose"
    hits = sum(1 for p in probes if p and p in haystack)
    cov = hits / len(probes)
    if cov < SWAP_THRESHOLD:
        # Name what it IS, so the report says whose document turned up instead.
        lines = [l.strip() for l in body.splitlines() if l.strip()]
        found = lines[1] if len(lines) > 1 else "?"
        return "SWAPPED", cov, f"PDF reads as {found!r}"
    if md_path.stat().st_mtime > pdf_path.stat().st_mtime + 1:
        return "STALE", cov, "markdown edited after the PDF was rendered; re-render"
    return "OK", cov, ""


def iter_packages(roots: list[Path]):
    for root in roots:
        if root.exists():
            yield from sorted(d for d in root.iterdir() if d.is_dir())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--package", type=Path,
                    help="verify ONE package dir (default: every package in every state)")
    ap.add_argument("--pending-only", action="store_true",
                    help="verify only output/1_pending/ (not yet sent)")
    ap.add_argument("--quiet", action="store_true", help="print only problems")
    args = ap.parse_args()

    if args.package:
        pkgs = [args.package]
    else:
        states = (PENDING,) if args.pending_only else PACKAGE_STATES
        roots = [_REPO / "output" / s for s in states]
        pkgs = list(iter_packages(roots))

    problems, checked = [], 0
    for pkg in pkgs:
        for stem in DOCS:
            md, pdf = pkg / f"{stem}.md", pkg / f"{stem}.pdf"
            if not md.exists():
                continue
            if not pdf.exists():
                problems.append((pkg.name, stem, "NO PDF", 0.0, "markdown never rendered"))
                continue
            checked += 1
            verdict, cov, detail = check_doc(md, pdf)
            if verdict != "OK":
                problems.append((pkg.name, stem, verdict, cov, detail))
            elif not args.quiet:
                print(f"  ok        {pkg.name}/{stem}")

    print(f"\n  verified {checked} rendered document(s) in {len(pkgs)} package(s)")
    if not problems:
        print("  every PDF carries its own package's content.")
        return 0

    order = {"SWAPPED": 0, "UNREADABLE": 1, "NO PDF": 2, "STALE": 3, "EMPTY": 4}
    problems.sort(key=lambda p: order.get(p[2], 9))
    for name, stem, verdict, cov, detail in problems:
        print(f"  {verdict:10s} {name}/{stem}  (coverage {cov:.0%})  {detail}")
    swapped = sum(1 for p in problems if p[2] == "SWAPPED")
    if swapped:
        print(f"\n  {swapped} SWAPPED document(s): the PDF is somebody else's. "
              f"Re-render and re-verify before anything is sent.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
