#!/usr/bin/env python3
"""
render_cv_pdf.py — Render a CV markdown master into a styled PDF (Helvetica Neue).

Pipeline: parse the CV-flavoured markdown -> semantic HTML -> headless Chrome -> PDF.
No third-party deps; uses the system Google Chrome and the system HelveticaNeue font.

Usage:
    python tools/render_cv_pdf.py output/CV_Master_Tech.md output/CV_Master_PartII.md
    python tools/render_cv_pdf.py output/CV_Master_Tech.md -o output/CV_Tech.pdf

Notes / quirks learned:
  - Chrome flag is --headless=new on current builds; --no-pdf-header-footer kills the
    default date/URL chrome. Page margins come from the CSS @page rule, not Chrome.
  - Contact-line segments still holding a literal "[link]" placeholder are dropped, so
    an un-filled Portfolio/LinkedIn URL never prints. Re-run once the URLs are added.
"""
import argparse
import os
import re
import sys

# Shared markdown->PDF helpers (inline bold, page count, and the auto-fit renderer).
# render_cv_pdf.py runs as `python tools/render_cv_pdf.py`, so tools/ is on sys.path[0].
from _cli import EXIT_USAGE, die, run  # noqa: E402
from _render_common import inline, render_fit  # noqa: E402

# Optional display font for the name letterhead. Set CV_DISPLAY_FONT to an .otf/.ttf
# path to use a custom face; otherwise the name falls back to the sans-serif stack.
_DISPLAY_FONT = os.environ.get("CV_DISPLAY_FONT", "")
_FONT_FACE = (
    f"@font-face {{ font-family: 'Color Basic'; src: url('file://{_DISPLAY_FONT}'); }}\n"
    if _DISPLAY_FONT else ""
)

CSS = _FONT_FACE + """
@page { size: A4; margin: 9.5mm 14mm 8mm 14mm; }
* { box-sizing: border-box; }
html { -webkit-print-color-adjust: exact; }
body {
  font-family: "Helvetica Neue", Helvetica, Arial, sans-serif;
  color: #1a1a1a;
  font-size: 9.1pt;
  line-height: 1.28;
  margin: 0;
}
.name {
  font-family: 'Color Basic', "Helvetica Neue", sans-serif;
  text-align: left;
  font-size: 23pt;
  font-weight: normal;
  letter-spacing: normal;
  text-transform: uppercase;
  color: #000;
  margin: 0 0 2pt 0;
}
.title {
  font-family: "Helvetica Neue", Helvetica, Arial, sans-serif;
  text-align: left;
  font-size: 10.5pt;
  font-weight: 500;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: #000;
  margin: 0 0 5pt 0;
}
.contact {
  text-align: left;
  font-size: 8.4pt;
  color: #8a8a8a;
  margin: 1pt 0;
}
.contact a { color: #8a8a8a; text-decoration: none; }
.rule-top { border: none; height: 0; margin: 4pt 0 0 0; }
h2 {
  font-family: 'Color Basic', "Helvetica Neue", sans-serif;
  font-size: 12pt;
  font-weight: normal;
  letter-spacing: normal;
  text-transform: none;
  color: #000;
  margin: 8pt 0 3.5pt 0;
}
h2:first-of-type { margin-top: 6pt; }
.job { margin: 6pt 0 0 0; }
.job-title { font-size: 9.6pt; font-weight: 700; margin: 0; }
.job-meta { font-size: 8.4pt; color: #8a8a8a; margin: 1pt 0 0 0; }
.job-desc { font-size: 8.6pt; font-style: italic; color: #8a8a8a; margin: 1.5pt 0 0 0; }
p.para { margin: 2pt 0; }
ul { margin: 3pt 0 0 0; padding-left: 13pt; list-style-type: square; }
li { margin: 0 0 2.8pt 0; padding-left: 1pt; }
strong { font-weight: 700; }
.skills li { margin-bottom: 2.8pt; }
"""


def strip_placeholder_contacts(line):
    """Drop 'Label: [link]' segments whose URL is still a placeholder."""
    segs = [s.strip() for s in line.split("·")]
    kept = [s for s in segs if "[" not in s and "]" not in s]
    return " &nbsp;·&nbsp; ".join(inline(s) for s in kept) if kept else None


def parse(md):
    lines = md.splitlines()
    out = []
    i = 0
    n = len(lines)
    # --- header block: name, title, contact lines, up to first '---' ---
    in_ul = False

    def close_ul():
        nonlocal in_ul
        if in_ul:
            out.append("</ul>")
            in_ul = False

    header_done = False
    while i < n:
        raw = lines[i]
        line = raw.strip()
        i += 1
        if not line:
            continue
        if not header_done:
            if line.startswith("# "):
                out.append(f'<div class="name">{inline(line[2:].strip())}</div>')
                continue
            m = re.fullmatch(r"\*\*(.+?)\*\*", line)
            if m:
                out.append(f'<div class="title">{inline(m.group(1))}</div>')
                continue
            if line == "---":
                out.append('<hr class="rule-top">')
                header_done = True
                continue
            # contact line
            c = strip_placeholder_contacts(line)
            if c:
                out.append(f'<div class="contact">{c}</div>')
            continue
        # --- body ---
        if line == "---":
            continue
        if line.startswith("## "):
            close_ul()
            out.append(f"<h2>{inline(line[3:].strip().lower())}</h2>")
            continue
        if line.startswith("### "):
            close_ul()
            out.append('<div class="job">')
            out.append(f'<p class="job-title">{inline(line[4:].strip())}</p>')
            # optional meta line directly after (non-bullet, non-italic, non-header)
            nxt = lines[i].strip() if i < n else ""
            if nxt and not nxt.startswith(("-", "#", "*", "---")):
                out.append(f'<p class="job-meta">{inline(nxt)}</p>')
                i += 1
            out.append("</div>")
            continue
        m = re.fullmatch(r"\*(.+?)\*", line)
        if m:
            close_ul()
            out.append(f'<p class="job-desc">{inline(m.group(1))}</p>')
            continue
        if line.startswith("- "):
            if not in_ul:
                # tag skills lists for slightly looser spacing
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{inline(line[2:].strip())}</li>")
            continue
        # plain paragraph
        close_ul()
        out.append(f'<p class="para">{inline(line)}</p>')
    close_ul()
    return "\n".join(out)


def render(md_path, pdf_path, max_pages: int = 1):
    """Render the CV to `max_pages`, auto-shrinking the type if it would overflow.
    Returns (pages, scale).

    A CV is one page, which is why that is the default. `max_pages` exists so a
    longer document rendered through this stylesheet is not squeezed to the 0.85
    floor chasing a page count it was never meant to hit: small type is the opposite
    of what a document you read under pressure needs. Prep notes and cue cards have
    their own renderer (render_notes_pdf.py) and should use it."""
    with open(md_path, "r", encoding="utf-8") as f:
        body = parse(f.read())
    return render_fit(md_path, pdf_path, css=CSS, body=body, max_pages=max_pages)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("md", nargs="+", help="CV markdown file(s) to render")
    # --output is the canonical spelling across the toolset; -o/--out are kept
    # permanently as aliases so existing habits and saved commands keep working.
    ap.add_argument("--output", "--out", "-o", dest="output", default=None,
                    help="write here (default: alongside the input, with .pdf)")
    ap.add_argument("--max-pages", type=int, default=1, metavar="N",
                    help="how many pages before the type starts shrinking to fit "
                         "(default: 1, because a CV is one page). Prep notes and cue "
                         "cards belong in render_notes_pdf.py instead.")
    return ap


def main() -> int:
    args = build_parser().parse_args()
    if args.max_pages < 1:
        die(f"--max-pages must be at least 1, got {args.max_pages}", EXIT_USAGE)
    if args.output and len(args.md) > 1:
        die(f"--output takes one input, got {len(args.md)}; "
            f"rendering them all to one path would keep only the last",
            EXIT_USAGE)
    for md in args.md:
        if not os.path.exists(md):
            die(f"input not found: {md}", EXIT_USAGE)
        pdf = args.output if args.output else os.path.splitext(md)[0] + ".pdf"
        pages, scale = render(md, pdf, max_pages=args.max_pages)
        note = "" if scale == 1.0 else f" (auto-fit {scale:.3f})"
        if pages and pages > args.max_pages:
            print(f"rendered  {md}  ->  {pdf}   ⚠ {pages} PAGES even at min scale "
                  f"{scale:.3f}, budget is {args.max_pages} — genuinely too long; "
                  f"trim a bullet or a profile line.")
        else:
            print(f"rendered  {md}  ->  {pdf}{note}")
    return 0


if __name__ == "__main__":
    run(main)
