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
import sys
import os
import re
import html
import subprocess

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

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


def inline(text):
    """Escape HTML, then render **bold** as <strong>."""
    text = html.escape(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    return text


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


def _page_count(pdf_path):
    """Rendered PDF page count by reading the PDF directly (pypdf); None if it can't
    be determined. Used to warn when a CV spills past one page.

    NB: do NOT use macOS Spotlight (`mdls kMDItemNumberOfPages`) here — its metadata
    lags file writes, so re-rendering the same path returns the *previous* render's
    page count and silently misses genuine overflows.
    """
    try:
        from pypdf import PdfReader
        return len(PdfReader(pdf_path).pages)
    except Exception:
        pass
    # Fallback with no third-party dep: count page objects in the raw PDF, being
    # careful not to match the /Pages tree node (its "Page" is followed by "s").
    try:
        with open(pdf_path, "rb") as f:
            data = f.read()
        n = len(re.findall(rb"/Type\s*/Page(?![sX])", data))
        return n or None
    except Exception:
        return None


def render(md_path, pdf_path):
    with open(md_path, "r", encoding="utf-8") as f:
        body = parse(f.read())
    doc = f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body>{body}</body></html>"
    tmp_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(md_path))), ".tmp")
    os.makedirs(tmp_dir, exist_ok=True)
    html_path = os.path.join(tmp_dir, os.path.splitext(os.path.basename(md_path))[0] + ".html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(doc)
    subprocess.run([
        CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
        f"--print-to-pdf={pdf_path}", "file://" + html_path,
    ], check=True, capture_output=True)
    return pdf_path


def main(argv):
    args, out = [], None
    it = iter(argv)
    for a in it:
        if a in ("-o", "--out"):
            out = next(it)
        else:
            args.append(a)
    if not args:
        print(__doc__)
        return 1
    for md in args:
        pdf = out if out else os.path.splitext(md)[0] + ".pdf"
        render(md, pdf)
        pages = _page_count(pdf)
        if pages and pages > 1:
            print(f"rendered  {md}  ->  {pdf}   ⚠ {pages} PAGES — a CV must be ONE "
                  f"page; trim content (bullets/profile/education sub-lines).")
        else:
            print(f"rendered  {md}  ->  {pdf}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
