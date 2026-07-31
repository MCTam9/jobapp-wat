"""Writing-quality gate for a tailored application package. Deterministic, not vibes.

WHY THIS EXISTS (2026-07-31). The four checks in tailor_application.md (truth, AI-ness,
confidence, JD match) were prose discipline, so they got run when there was time and
skipped when there wasn't. Two fabrications ("I use Cursor daily", "Currently extending:
Cloud platform certification (AWS)") reached SUBMITTED applications that way, and a
separate pass under-claimed Postgres because nobody re-checked the profile against the
repos. Vincent: "you should be doing these improvements to the writing automatically."
So the checks are a tool now, and failing one is an exit code rather than an opinion.

Checks, in the order the workflow says to run them:
  1. TRUTH      every tech/tool name used must appear in a canonical source
                (master_profile.json, application_answers.json, output/CV_Master_*.md).
                This is the check that would have caught Cursor and the AWS certification.
  2. JD MATCH   optional: pass --jd; reports which JD requirement lines the package
                evidences, so "covered" is measured rather than assumed.
  3. AI-NESS    em-dashes (banned outright), repeated aphoristic closers, mirror-the-JD
                openers, intensifiers, tricolon density.
  4. CONFIDENCE gap confessions and hedges in the LETTER (the CV may carry a factual
                "currently learning" line; a letter may not confess).
  5. FIT        renders to a temp PDF and reads the ACTUAL auto-fit scale rather than
                guessing from word count. Below 0.95 means the reader gets shrunken type,
                which is a content problem: cut a block, do not rephrase.

    python tools/quality/lint_application.py --package output/SOLRAI_FoundingBackendEngineer
    python tools/quality/lint_application.py --package output/X --jd .tmp/jd.txt --strict
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))

# Tool/tech names that a CV writer is tempted to invent because they sound plausible for
# this profile. Every one of these that APPEARS in a package must trace to a canonical
# source. Extend the list when a new family of claim shows up; never extend the profile
# to make a lint pass unless the evidence is real.
KNOWN_TECH = [
    "Cursor", "Copilot", "Claude Code", "Gemini", "ChatGPT", "LangChain", "LangGraph",
    "AWS", "Azure", "GCP", "Google Cloud", "Vercel", "Cloudflare", "Netlify", "Heroku",
    "Docker", "Kubernetes", "Terraform", "Ansible", "Jenkins", "CircleCI", "GitHub Actions",
    "Postgres", "PostgreSQL", "Supabase", "Neon", "MySQL", "SQLite", "MongoDB", "Redis",
    "Drizzle", "Prisma", "pgvector", "Pinecone", "Chroma", "FAISS", "Weaviate", "Qdrant",
    "Spark", "Databricks", "Delta Lake", "Unity Catalog", "MLflow", "Airflow", "dbt",
    "FastAPI", "Flask", "Django", "Express", "Node.js", "Deno", "pydantic", "pytest",
    "Playwright", "Selenium", "Jest", "Vitest", "Cypress",
    "React", "Next.js", "Vue", "Svelte", "Angular", "Tailwind", "Zustand", "Zod",
    "Three.js", "React Three Fiber", "Clerk", "Auth0", "Stripe", "Sanity", "Contentful",
    "Rhino", "Grasshopper", "Revit", "Navisworks", "AutoCAD", "MicroStation", "ArchiCAD",
    "Vectorworks", "SketchUp", "Blender", "Enscape", "Twinmotion", "D5 Render", "QGIS",
    "OpenAI", "Anthropic", "Hugging Face", "PyTorch", "TensorFlow", "scikit-learn",
    "pandas", "NumPy", "Power BI", "Tableau", "Notion", "Airtable", "Zapier", "n8n",
]

BANNED_EM_DASH = "—"

AI_CLOSER_PATTERNS = [
    r"The broader lesson", r"The thing I care most", r"What I care most",
    r"outlives my attention", r"rather than what I assumed", r"is the start of the work",
]
MIRROR_OPENERS = [
    r"That is exactly the work", r"That's exactly the work",
    r"You are looking for someone", r"You're looking for someone",
]
INTENSIFIERS = [r"\bgenuinely\b", r"\bprecisely\b", r"\btruly\b", r"\bdeeply\b", r"\bvery\b"]
GAP_CONFESSIONS = [
    r"Currently extending", r"under the guidance of", r"larger scale than I have",
    r"I have not (run|built|used|done)", r"I haven'?t (run|built|used|done)",
    r"I lack\b", r"I am not yet", r"I'm not yet", r"my .{0,30} is still building",
    r"I don'?t yet", r"I should be (straight|honest|candid) about",
]
HEDGES = [
    r"I would welcome the chance", r"\bI hope\b", r"\bperhaps\b",
    r"I believe I (could|would|might)", r"\bmight be able\b",
]


def canonical_corpus() -> str:
    parts = []
    for p in [_REPO / "profile" / "master_profile.json",
              _REPO / "profile" / "application_answers.json"]:
        if p.exists():
            parts.append(p.read_text(encoding="utf-8"))
    for p in sorted((_REPO / "output").glob("CV_Master*.md")):
        parts.append(p.read_text(encoding="utf-8"))
    for p in sorted((_REPO / "output").glob("CoverLetter_Master*.md")):
        parts.append(p.read_text(encoding="utf-8"))
    return "\n".join(parts).lower()


def strip_markdown(text: str) -> str:
    """Body prose only: drop headings and the bold lead-in labels."""
    out = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s == "---":
            continue
        out.append(re.sub(r"\*\*(.+?):\*\*", "", s))
    return "\n".join(out)


def check_truth(docs: dict[str, str], canon: str) -> list[str]:
    """Every KNOWN_TECH term used must appear in a canonical source."""
    issues = []
    for name, text in docs.items():
        low = text.lower()
        for term in KNOWN_TECH:
            t = term.lower()
            # word-ish boundary so "react" doesn't match "reaction"
            if not re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", low):
                continue
            if not re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", canon):
                issues.append(f"TRUTH: '{term}' used in {name} but NOT in any canonical "
                              f"source. Evidence it in master_profile.json or remove it.")
    return issues


def check_ai_ness(letter: str) -> list[str]:
    issues, body = [], strip_markdown(letter)
    n = letter.count(BANNED_EM_DASH)
    if n:
        issues.append(f"AI-NESS: {n} em-dash(es). Banned in prose; use commas or a colon. "
                      f"En-dash is fine for numeric ranges only.")
    for pat in AI_CLOSER_PATTERNS:
        if re.search(pat, body, re.I):
            issues.append(f"AI-NESS: aphoristic closer {pat!r}. Keep at most one crafted "
                          f"closing line per document; flatten the rest.")
    for pat in MIRROR_OPENERS:
        if re.search(pat, body, re.I):
            issues.append(f"AI-NESS: mirror-the-JD opener {pat!r}. Open with what he built.")
    hits = [p for p in INTENSIFIERS if re.search(p, body, re.I)]
    if len(hits) >= 3:
        issues.append(f"AI-NESS: {len(hits)} intensifier types ({', '.join(hits)}). "
                      f"Almost always deletable.")
    tri = len(re.findall(r"\b\w+, \w+ and \w+\b", body))
    if tri >= 6:
        issues.append(f"AI-NESS: {tri} tricolons. Break some into shorter, uneven "
                      f"sentences; unevenness is what reads human.")
    return issues


def check_confidence(letter: str) -> list[str]:
    issues, body = [], strip_markdown(letter)
    for pat in GAP_CONFESSIONS:
        m = re.search(pat, body, re.I)
        if m:
            issues.append(f"CONFIDENCE: gap confession {m.group(0)!r} in the LETTER. "
                          f"Fold it into a forward-looking strength (see no-gap-confessions).")
    for pat in HEDGES:
        m = re.search(pat, body, re.I)
        if m:
            issues.append(f"CONFIDENCE: hedge {m.group(0)!r}. State it actively.")
    return issues


def measure_fit(md_path: Path) -> tuple[int | None, float | None]:
    """Render to a throwaway PDF and read the ACTUAL auto-fit scale. Estimating from word
    count is unreliable: 461 words rendered at 0.925 and 466 at 0.875, because block count
    matters too. Measure, don't guess."""
    try:
        if md_path.name.lower().startswith("cover"):
            import render_letter_pdf as r
        else:
            import render_cv_pdf as r
        with tempfile.TemporaryDirectory() as td:
            return r.render(str(md_path), str(Path(td) / "out.pdf"))
    except Exception as e:
        print(f"  (fit check skipped: {e})", file=sys.stderr)
        return None, None


def check_jd_match(docs: dict[str, str], jd_text: str) -> tuple[list[str], list[str]]:
    """Report which JD requirement lines the package evidences. Heuristic and advisory:
    it surfaces what to look at, it does not decide."""
    pkg = " ".join(docs.values()).lower()
    covered, missing = [], []
    for raw in jd_text.splitlines():
        line = raw.strip(" -*•\t")
        if not (25 <= len(line) <= 160):
            continue
        words = [w for w in re.findall(r"[a-zA-Z][a-zA-Z+.#/-]{3,}", line.lower())
                 if w not in {"with", "have", "your", "will", "that", "this", "from",
                              "into", "using", "able", "team", "work", "role", "experience",
                              "years", "strong", "good", "such", "like", "including"}]
        if len(words) < 3:
            continue
        hit = sum(1 for w in words if w in pkg)
        (covered if hit / len(words) >= 0.5 else missing).append(
            f"{int(100*hit/len(words)):>3}%  {line[:110]}")
    return covered, missing


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--package", type=Path, required=True, help="output/<Company>_<Role>/")
    ap.add_argument("--jd", type=Path, help="job-description text file (optional, for JD match)")
    ap.add_argument("--min-scale", type=float, default=0.95,
                    help="fail if the rendered auto-fit scale drops below this")
    ap.add_argument("--strict", action="store_true",
                    help="exit non-zero on any issue (default: only on TRUTH/em-dash/confession)")
    args = ap.parse_args()

    # Glob, don't hardcode: a package can carry one letter per employer
    # (CoverLetter_BailyGarner.md, CoverLetter_POD.md). Matching only the exact
    # name "CoverLetter.md" silently skipped those, and a hedge shipped in one.
    docs = {}
    for pattern in ("CV*.md", "CoverLetter*.md"):
        for p in sorted(args.package.glob(pattern)):
            docs[p.name] = p.read_text(encoding="utf-8")
    if not docs:
        print(f"  error: no CV*.md or CoverLetter*.md in {args.package}", file=sys.stderr)
        return 2

    print(f"lint_application — {args.package.name}")
    print("=" * 62)

    issues = check_truth(docs, canonical_corpus())
    # Every letter in the package clears the gate, not just the first. The file
    # name is appended, never prepended: the hard-fail test below keys off the
    # CATEGORY prefix, so a "CoverLetter_X.md: " prefix would quietly downgrade
    # a CONFIDENCE failure to advisory.
    letters = [n for n in docs if n.startswith("CoverLetter")]
    for name in letters:
        found = check_ai_ness(docs[name]) + check_confidence(docs[name])
        issues += [f"{i}  [{name}]" for i in found] if len(letters) > 1 else found
    # em-dashes anywhere, including every CV
    for name in (n for n in docs if n.startswith("CV")):
        em = docs[name].count(BANNED_EM_DASH)
        if em:
            issues.append(f"AI-NESS: {em} em-dash(es) in {name}.")

    for i in issues:
        print(f"  ! {i}")
    if not issues:
        print("  truth / AI-ness / confidence: clean")

    print()
    fit_bad = False
    for name in docs:
        pages, scale = measure_fit(args.package / name)
        if scale is None:
            continue
        flag = ""
        if pages and pages > 1:
            flag = "  <-- OVERFLOWS a page"; fit_bad = True
        elif scale < args.min_scale:
            flag = f"  <-- shrunken; CUT a block, do not rephrase"; fit_bad = True
        print(f"  fit  {name:<16} pages={pages} scale={scale:.3f}{flag}")

    if args.jd and args.jd.exists():
        covered, missing = check_jd_match(docs, args.jd.read_text(encoding="utf-8"))
        print(f"\n  JD match: {len(covered)} covered / {len(missing)} not evidenced")
        for m in missing[:8]:
            print(f"    not evidenced: {m}")

    hard = [i for i in issues if i.startswith(("TRUTH", "CONFIDENCE")) or "em-dash" in i]
    print()
    if hard:
        print(f"  FAIL: {len(hard)} hard issue(s). Fix before rendering.")
        return 1
    if fit_bad or (args.strict and issues):
        print("  FAIL (strict/fit).")
        return 1
    print("  PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
