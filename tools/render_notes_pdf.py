#!/usr/bin/env python3
"""Render a markdown NOTES document (call prep, call sheet, cue card) to PDF.

WHY THIS EXISTS (2026-09-02). Prep docs were rendered with `render_letter_pdf.py`,
which is a letter layout: it reads a letterhead, then treats every line up to the
salutation as an address line. A prep doc has no "Dear", so the whole file was
rendered as address lines, one per source line. Headings kept their `###`, bullets
kept their `-`, tables kept their pipes, and any `**bold**` that happened to span a
line break printed its asterisks. Nothing failed; the PDF was just quietly wrong,
and the only way to see it was to open the file.

This renderer understands the subset of markdown these notes actually use:
headings, bullet and numbered lists, block quotes (the spoken lines), tables,
rules, and inline bold/italic/code. Wrapped lines are joined back into their
paragraph, which is what fixes the split bold.

Not a general markdown engine, and deliberately so: no nested lists, no images, no
links. If a prep doc grows one of those, extend this rather than reaching for a
dependency.
"""
from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _cli import EXIT_USAGE, die, run  # noqa: E402
from _render_common import inline, render_fit  # noqa: E402

CSS = """
@page { size: A4; margin: 13mm 14mm; }
body {
  font-family: "Helvetica Neue", Helvetica, Arial, sans-serif;
  color: #1a1a1a; font-size: 9.4pt; line-height: 1.35; margin: 0;
}
h1 { font-size: 17pt; font-weight: 700; margin: 0 0 2pt 0; letter-spacing: -0.01em; }
h2 {
  font-size: 12pt; font-weight: 700; margin: 13pt 0 4pt 0;
  border-bottom: 0.6pt solid #d8d8d8; padding-bottom: 2pt;
}
h3 { font-size: 10.2pt; font-weight: 700; margin: 9pt 0 3pt 0; }
h4 { font-size: 9.4pt; font-weight: 700; margin: 7pt 0 2pt 0; color: #333; }
p { margin: 0 0 5pt 0; }
p.sub { color: #6a6a6a; margin: 0 0 2pt 0; }
ul, ol { margin: 0 0 6pt 0; padding-left: 14pt; }
li { margin: 0 0 3pt 0; }
blockquote {
  margin: 0 0 6pt 0; padding: 3pt 0 3pt 8pt;
  border-left: 2pt solid #c9c9c9; color: #222;
}
blockquote p { margin: 0 0 4pt 0; }
blockquote p:last-child { margin-bottom: 0; }
table { border-collapse: collapse; margin: 0 0 7pt 0; width: 100%; }
th, td {
  border: 0.5pt solid #d0d0d0; padding: 2.5pt 4pt;
  font-size: 8.6pt; text-align: left; vertical-align: top;
}
th { background: #f2f2f2; font-weight: 700; }
hr { border: none; border-top: 0.6pt solid #dcdcdc; margin: 10pt 0; }
code { font-family: "SF Mono", Menlo, monospace; font-size: 8.6pt; }
strong { font-weight: 700; }
"""

_BULLET = re.compile(r"^[-*]\s+(.*)$")
_NUMBER = re.compile(r"^(\d+)[.)]\s+(.*)$")
_TABLE_SEP = re.compile(r"^\|?[\s:|-]+\|[\s:|-]*$")


def fmt(text: str) -> str:
    """Inline markup: bold and italic from the shared helper, then `code`."""
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", inline(text))


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse(md: str) -> str:  # noqa: C901 - a dispatch loop, flat by design
    out: list[str] = []
    para: list[str] = []
    quote: list[str] = []
    table: list[list[str]] = []
    # List items are buffered as RAW text and formatted only when the list closes.
    # Formatting each source line as it arrived split `**bold**` that wrapped onto
    # the item's second line, leaving both halves' asterisks in the PDF.
    items: list[str] = []
    mode = None  # None | "ul" | "ol"

    def flush_para():
        if para:
            out.append(f"<p>{fmt(' '.join(para))}</p>")
            para.clear()

    def flush_quote():
        if quote:
            out.append("<blockquote>")
            block: list[str] = []
            for line in quote:
                if line:
                    block.append(line)
                elif block:
                    out.append(f"<p>{fmt(' '.join(block))}</p>")
                    block = []
            if block:
                out.append(f"<p>{fmt(' '.join(block))}</p>")
            out.append("</blockquote>")
            quote.clear()

    def flush_table():
        if table:
            out.append("<table>")
            head, *rest = table
            out.append("<tr>" + "".join(f"<th>{fmt(c)}</th>" for c in head) + "</tr>")
            for row in rest:
                out.append("<tr>" + "".join(f"<td>{fmt(c)}</td>" for c in row) + "</tr>")
            out.append("</table>")
            table.clear()

    def flush_list():
        nonlocal mode
        if mode:
            out.append(f"<{mode}>")
            out.extend(f"<li>{fmt(it)}</li>" for it in items)
            out.append(f"</{mode}>")
            items.clear()
            mode = None

    def flush_all():
        flush_para()
        flush_quote()
        flush_table()
        flush_list()

    for raw in md.splitlines():
        line = raw.rstrip()
        stripped = line.strip()

        # A continuation of the current bullet: indented, and not itself a marker.
        if mode and items and raw[:1] in " \t" and stripped \
                and not _BULLET.match(stripped) and not _NUMBER.match(stripped) \
                and not stripped.startswith(">"):
            items[-1] += " " + stripped
            continue

        if not stripped:
            flush_para()
            flush_quote()
            flush_table()
            flush_list()
            continue

        if stripped.startswith(">"):
            flush_para()
            flush_table()
            flush_list()
            quote.append(stripped.lstrip(">").strip())
            continue
        flush_quote()

        if stripped.startswith("|") and "|" in stripped[1:]:
            flush_para()
            flush_list()
            if not _TABLE_SEP.match(stripped):
                table.append(_cells(stripped))
            continue
        flush_table()

        if stripped in ("---", "***", "___"):
            flush_all()
            out.append("<hr>")
            continue

        m = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if m:
            flush_all()
            level = len(m.group(1))
            out.append(f"<h{level}>{fmt(m.group(2))}</h{level}>")
            continue

        m = _BULLET.match(stripped)
        if m:
            flush_para()
            if mode != "ul":
                flush_list()
                mode = "ul"
            items.append(m.group(1))
            continue

        m = _NUMBER.match(stripped)
        if m:
            flush_para()
            if mode != "ol":
                flush_list()
                mode = "ol"
            items.append(m.group(2))
            continue

        flush_list()
        para.append(stripped)

    flush_all()
    return "\n".join(out)


def render(md_path: str, pdf_path: str, max_pages: int = 0):
    """Render notes to PDF. `max_pages` 0 means no page budget: never shrink."""
    with open(md_path, "r", encoding="utf-8") as f:
        body = parse(f.read())
    budget = max_pages if max_pages > 0 else 10 ** 6
    return render_fit(md_path, pdf_path, css=CSS, body=body, max_pages=budget)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("md", nargs="+", help="notes markdown file(s) to render")
    ap.add_argument("--output", "--out", "-o", dest="output", default=None,
                    help="write here (default: alongside the input, with .pdf)")
    ap.add_argument("--max-pages", type=int, default=0, metavar="N",
                    help="shrink the type to fit N pages (default: 0, no budget, "
                         "which is right for prep notes: they are as long as they are)")
    return ap


def main() -> int:
    args = build_parser().parse_args()
    if args.max_pages < 0:
        die(f"--max-pages cannot be negative, got {args.max_pages}", EXIT_USAGE)
    if args.output and len(args.md) > 1:
        die(f"--output takes one input, got {len(args.md)}; "
            f"rendering them all to one path would keep only the last", EXIT_USAGE)
    for md in args.md:
        if not os.path.exists(md):
            die(f"input not found: {md}", EXIT_USAGE)
        pdf = args.output if args.output else os.path.splitext(md)[0] + ".pdf"
        pages, scale = render(md, pdf, max_pages=args.max_pages)
        note = "" if scale == 1.0 else f" (auto-fit {scale:.3f})"
        print(f"rendered  {md}  ->  {pdf}   {pages} page(s){note}")
    return 0


if __name__ == "__main__":
    run(main)
