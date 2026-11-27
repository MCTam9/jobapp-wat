#!/usr/bin/env python3
"""
render_cv_docx.py — Render a CV markdown master into a styled Word .docx.

Sibling to render_cv_pdf.py: same CV-flavoured markdown dialect, same visual
structure (name / title / contact / rule / ## sections / ### jobs + meta /
bullets), emitted as a native Word document so recruiters/agencies who ask for
"CV as a Word doc" get an editable file instead of a PDF.

Usage:
    python tools/render_cv_docx.py output/2_active/Northgate_AIDeploymentStrategist/CV.md
    python tools/render_cv_docx.py output/CV_Master_Tech.md -o output/CV_Tech.docx

Markdown dialect (identical to render_cv_pdf.py):
  # Name                         -> name letterhead
  **Title**                      -> role/title line
  contact line(s)                -> grey contact meta (segments split on '/')
  ---                            -> horizontal rule, ends the header block
  ## Section                     -> section heading
  ### Job Title                  -> bold job title; the next non-bullet line is meta
  *italic*                       -> job description (grey italic)
  - bullet                       -> list item; **bold:** lead-ins render bold

No external services; needs python-docx (already in requirements.txt).
"""
import argparse
import sys
import os
import re

# render_cv_docx.py runs as `python tools/render_cv_docx.py`, so tools/ is sys.path[0].
from _cli import EXIT_USAGE, die, run  # noqa: E402
from docx import Document
from docx.shared import Pt, RGBColor, Mm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

GREY = RGBColor(0x8A, 0x8A, 0x8A)
BLACK = RGBColor(0x1A, 0x1A, 0x1A)
INK = RGBColor(0x00, 0x00, 0x00)
FONT = "Helvetica Neue"
# Display face for the name + section headings. The PDF uses 'Color Basic', but a
# .docx is emailed and rendered on the recipient's machine, which won't have a
# custom font installed — so a Word CV defaults to the portable FONT and only uses
# a display face when CV_DISPLAY_FONT_NAME names one the recipient is known to have.
NAME_FONT = os.environ.get("CV_DISPLAY_FONT_NAME", FONT)


def _set_font(run, name=FONT):
    run.font.name = name
    # Ensure the East-Asian/complex-script slots also use the face so Word honours it.
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs"):
        rfonts.set(qn(attr), name)


def _add_runs(paragraph, text, size, color=BLACK, bold=False):
    """Add text to a paragraph, rendering **bold** spans as bold runs."""
    for i, part in enumerate(re.split(r"\*\*(.+?)\*\*", text)):
        if part == "":
            continue
        run = paragraph.add_run(part)
        run.font.size = Pt(size)
        run.font.color.rgb = color
        run.bold = bold or (i % 2 == 1)  # odd indices are the captured **bold** groups
        _set_font(run)


def _tight(paragraph, before=0, after=2, line=1.12):
    pf = paragraph.paragraph_format
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    pf.line_spacing = line


def _bottom_border(paragraph):
    """Draw a hairline rule under a paragraph (used for the header '---')."""
    p = paragraph._p
    pPr = p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), "C8C8C8")
    borders.append(bottom)
    pPr.append(borders)


def render(md_path, docx_path):
    with open(md_path, "r", encoding="utf-8") as f:
        lines = f.read().splitlines()

    doc = Document()
    # Compact A4 with the same margins as the PDF (@page 9.5/14/8/14 mm).
    sec = doc.sections[0]
    sec.page_height = Mm(297)
    sec.page_width = Mm(210)
    sec.top_margin = Mm(9.5)
    sec.bottom_margin = Mm(8)
    sec.left_margin = Mm(14)
    sec.right_margin = Mm(14)
    style = doc.styles["Normal"]
    style.font.name = FONT
    style.font.size = Pt(9.1)

    n = len(lines)
    i = 0
    header_done = False
    while i < n:
        line = lines[i].strip()
        i += 1
        if not line:
            continue

        if not header_done:
            if line.startswith("# "):
                p = doc.add_paragraph()
                _tight(p, after=1)
                run = p.add_run(line[2:].strip().upper())
                run.font.size = Pt(23)
                run.font.color.rgb = INK
                _set_font(run, NAME_FONT)
                continue
            m = re.fullmatch(r"\*\*(.+?)\*\*", line)
            if m:
                p = doc.add_paragraph()
                _tight(p, after=4)
                run = p.add_run(m.group(1).upper())
                run.font.size = Pt(10.5)
                run.bold = True
                run.font.color.rgb = INK
                _set_font(run)
                continue
            if line == "---":
                p = doc.add_paragraph()
                _tight(p, before=0, after=4)
                _bottom_border(p)
                header_done = True
                continue
            # contact line
            p = doc.add_paragraph()
            _tight(p, after=1)
            run = p.add_run(line)
            run.font.size = Pt(8.4)
            run.font.color.rgb = GREY
            _set_font(run)
            continue

        # body
        if line == "---":
            continue
        if line.startswith("## "):
            p = doc.add_paragraph()
            _tight(p, before=8, after=3)
            run = p.add_run(line[3:].strip())
            run.font.size = Pt(12)
            run.font.color.rgb = INK
            _set_font(run, NAME_FONT)
            continue
        if line.startswith("### "):
            p = doc.add_paragraph()
            _tight(p, before=6, after=0)
            run = p.add_run(line[4:].strip())
            run.font.size = Pt(9.6)
            run.bold = True
            run.font.color.rgb = BLACK
            _set_font(run)
            # optional meta line directly after
            nxt = lines[i].strip() if i < n else ""
            if nxt and not nxt.startswith(("-", "#", "*", "---")):
                mp = doc.add_paragraph()
                _tight(mp, before=1, after=0)
                mrun = mp.add_run(nxt)
                mrun.font.size = Pt(8.4)
                mrun.font.color.rgb = GREY
                _set_font(mrun)
                i += 1
            continue
        m = re.fullmatch(r"\*(.+?)\*", line)
        if m:
            p = doc.add_paragraph()
            _tight(p, before=1, after=0)
            run = p.add_run(m.group(1))
            run.font.size = Pt(8.6)
            run.italic = True
            run.font.color.rgb = GREY
            _set_font(run)
            continue
        if line.startswith("- "):
            p = doc.add_paragraph(style="List Bullet")
            _tight(p, before=0, after=2.8)
            _add_runs(p, line[2:].strip(), 8.8)
            continue
        # plain paragraph
        p = doc.add_paragraph()
        _tight(p, before=2, after=2)
        _add_runs(p, line, 9.1)

    doc.save(docx_path)
    return docx_path


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("md", nargs="+", help="CV markdown file(s) to render")
    ap.add_argument("--output", "--out", "-o", dest="output", default=None,
                    help="write here (default: alongside the input, with .docx)")
    return ap


def main() -> int:
    args = build_parser().parse_args()
    if args.output and len(args.md) > 1:
        die(f"--output takes one input, got {len(args.md)}; "
            f"rendering them all to one path would keep only the last", EXIT_USAGE)
    for md in args.md:
        if not os.path.exists(md):
            die(f"input not found: {md}", EXIT_USAGE)
        docx_path = args.output if args.output else os.path.splitext(md)[0] + ".docx"
        render(md, docx_path)
        print(f"rendered  {md}  ->  {docx_path}")
    return 0


if __name__ == "__main__":
    run(main)
