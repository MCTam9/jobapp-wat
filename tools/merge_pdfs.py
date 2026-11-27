#!/usr/bin/env python3
"""
merge_pdfs.py — Concatenate PDFs into one file (order preserved).

Primary use: portals that accept only a single upload (e.g. a Greenhouse "Resume"
field with no cover-letter slot). Merge the tailored CV and cover letter into one
document so the recruiter receives both. Convention: CV first, then cover letter,
so an ATS resume parser reads the CV page as the resume and the letter follows for
the human reader.

Usage:
    python tools/merge_pdfs.py output/1_pending/<dir>/CV.pdf output/1_pending/<dir>/CoverLetter.pdf \
        -o output/1_pending/<dir>/Application.pdf

Inputs are merged in the order given. Prints the output path and its page count.
"""
import sys
import os
import argparse

from pypdf import PdfReader, PdfWriter


def merge(inputs, out_path):
    writer = PdfWriter()
    for path in inputs:
        if not os.path.isfile(path):
            raise SystemExit(f"merge_pdfs: input not found: {path}")
        for page in PdfReader(path).pages:
            writer.add_page(page)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "wb") as f:
        writer.write(f)
    return len(PdfReader(out_path).pages)


def main(argv):
    ap = argparse.ArgumentParser(description="Concatenate PDFs into one file (order preserved).")
    ap.add_argument("inputs", nargs="+", help="input PDFs, in the order they should appear")
    ap.add_argument("-o", "--out", required=True, help="output PDF path")
    args = ap.parse_args(argv)
    pages = merge(args.inputs, args.out)
    print(f"merged {len(args.inputs)} file(s) -> {args.out}   ({pages} pages)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
