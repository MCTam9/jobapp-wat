#!/usr/bin/env python3
"""
render_letter_pdf.py — Render a cover-letter markdown into a styled PDF (Helvetica Neue).

Same engine as render_cv_pdf.py (system Chrome + system HelveticaNeue), but a letter
layout: roomier leading, a contact letterhead, a small recipient/date block, and
left-aligned prose paragraphs with **bold** lead-ins.

Markdown format expected (CANONICAL: contact lives in the TOP letterhead; the
sign-off is the NAME only):
    # NAME              <- top letterhead, rendered in Color Basic
    contact line(s)     <- email / phone, below the name
    ---
    Recipient line(s) / Company / City
    Dear ...,
    <one paragraph per line, blank line between>
    Yours sincerely,
    NAME                <- sign-off name (contact NOT repeated here)

Contact appears ONCE. If a markdown still carries contact lines below the sign-off
AND a top letterhead, the renderer suppresses the duplicated bottom lines so the
letter can't gain a phantom extra block (a past cause of 2-page overflow). A letter
that overflows one page prints a ⚠ warning (mirrors render_cv_pdf.py).

Usage:
    python tools/render_letter_pdf.py output/CoverLetter_Example_Computational.md
"""
import argparse
import os
import re
import sys

# Shared markdown->PDF helpers (inline bold, page count, and the auto-fit renderer).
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
@page { size: A4; margin: 22mm 22mm 20mm 22mm; }
* { box-sizing: border-box; }
body {
  font-family: "Helvetica Neue", Helvetica, Arial, sans-serif;
  color: #1a1a1a;
  font-size: 10.3pt;
  line-height: 1.55;
  margin: 0;
}
.name { font-family: 'Color Basic', "Helvetica Neue", sans-serif; font-size: 17pt; font-weight: normal; letter-spacing: normal; text-transform: uppercase; color: #000; margin: 0 0 5pt 0; }
.contact { font-size: 8.8pt; color: #8a8a8a; line-height: 1.5; margin: 0; }
.rule { border: none; height: 0; margin: 20pt 0 0 0; }
.meta { font-size: 9.6pt; color: #8a8a8a; line-height: 1.5; margin: 0 0 2pt 0; }
.meta-gap { height: 22pt; }
p { margin: 0 0 15pt 0; }
.signoff { margin-top: 14pt; margin-bottom: 0; }
.sig-name { font-family: "Helvetica Neue", Helvetica, Arial, sans-serif; font-size: 12pt; font-weight: 600; color: #000; margin: 18pt 0 6pt 0; }
.sig-contact { font-size: 8.8pt; color: #8a8a8a; line-height: 1.5; margin: 0; }
strong { font-weight: 700; }
"""


def parse(md):
    """Letter layout: a small Color Basic name letterhead
    with contact lines below it (`# NAME` + contacts + `---`), then the recipient
    block, the letter, and a Helvetica Neue signature."""
    lines = md.splitlines()
    out = []
    i, n = 0, len(lines)
    # Contact strings seen in the top letterhead, so we can suppress a duplicate
    # copy under the sign-off (which would otherwise render an extra block and can
    # push the letter onto a 2nd page).
    letterhead_contacts: set[str] = set()

    def _norm(s: str) -> str:
        return re.sub(r"[^a-z0-9]", "", s.lower())

    while i < n and not lines[i].strip():
        i += 1
    # top letterhead: name (Color Basic) + contact lines until the '---' divider
    if i < n and lines[i].startswith("# "):
        out.append(f'<div class="name">{inline(lines[i][2:].strip())}</div>')
        i += 1
        while i < n and lines[i].strip() != "---":
            if lines[i].strip():
                out.append(f'<div class="contact">{inline(lines[i].strip())}</div>')
                # Split "London / email / phone" into tokens for per-line dedup below.
                for tok in re.split(r"\s*/\s*", lines[i].strip()):
                    if _norm(tok):
                        letterhead_contacts.add(_norm(tok))
            i += 1
        if i < n and lines[i].strip() == "---":
            out.append('<hr class="rule">')
            i += 1
    # meta block: recipient / company / city, up to the salutation ("Dear ...")
    meta = []
    while i < n and not lines[i].strip().lower().startswith("dear"):
        if lines[i].strip():
            meta.append(inline(lines[i].strip()))
        i += 1
    for m in meta:
        out.append(f'<div class="meta">{m}</div>')
    if meta:
        out.append('<div class="meta-gap"></div>')
    # body: paragraphs until the sign-off; the two lines after it are the name
    # (Color Basic) and the contact line (below the name).
    #
    # A paragraph is a RUN of non-blank lines, joined, with blank lines as the
    # separator. A letter written one-line-per-paragraph is unaffected. It matters for
    # hard-wrapped sources (the call prep notes), where line-per-paragraph split every
    # sentence AND left `**bold**` spanning a wrap unmatched, printing literal
    # asterisks into the PDF. Grouping stops at the sign-off, because the name and
    # contact lines under it are adjacent by design and must stay separate.
    body: list[str] = []
    buf: list[str] = []
    signoff_seen = False
    for raw in lines[i:]:
        line = raw.strip()
        if signoff_seen:
            if line:
                body.append(line)
            continue
        if not line:
            if buf:
                body.append(" ".join(buf))
                buf = []
            continue
        if line.lower().startswith("yours "):
            if buf:
                body.append(" ".join(buf))
                buf = []
            body.append(line)
            signoff_seen = True
            continue
        buf.append(line)
    if buf:
        body.append(" ".join(buf))
    k = 0
    while k < len(body):
        para = body[k]
        if para.lower().startswith("yours "):
            out.append(f'<p class="signoff">{inline(para)}</p>')
            if k + 1 < len(body):
                out.append(f'<div class="sig-name">{inline(body[k + 1])}</div>')
            # Lines after the name are contact lines — but only render those NOT
            # already shown in the top letterhead (canonical is name-only here).
            for contact in body[k + 2:]:
                if _norm(contact) in letterhead_contacts:
                    continue
                out.append(f'<div class="sig-contact">{inline(contact)}</div>')
            break
        out.append(f"<p>{inline(para)}</p>")
        k += 1
    return "\n".join(out)


def render(md_path, pdf_path):
    """Render the letter to one page, auto-shrinking the type if it would overflow.
    Returns (pages, scale)."""
    with open(md_path, "r", encoding="utf-8") as f:
        body = parse(f.read())
    return render_fit(md_path, pdf_path, css=CSS, body=body)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("md", nargs="+", help="cover-letter markdown file(s) to render")
    # This tool had NO output flag at all while its sibling render_cv_pdf.py did,
    # so inferring symmetry got you a FileNotFoundError on '-o'.
    ap.add_argument("--output", "--out", "-o", dest="output", default=None,
                    help="write here (default: alongside the input, with .pdf)")
    return ap


def main() -> int:
    args = build_parser().parse_args()
    if args.output and len(args.md) > 1:
        die(f"--output takes one input, got {len(args.md)}; "
            f"rendering them all to one path would keep only the last", EXIT_USAGE)
    for md in args.md:
        if not os.path.exists(md):
            die(f"input not found: {md}", EXIT_USAGE)
        pdf = args.output if args.output else os.path.splitext(md)[0] + ".pdf"
        pages, scale = render(md, pdf)
        note = "" if scale == 1.0 else f" (auto-fit {scale:.3f})"
        if pages and pages > 1:
            print(f"rendered  {md}  ->  {pdf}   ⚠ {pages} PAGES even at min scale "
                  f"{scale:.3f} — genuinely too long; tighten a paragraph.")
        else:
            print(f"rendered  {md}  ->  {pdf}{note}")
    return 0


if __name__ == "__main__":
    run(main)
