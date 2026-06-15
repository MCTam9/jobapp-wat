"""Phase 1 (deterministic half): extract raw text from the user's CV/experience
documents in data/profile/ → .tmp/profile_extract.json.

This tool does NO judgment — it only pulls text out of .docx and .pdf so the
agent can synthesise profile/master_profile.json from real, sourced content.
DOCX via python-docx (paragraphs + tables), PDF via pdfplumber (per requirements.txt).

Big, image-heavy files (portfolios) are skipped above --max-mb and LOGGED, never
silently dropped — pass a higher cap or an explicit path to include them.

    python tools/profile/parse_documents.py                     # default data/profile/
    python tools/profile/parse_documents.py --max-mb 50         # include portfolios
    python tools/profile/parse_documents.py --only TAM_CV.pdf "Description_Work Experience.docx"
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_INPUT = _REPO_ROOT / "data" / "profile"
_DEFAULT_OUTPUT = _REPO_ROOT / ".tmp" / "profile_extract.json"


def _extract_docx(path: Path) -> str:
    import docx  # lazy: only needed when a .docx is present
    doc = docx.Document(str(path))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def _extract_pdf(path: Path, max_pages: int | None) -> str:
    import pdfplumber  # lazy
    out = []
    with pdfplumber.open(str(path)) as pdf:
        pages = pdf.pages if max_pages is None else pdf.pages[:max_pages]
        for page in pages:
            txt = page.extract_text() or ""
            if txt.strip():
                out.append(txt)
    return "\n".join(out)


def discover(input_dir: Path, only: list[str] | None) -> list[Path]:
    """All .docx/.pdf under input_dir (recursive). If --only is given, keep just
    those by name or relative path."""
    files = [p for p in input_dir.rglob("*")
             if p.suffix.lower() in {".docx", ".pdf"} and not p.name.startswith("~$")]
    if only:
        wanted = set(only)
        files = [p for p in files if p.name in wanted or str(p.relative_to(input_dir)) in wanted]
    return sorted(files)


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract text from CV/experience docs.")
    ap.add_argument("--input-dir", type=Path, default=_DEFAULT_INPUT)
    ap.add_argument("--output", type=Path, default=_DEFAULT_OUTPUT)
    ap.add_argument("--max-mb", type=float, default=8.0,
                    help="skip files larger than this (MB); skips are logged, not silent")
    ap.add_argument("--max-pages-pdf", type=int, default=None,
                    help="cap pages per PDF (logged when applied)")
    ap.add_argument("--only", nargs="+", help="restrict to these filenames/relative paths")
    args = ap.parse_args()

    if not args.input_dir.exists():
        print(f"ERROR: input dir not found: {args.input_dir}", file=sys.stderr)
        return 1

    files = discover(args.input_dir, args.only)
    if not files:
        print(f"No .docx/.pdf found under {args.input_dir}", file=sys.stderr)
        return 1

    records, skipped = [], []
    for path in files:
        size_mb = path.stat().st_size / 1_048_576
        if size_mb > args.max_mb:
            skipped.append((path, f"{size_mb:.1f}MB > --max-mb {args.max_mb}"))
            continue
        try:
            if path.suffix.lower() == ".docx":
                text = _extract_docx(path)
            else:
                text = _extract_pdf(path, args.max_pages_pdf)
        except Exception as e:
            skipped.append((path, f"parse error: {e}"))
            continue
        rel = str(path.relative_to(args.input_dir))
        records.append({"path": rel, "type": path.suffix.lower().lstrip("."),
                        "chars": len(text), "text": text})

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(records, indent=2), encoding="utf-8")

    print("parse_documents — Phase 1 extraction")
    print("=" * 44)
    for r in sorted(records, key=lambda x: -x["chars"]):
        print(f"  {r['chars']:>7} chars  {r['path']}")
    if skipped:
        print(f"\n  SKIPPED ({len(skipped)}) — not silent:")
        for p, why in skipped:
            print(f"    - {p.relative_to(args.input_dir)}  ({why})")
    print(f"\n  → {len(records)} doc(s) extracted to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
