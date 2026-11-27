#!/usr/bin/env python3
"""Shared rendering helpers for the CV and cover-letter PDF renderers.

Both `render_cv_pdf.py` and `render_letter_pdf.py` print markdown -> semantic HTML ->
headless system Chrome -> A4 PDF. This module holds the pieces they used to duplicate
byte-for-byte (`inline`, `page_count`, the Chrome print call) PLUS the one thing that
was missing entirely: a deterministic **auto-fit** so a CV/letter can never silently
spill onto a 2nd page.

Auto-fit works by scaling every `pt` size in the stylesheet by a single factor `s`
(font sizes, leading-in-pt, pt margins) and re-rendering until the PDF fits one page
or a floor is hit. `pt` is the only unit touched — `@page` margins are in `mm` and
stay fixed, so the printable box is constant and shrinking the type is what buys room.
This reflows for real (unlike CSS transform/zoom), so it is print-accurate.
"""
from __future__ import annotations

import html
import itertools
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _cli import REPO_ROOT  # noqa: E402

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

# Counter behind the per-render temp-HTML filename (see _chrome_print).
_RENDER_SEQ = itertools.count()


def inline(text: str) -> str:
    """Escape HTML, then render **bold** as <strong> and *italic* as <em>.

    Italics are done AFTER bold, so the leftover single `*` can only be an italic
    marker. Before this existed, a `*phrase*` inside a line reached the PDF with its
    asterisks intact: silently wrong, and only visible if you opened the render.

    An italic `*` opens only after a non-word character and closes only before
    one, so an intraword `*` stays literal: `A*A*A*A` is four A* grades, and the
    unanchored pattern italicised one of them on every CV for six weeks.
    """
    text = html.escape(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*(?=\S)(.+?)(?<=\S)\*(?![\w*])", r"<em>\1</em>", text)
    return text


def page_count(pdf_path: str) -> int | None:
    """Rendered PDF page count via pypdf, with a raw-byte fallback; None if unknown.

    NB: do NOT use macOS Spotlight (`mdls kMDItemNumberOfPages`) — its metadata lags
    file writes, so re-rendering the same path returns the *previous* render's count
    and silently misses genuine overflows.
    """
    try:
        from pypdf import PdfReader
        return len(PdfReader(pdf_path).pages)
    except Exception:
        pass
    try:
        with open(pdf_path, "rb") as f:
            data = f.read()
        n = len(re.findall(rb"/Type\s*/Page(?![sX])", data))
        return n or None
    except Exception:
        return None


def scale_css(css: str, s: float) -> str:
    """Multiply every `<number>pt` in the stylesheet by `s` (font sizes, leading,
    pt margins). `mm`/`em`/unitless values are untouched, so `@page` margins and
    `line-height` multipliers stay put while the type shrinks."""
    if s == 1.0:
        return css
    return re.sub(r"(\d*\.?\d+)pt",
                  lambda m: f"{round(float(m.group(1)) * s, 3)}pt", css)


def _chrome_print(doc_html: str, md_path: str, pdf_path: str) -> None:
    """Write the HTML next to the repo `.tmp/` and print it to `pdf_path` via
    headless system Chrome. `--no-pdf-header-footer` kills Chrome's date/URL chrome;
    page margins come from the CSS `@page` rule, not Chrome."""
    # Anchored to the repo, NOT derived from md_path. Two dirnames up landed on
    # output/.tmp for a package but <repo>/.tmp for a root-level master, so the
    # behaviour already disagreed with this function's own docstring. Under the
    # pending/sent layout it would have become output/1_pending/.tmp, dropping a
    # dot-dir into the one folder the human browses on every render and lint.
    tmp_dir = os.path.join(str(REPO_ROOT), ".tmp")
    os.makedirs(tmp_dir, exist_ok=True)
    # UNIQUE per call. The name used to be just the markdown's basename, so every
    # CV.md in the repo shared .tmp/CV.html: two packages rendering at once (batch
    # tailoring, or a lint running beside a render) overwrote each other's HTML
    # between the write and Chrome's read. Symptoms were an auto-fit scale that
    # jittered 0.85-1.00 across identical runs and, worse, a PDF that could carry
    # ANOTHER package's content. Caught 2026-09-02 by diffing .tmp/CV.html against
    # the doc just written for it: the file on disk was a different CV entirely.
    stem = os.path.splitext(os.path.basename(md_path))[0]
    html_path = os.path.join(
        tmp_dir, f"{stem}.{os.getpid()}.{next(_RENDER_SEQ)}.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(doc_html)
    try:
        subprocess.run([
            CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_path}", "file://" + html_path,
        ], check=True, capture_output=True)
    finally:
        try:
            os.remove(html_path)
        except OSError:
            pass


def render_fit(md_path: str, pdf_path: str, *, css: str, body: str,
               max_pages: int = 1, floor: float = 0.85, step: float = 0.025):
    """Render `body` under `css`, shrinking the pt-scale until the PDF fits
    `max_pages` (or the `floor` scale is reached). Returns `(pages, scale)`.

    Deterministic: at most `ceil((1-floor)/step)` Chrome renders (~7). A result with
    `scale == floor` and `pages > max_pages` means the content is genuinely too long
    and needs trimming — the caller should warn."""
    s = 1.0
    pages = None
    while True:
        doc = ("<!doctype html><html><head><meta charset='utf-8'><style>"
               f"{scale_css(css, s)}</style></head><body>{body}</body></html>")
        _chrome_print(doc, md_path, pdf_path)
        pages = page_count(pdf_path)
        if not pages or pages <= max_pages or s <= floor:
            return pages, s
        s = round(s - step, 3)
