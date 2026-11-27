"""Writing-quality gate for a tailored application package. Deterministic, not vibes.

WHY THIS EXISTS (2026-07-31). The four checks in tailor_application.md (truth, AI-ness,
confidence, JD match) were prose discipline, so they got run when there was time and
skipped when there wasn't. Two fabrications ("I use Cursor daily", "Currently extending:
Cloud platform certification (AWS)") reached SUBMITTED applications that way, and a
separate pass under-claimed Postgres because nobody re-checked the profile against the
repos. The user: "you should be doing these improvements to the writing automatically."
So the checks are a tool now, and failing one is an exit code rather than an opinion.

Checks, in the order the workflow says to run them:
  1. TRUTH      every tech/tool name used must appear in a canonical source
                (master_profile.json, application_answers.json, output/CV_Master_*.md).
                This is the check that would have caught Cursor and the AWS certification.
  2. JD         the package must CARRY its JD as JD.md, written by
                tools/generate/save_jd.py. Added 2026-08-07: the JD used to live only in
                disposable .tmp/ files, so by interview time the employer's own asks were
                gone and unrecoverable (listings close; the boards worth re-fetching are
                Cloudflare-gated). --allow-missing-jd for a speculative application that
                genuinely has no JD.
  3. JD MATCH   reports which JD requirement lines the package evidences, so "covered" is
                measured rather than assumed. Reads the package's own JD.md unless --jd
                overrides it; it used to need a hand-typed .tmp path, so it ran rarely.
  4. AI-NESS    em-dashes (banned outright), repeated aphoristic closers, mirror-the-JD
                openers, intensifiers, tricolon density.
  5. CONFIDENCE gap confessions and hedges in the LETTER (the CV may carry a factual
                "currently learning" line; a letter may not confess).
  6. SPECIFIC   ADVISORY: every body paragraph of the LETTER must name something,
                a number, one of their own projects, or a tool the JD asked for.
                "Reads like a template" is the standing complaint against generated
                letters, and nothing here measured it before 2026-09-08.
  7. FIT        renders to a temp PDF and reads the ACTUAL auto-fit scale rather than
                guessing from word count. Below 0.95 means the reader gets shrunken type,
                which is a content problem: cut a block, do not rephrase.

    python tools/quality/lint_application.py --package output/1_pending/SOLRAI_FoundingBackendEngineer
    python tools/quality/lint_application.py --package output/2_active/X --jd .tmp/jd.txt --strict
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
sys.path.insert(0, str(_REPO / "tools" / "quality"))  # sibling imports (audit_skill_drift) when spec-loaded

# House style lives in ONE place, so a rule added here reaches every gate that
# checks wording. Re-exported below so existing callers (lint_email imports
# check_ai_ness and these names from this module) keep working unchanged.
from _style import (AI_CLOSER_PATTERNS, BANNED_CONTRAST,  # noqa: E402,F401
                    BANNED_EM_DASH, CONTRAST_FRAMES, CONTRAST_MAX,
                    HEDGE_MAX, HEDGE_OPENERS, INTENSIFIERS,
                    LONG_SENTENCE_WORDS, MIRROR_OPENERS)

# Tool/tech names that a CV writer is tempted to invent because they sound plausible for
# this profile. Every one of these that APPEARS in a package must trace to a canonical
# source. Extend the list when a new family of claim shows up; never extend the profile
# to make a lint pass unless the evidence is real.
# The gate is only as wide as this list, and its gaps are silent: a term that is
# not here is never checked at all. On 2026-08-14 a drift audit found ArcGIS,
# CrewAI and LlamaIndex claimed flat in sent CVs with no profile backing, and the
# linter had passed all three because none of them were listed. CrewAI/LlamaIndex
# went out on a LIVE £80-130k application. The user confirmed the same day that they
# does not use any of them, so they are here to be REFUSED: none appear in
# master_profile.json, so any future document naming them now hard-fails.
# Adding a term costs nothing when it is genuinely evidenced; omitting one costs
# a fabrication nobody catches until an interviewer asks.
KNOWN_TECH = [
    "Cursor", "Copilot", "Claude Code", "Gemini", "ChatGPT", "LangChain", "LangGraph",
    "CrewAI", "LlamaIndex", "Vertex AI", "Bedrock", "Streamlit", "Gradio",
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
    # Geospatial. ArcGIS is the one that slipped: QGIS is deeply evidenced and
    # reads adjacent, which is exactly what made "GIS (QGIS/ArcGIS)" look harmless.
    "ArcGIS", "PostGIS", "GeoPandas", "Shapely", "osmnx", "rasterio", "GDAL", "pyproj",
    # Environmental simulation. Real as of 2026-08-14 (see the profile's
    # _evidence_notes.environmental_simulation); listed so the neighbouring
    # unevidenced ones -- IES VE, Sefaira, EnergyPlus -- still fail.
    "Ladybug", "Honeybee", "ClimateStudio", "Eddy3D", "IES VE", "Sefaira", "EnergyPlus",
    # Computational / BIM interop
    "Speckle", "Dynamo", "Rhino.Inside", "Karamba", "Kangaroo", "Galapagos", "Wallacei",
    "IFC", "COBie", "Solibri", "BIM 360",
    # Visualisation & DCC
    "V-Ray", "Lumion", "KeyShot", "Cinema 4D", "3ds Max", "Substance Painter", "Unreal",
    # Data
    "Matplotlib", "Plotly", "Looker", "Snowflake", "BigQuery", "Kafka", "GraphQL",
]

# BANNED_EM_DASH, AI_CLOSER_PATTERNS, MIRROR_OPENERS, INTENSIFIERS: see _style.py

# BANNED_CONTRAST and the reasoning behind it: see _style.py

# HEDGE_OPENERS, HEDGE_MAX, LONG_SENTENCE_WORDS: see _style.py

# A tech CV carries ONE experience section; repos and side projects are bullets
# under the venture that produced them, with the URL inline (memory
# cv-structure-no-projects-section). This broke 13 times across sent CVs before
# anyone checked, in six different spellings, because the rule lived only in
# memory: the workflow did not carry it and nothing refused it. The trigger is
# always a JD asking for "a link to your GitHub or portfolio", which is a request
# for a LINK IN THE APPLICATION and gets built as a SECTION IN THE CV.
# Scoped to tech CVs on purpose: a design or architecture CV legitimately carries
# selected projects, so the signal is whether the SKILLS block names a language.
PROJECT_HEADING = re.compile(
    r"^#{1,3}\s*(?:selected\s+)?(?:public\s+)?(?:key\s+)?"
    r"(?:projects?|repositor(?:y|ies)|side[- ]projects?)\b.*$", re.I | re.M)
_TECH_CV = re.compile(r"\b(?:Python|TypeScript|JavaScript|React|Next\.js|FastAPI|SQL)\b")


def check_cv_structure(cv: str) -> list[str]:
    """One EXPERIENCE section on a tech CV. Pure."""
    m = PROJECT_HEADING.search(cv)
    if not m:
        return []
    where = m.group(0).strip()
    if _TECH_CV.search(cv):
        return [f"FORMAT: tech CV carries a separate {where!r} section. Fold each entry "
                f"into a bullet under the venture that produced it, with the public URL "
                f"inline. One EXPERIENCE section (cv-structure-no-projects-section)."]
    return [f"STRUCTURE: CV carries {where!r}. Fine on a design CV; on a tech CV fold it "
            f"into EXPERIENCE."]

# CONTRAST_FRAMES, CONTRAST_MAX: see _style.py
GAP_CONFESSIONS = [
    r"Currently extending", r"under the guidance of", r"larger scale than I have",
    r"I have not (run|built|used|done)", r"I haven'?t (run|built|used|done)",
    r"I lack\b", r"I am not yet", r"I'm not yet", r"my .{0,30} is still building",
    r"I don'?t yet", r"I should be (straight|honest|candid) about",
    # Near-misses found 2026-08-07 in a PENDING Studio Jayga letter, which confessed
    # the JD's ESSENTIAL tool ("your essential tool is Vectorworks. I do not yet work
    # in Vectorworks, so I will be straight about that"). "I don't yet" did not match
    # the expanded "I do not yet", and the confession framing was "I will be straight
    # about" rather than "I should be". Both are the same move.
    r"I do not yet", r"I(?:'ll| will| am going to) be (straight|honest|candid|upfront) about",
]
HEDGES = [
    r"I would welcome the chance", r"\bI hope\b", r"\bperhaps\b",
    r"I believe I (could|would|might)", r"\bmight be able\b",
]


# A JD skill the user can realistically pick up before an interview belongs on the CV
# as a flagged to-do ("Currently building: X"), never as experience — see the
# cv-jd-learnable-skills rule. This profile key is the ONE place that list is
# declared, so the gate can tell a real learning plan from an invented one. It is
# deliberately NOT part of the canonical corpus: a term declared here is evidence
# that they are learning it, never evidence that they have done it.
LEARNING_KEY = "currently_learning"


def _profile() -> dict:
    p = _REPO / "profile" / "master_profile.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def learning_terms() -> set[str]:
    return {str(t).lower() for t in _profile().get(LEARNING_KEY, [])}


def strip_notes(o):
    """Drop every underscore-prefixed key, recursively.

    Those keys are COMMENTARY, and half of them exist to say do-not-claim-this.
    `_ai_tooling_note` names OpenAI precisely to forbid it; `_evidence_notes`
    names CrewAI and LlamaIndex to forbid them. While the corpus was the raw
    profile text, writing "never claim X" was the very thing that EVIDENCED X:
    on 2026-08-14 a package naming all three ruled-out tools linted green,
    because the note ruling them out had been added minutes earlier.
    """
    if isinstance(o, dict):
        return {k: strip_notes(v) for k, v in o.items() if not k.startswith("_")}
    if isinstance(o, list):
        return [strip_notes(v) for v in o]
    return o


def canonical_corpus() -> str:
    parts = []
    prof = _profile()
    if prof:
        prof.pop(LEARNING_KEY, None)   # a to-do is not evidence of experience
        parts.append(json.dumps(strip_notes(prof)))
    p = _REPO / "profile" / "application_answers.json"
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


_NEGATION = re.compile(
    r"(?<![a-z])(no|not|never|neither|nor|none|without|lacks?|lacking|unfamiliar|"
    r"haven'?t|hasn'?t|hadn'?t|don'?t|doesn'?t|didn'?t|isn'?t|aren'?t|wasn'?t|"
    r"rather than|instead of|as opposed to)(?![a-z])", re.I)

def claimed_text(text: str) -> str:
    """Strip the parts of a document that DISCLAIM rather than claim.

    A screener answer that honestly says "I haven't used LangGraph", or a
    "CONFIRMED NO" list of everything they lacks, must not read as a fabrication.
    Widening the gate to every document flagged one package's ScreenerAnswers.md
    fourteen times for being scrupulously honest, and the only way to make the
    linter pass would have been to DELETE the honest negative. That is the exact
    opposite of what this gate exists for.

    A line carrying any negation is dropped whole, and it also scopes the bullets
    directly beneath it (how a "CONFIRMED NO" block reads). The deliberate
    trade-off: "I have not used Docker but I use Kubernetes daily" loses the
    Kubernetes claim. That is the safer error, because every fabrication this
    gate was built after was a plain positive claim with no negation anywhere
    ("I use Cursor daily", "Currently extending: AWS certification", "OpenAI and
    Claude APIs"), so nothing that actually went wrong slips through.
    """
    kept: list[str] = []
    negated_block = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            negated_block = False
            continue
        is_item = line.startswith(("-", "*", "•")) or raw[:1] in (" ", "\t")
        if _NEGATION.search(line):
            negated_block = True
            continue
        if negated_block and is_item:
            continue
        if not is_item:
            negated_block = False
        kept.append(line)
    return "\n".join(kept)


# "Currently building: PyTorch and NumPy" is a declared to-do, not a claim of
# experience, and the cv-jd-learnable-skills rule says a learnable JD skill BELONGS
# on the CV in exactly this form. Flagging it as a fabrication made the honest
# framing fail and the dishonest one (stating it flat) pass, which is backwards.
_LEARNING_LEADIN = re.compile(
    r"^\s*(?:[-*•]\s*)?\*{0,2}currently (?:building|learning|extending|studying)\b", re.I)


def check_truth(docs: dict[str, str], canon: str,
                learning: set[str] | tuple[()] = ()) -> list[str]:
    """Every KNOWN_TECH term CLAIMED must appear in a canonical source.

    A term on a "Currently building:" line is held to a different, weaker standard:
    it must be declared in the profile's `currently_learning` list. That keeps the
    incident this gate was built for — an invented "Currently extending: Cloud
    platform certification (AWS)" — failing, because the test is whether the
    LEARNING PLAN is real, not whether the sentence is hedged.

    The lead-in is not the only honest form. "I am extending that side through
    Rhino.Inside.Revit" hedges mid-sentence, and until 2026-08-19 only the audit
    recognised it, so one gate passed what the other failed. Both now call
    audit_skill_drift.is_hedged.
    """
    # Imported lazily: audit_skill_drift imports KNOWN_TECH from this module, so a
    # module-level import here would be a cycle.
    from audit_skill_drift import _mentions, is_hedged

    # A profile entry names the tool in full ("Rhino.Inside.Revit", "Dynamo for
    # Revit", "vector databases (Pinecone, pgvector)"); KNOWN_TECH carries the bare
    # term. Exact set membership therefore failed an HONESTLY declared to-do while
    # audit_skill_drift, which matches with _mentions, passed the same line. Same
    # split the is_hedged fix closed in 2026-08-19; both gates now use one test.
    learning = [str(t) for t in learning]
    issues = []
    for name, text in docs.items():
        plain, declared = [], []
        lines = claimed_text(text).splitlines()
        for line in lines:
            (declared if _LEARNING_LEADIN.match(line) else plain).append(line)
        plain_low, declared_low = "\n".join(plain).lower(), "\n".join(declared).lower()
        for term in KNOWN_TECH:
            # A term hedged in prose on EVERY line that mentions it is declared,
            # not claimed. One unhedged mention still counts as flat: the flat
            # sentence is the one a screener probes.
            mentions = [ln for ln in plain if term.lower() in ln.lower()]
            if mentions and all(is_hedged(ln, term) for ln in mentions):
                declared_low += "\n" + "\n".join(m.lower() for m in mentions)
                plain_low = plain_low.replace(term.lower(), "")
            t = term.lower()
            # word-ish boundary so "react" doesn't match "reaction"
            pat = r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])"
            if re.search(pat, canon):
                continue
            if re.search(pat, plain_low):
                issues.append(f"TRUTH: '{term}' used in {name} but NOT in any canonical "
                              f"source. Evidence it in master_profile.json or remove it.")
            elif re.search(pat, declared_low) and not any(
                    _mentions(entry, term) for entry in learning):
                issues.append(
                    f"TRUTH: '{term}' is declared as currently-learning in {name} but is "
                    f"not in master_profile.json's `{LEARNING_KEY}`. Add it there if they "
                    f"is genuinely picking it up before the interview, or cut it.")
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
            issues.append(f"AI-NESS: mirror-the-JD opener {pat!r}. Open with what they built.")
    hits = [p for p in INTENSIFIERS if re.search(p, body, re.I)]
    if len(hits) >= 3:
        issues.append(f"AI-NESS: {len(hits)} intensifier types ({', '.join(hits)}). "
                      f"Almost always deletable.")
    hedges = [p for p in HEDGE_OPENERS if re.search(p, body, re.I)]
    if len(hedges) > HEDGE_MAX:
        issues.append(
            f"AI-NESS: {len(hedges)} throat-clearing phrases. Each announces a claim "
            f"before making it and deletes with no loss. State the thing.")
    # Measure sentence length on the ARGUMENT, not the fixtures (fixed 2026-09-15).
    # A letterhead, recipient block, salutation and `**Re:**` line carry no full
    # stop between them, so the splitter glued all four onto the opening sentence
    # and reported a 62-word sentence for a 30-word one. Every letter paid about
    # 32 words of fixture before writing a word, which made the limit effectively
    # 13 and flagged a document that was fine. `letter_paragraphs` already knows
    # how to drop the fixtures; use it, and fall back to the whole text for a
    # document that is not shaped like a letter.
    prose = strip_markdown("\n\n".join(letter_paragraphs(letter))) or body
    longest = max((len(sn.split()) for sn in re.split(r"(?<=[.!?])\s+", prose) if sn),
                  default=0)
    if longest > LONG_SENTENCE_WORDS:
        issues.append(
            f"AI-NESS: longest sentence is {longest} words (limit {LONG_SENTENCE_WORDS}). "
            f"Split it. Short sentences and full stops read as confidence.")
    banned = len(re.findall(BANNED_CONTRAST, body, re.I))
    if banned:
        issues.append(
            f"FORMAT: {banned} use(s) of 'rather than'. Banned in prose. Say the thing "
            f"directly: delete the contrast and keep the half that carries the meaning. "
            f"Never swap in a synonym such as 'instead of' or 'as opposed to'.")
    contrasts = sum(len(re.findall(pat, body, re.I)) for pat in CONTRAST_FRAMES)
    if contrasts > CONTRAST_MAX:
        issues.append(
            f"AI-NESS: {contrasts} contrast frames (\"not just X but Y\", \"it isn't X, "
            f"it's Y\"). Most do no work: the reader never assumed the opposite. Delete "
            f"the contrast and state the thing. Keep at most {CONTRAST_MAX}.")
    tri = len(re.findall(r"\b\w+, \w+ and \w+\b", body))
    if tri >= 6:
        issues.append(f"AI-NESS: {tri} tricolons. Break some into shorter, uneven "
                      f"sentences; unevenness is what reads human.")
    return issues


def check_stale_certs(docs: dict[str, str], certifications: list[str]) -> list[str]:
    """A doc claiming "(in progress)" for a certification the profile records as
    COMPLETED is stale, not humble. Origin (2026-08-23): 15 sent CVs said "CS50
    Databases with SQL (HarvardX, in progress)". On checking dates, ALL predated
    the award (sent 15 Jun-4 Jul; certificate Jul 2026) — true when sent, so no
    incident occurred. But only luck ordered it that way: tailoring copies
    precedent packages, so the FIRST post-award CV tailored from a June package
    would have shipped the understatement. This check closes that path before it
    fires. The truth checks only catch OVERclaiming; this is the other direction.

    Matching is per-claim, not per-line: a CV line may legitimately hold one
    completed cert and one in-progress cert ("CS50 Databases/SQL (Harvard) /
    Revit BIM (in progress)"), so the claim text is the span from the previous
    separator to the phrase, never the whole line.
    """
    import re as _re
    _STOP = {"with", "the", "and", "for", "introduction", "fundamentals",
             "professional", "certification", "certificate"}

    def toks(s: str) -> set[str]:
        return {w for w in _re.findall(r"[a-z0-9]{3,}", s.lower()) if w not in _STOP}

    completed = [c for c in certifications if "in progress" not in c.lower()]
    issues = []
    for name, text in docs.items():
        for m in _re.finditer(r"in progress", text, _re.I):
            start = max(text.rfind("/", 0, m.start()), text.rfind("\n", 0, m.start()))
            claim = text[start + 1:m.start()]
            ct = toks(claim)
            for cert in completed:
                overlap = ct & toks(cert)
                if len(overlap) >= 2:
                    issues.append(
                        f"STALE: {name} hedges {sorted(overlap)} as 'in progress' but the "
                        f"profile records it COMPLETED ({cert!r}). State it as done.")
                    break
    return issues


def check_unearned_certs(docs: dict[str, str], certifications: list[str]) -> list[str]:
    """A doc claiming to HOLD a certification the profile records as in progress.

    The exact mirror of check_stale_certs, and it was missing while that
    function's own docstring said "the truth checks only catch OVERclaiming".
    They do not: a certification is not a tool noun, so KNOWN_TECH never sees it
    and check_truth never fires. Origin (2026-09-12): a SENT letter said "I hold
    a specialized certification in Revit" while the profile recorded "BIM
    Professional Certification (Revit, Navisworks) ... (in progress)". It went to
    an employer that interviewed him, and an unearned credential is the one class
    of overclaim an employer can check in a minute.

    Matching cannot use the >=2 token overlap the stale check uses, because an
    overclaim is naturally SHORTER than the profile entry: "certification in
    Revit" shares exactly one distinctive token with the full award name. So the
    discriminator is a CREDENTIAL CUE in the same line, or the line sitting under
    a certifications heading. "Revit" in a skills list stays silent; "certified in
    Revit" does not.
    """
    import re as _re
    _STOP = {"with", "the", "and", "for", "introduction", "fundamentals",
             "professional", "certification", "certificate", "certified",
             "national", "university", "institute", "course", "training",
             "progress", "level", "levels"}
    CUE = _re.compile(r"\b(?:certified|certification|certificate|accredited|"
                      r"qualified|licen[cs]ed|chartered|credential)\b", _re.I)
    # Every form the corpus actually uses to hedge this cert honestly. A sweep of
    # 347 documents on 2026-09-12 produced 13 hits and 12 of them were hedged in
    # prose this list did not yet know: "completing formal BIM certification",
    # "working through a BIM Professional certification", "certification
    # underway", "my Revit is at certification stage". A check that cries wolf on
    # honest writing gets switched off, so the cue list is widened from the
    # corpus, never guessed.
    HEDGE = _re.compile(r"\b(?:in progress|working (?:towards?|toward|through)|"
                        r"studying|pursuing|due |expected|currently|sitting|"
                        r"part[- ]way|partway|on track|underway|completing|"
                        r"undertaking|enrolled|in training|certification stage|"
                        r"toward completion|actively closing|not yet|almost)\b",
                        _re.I)
    HEADING = _re.compile(r"^#{1,6}\s*.*\bcertificat", _re.I)

    def toks(s: str) -> set[str]:
        return {w for w in _re.findall(r"[a-z0-9]{3,}", s.lower()) if w not in _STOP}

    pending = [c for c in certifications if "in progress" in c.lower()]
    if not pending:
        return []
    issues = []
    for name, text in docs.items():
        in_cert_section = False
        for line in text.splitlines():
            if line.lstrip().startswith("#"):
                in_cert_section = bool(HEADING.match(line.strip()))
            if not line.strip():
                continue
            if not (in_cert_section or CUE.search(line)):
                continue
            if HEDGE.search(line):
                continue
            lt = toks(line)
            for cert in pending:
                overlap = lt & toks(cert)
                if overlap:
                    issues.append(
                        f"TRUTH: {name} claims {sorted(overlap)} as a held "
                        f"credential, but the profile records it IN PROGRESS "
                        f"({cert!r}). Say what is true, or drop the line.")
                    break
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


def jd_body(text: str) -> str:
    """Drop save_jd.py's provenance header, keeping the employer's own words.

    Without this the match report scores its own header: 'Link:** https://...' and
    'Location: London' are not requirements, and they read as 0%-covered asks.
    Only a header this tool recognises is stripped, so a hand-made .txt JD passed
    with --jd is left exactly as it is.
    """
    head, sep, body = text.partition("\n---\n")
    if sep and head.lstrip().startswith("# ") and "**Captured:**" in head:
        return body
    return text


# The A Levels education line has ONE canonical form, carried by the profile
# (`institution: "Clifton College"`) and both master CVs. A stale instruction in
# tailor_application.md ("**A Levels** / A*A*A*A") dropped the school name from 66
# SUBMITTED CVs across June-August 2026 before the user caught it on review; the
# workflow text is fixed, but a workflow note is exactly the kind of fix that
# failed the first time. Enforced here instead, as a HARD failure.
A_LEVELS_CANON = "**Clifton College** / A Levels A*A*A*A"


def check_a_levels_line(docs: dict[str, str]) -> list[str]:
    issues = []
    for name, text in docs.items():
        if doc_class(name) != "cv":
            continue
        if "A Levels" in text and A_LEVELS_CANON not in text:
            issues.append(
                f"FORMAT: A Levels line in {name} is not the canonical "
                f"'{A_LEVELS_CANON}' (the school name is part of the entry; "
                f"see the profile's education institution).")
    return issues


# A document that still carries a fill-in-later marker was never finished, and until
# 2026-09-08 nothing here looked for one. A design-engineer application at a hiring
# software company went out with "[URL]" standing where the portfolio links belonged,
# and the CV header carried no portfolio link either. The rejection arrived three days
# later naming "missing examples of visual design" among its common reasons, on a role
# whose whole brief is driving the look and feel of a product. The package had passed
# this linter clean.
#
# The placeholder is the cheapest thing in the world to spot and the most expensive
# thing in the package to send, so it is a HARD failure. A marker means the author
# stopped mid-thought and meant to come back.
#
# HARD list: a stand-in for content that was never written. None of these is ever a
# legitimate thing to send, wherever in the document it appears.
_PLACEHOLDERS = [
    # A bracketed ALL-CAPS token, 3+ chars so a genuine "[UK]" is left alone, and not
    # the text half of a markdown link: "[URL](https://...)" is a real link.
    (r"\[[A-Z][A-Z0-9 _/-]{2,30}\](?!\()", "a bracketed placeholder"),
    (r"\b(?:TODO|TBD|FIXME|XXX)\b", "a to-do marker"),
    (r"\blorem ipsum\b", "lorem ipsum"),
    (r"<(?:your|insert|add|name|company)[^>\n]{0,40}>", "an angle-bracket placeholder"),
    (r"\binsert (?:your |the )?[\w ]{1,20} here\b", "an insert-here instruction"),
]

# ADVISORY, and deliberately not hard. "NEEDS YOUR INPUT" is this repo's convention
# for a field only the user can fill (a holiday date, a URL only they hold): the
# marker REPLACES the answer rather than sitting inside one, and it is addressed to
# them, never pasted anywhere. Making it hard would fail every worksheet that
# correctly hands a question back, which trains the author to bypass the gate. What
# it earns instead is a visible count of what is still outstanding.
_HANDOFF = re.compile(r"NEEDS?(?: YOUR)? INPUT", re.I)


def check_placeholders(docs: dict[str, str]) -> list[str]:
    """HARD: a sent document still carrying a stand-in for content never written."""
    issues = []
    for name, text in docs.items():
        for pat, label in _PLACEHOLDERS:
            flags = re.I if ("lorem" in pat or "insert" in pat or "<" in pat) else 0
            hits = re.findall(pat, text, flags)
            if hits:
                shown = ", ".join(sorted({str(h)[:40] for h in hits})[:3])
                issues.append(
                    f"PLACEHOLDER: {name} carries {label} ({shown}). This document was "
                    f"never finished. Fill it in, or cut the block it sits in; do not "
                    f"send a field that tells the employer what is missing.")
    return issues


def check_handoffs(docs: dict[str, str]) -> list[str]:
    """ADVISORY: fields the package has deliberately handed back to the user."""
    out = []
    for name, text in docs.items():
        n = len(_HANDOFF.findall(text))
        if n:
            out.append(f"HANDOFF: {name} has {n} field(s) marked as needing the "
                       f"user's own facts. Fine to hold; NOT fine to submit around.")
    return out


# The JD MATCH keyword extraction, lifted out of check_jd_match so the specificity
# gate can ask the SAME question of the JD. Two extractions would drift, and the
# drift would be silent: a term the match report counts as an employer ask but the
# specificity gate does not recognise would make a concrete paragraph read as vague.
_JD_STOPWORDS = {"with", "have", "your", "will", "that", "this", "from",
                 "into", "using", "able", "team", "work", "role", "experience",
                 "years", "strong", "good", "such", "like", "including"}


def jd_line_words(line: str) -> list[str]:
    return [w for w in re.findall(r"[a-zA-Z][a-zA-Z+.#/-]{3,}", line.lower())
            if w not in _JD_STOPWORDS]


def check_jd_match(docs: dict[str, str], jd_text: str) -> tuple[list[str], list[str]]:
    """Report which JD requirement lines the package evidences. Heuristic and advisory:
    it surfaces what to look at, it does not decide."""
    pkg = " ".join(docs.values()).lower()
    covered, missing = [], []
    for raw in jd_text.splitlines():
        line = raw.strip(" -*•\t")
        if not (25 <= len(line) <= 160):
            continue
        words = jd_line_words(line)
        if len(words) < 3:
            continue
        hit = sum(1 for w in words if w in pkg)
        (covered if hit / len(words) >= 0.5 else missing).append(
            f"{int(100*hit/len(words)):>3}%  {line[:110]}")
    return covered, missing


# "Reads like a template, recruiters notice" is the one complaint every letter
# generator on the market collects, and until 2026-09-08 nothing here measured it: the
# gate checked whether a sentence was TRUE, never whether it said anything. A paragraph
# can pass truth, AI-ness, confidence and fit while carrying no fact at all ("I am drawn
# to the way your team combines rigour with pace"), and that paragraph is exactly the
# one a reader skims past.
#
# The rule is deliberately mechanical: a body paragraph must name something. A number,
# one of the user's own projects, or a tool the EMPLOYER named. A year on its own does
# not count, because "since 2023" is a date stamp rather than a measurement, and every
# vague paragraph can acquire one for free.
#
# ADVISORY for now, the same graduation check_handoffs got: it earns a visible count
# across the first ten packages, and turns hard (added to the startswith tuple in
# main()) once the false-positive rate is known to be near zero. Making it hard on day
# one would train the author to pad a paragraph with a number to get past the gate,
# which is the failure mode this check exists to catch, wearing a digit.

# The closing formulae. Everything from here to the end of the letter is exempt.
_SIGNOFF = re.compile(r"^\s*(yours (sincerely|faithfully)|kind regards|best regards|"
                      r"warm regards|sincerely|regards|best)\b[,.]?\s*$", re.I)
_SALUTATION = re.compile(r"^\s*(dear\b|to whom it may concern)", re.I)
# A sentence end, used only to spot the ONE-LINE paragraph: the salutation, the
# availability line, the "my CV is attached" hinge. Those carry no argument, so
# demanding a fact of them would flag the letter for being well-formed.
_SENTENCE_END = re.compile(r"[.!?](?:\s|$)")
# A bare year is not a measurement. Stripped before the digit test.
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
# Generic halves of a project title. "MA thesis" and "Casting Calculator" must not
# make every paragraph mentioning a thesis or a calculation read as specific.
_PROJECT_STOP = {"thesis", "project", "tool", "local", "transcription", "product",
                 "design", "client", "work", "centre", "mill", "cotton", "adaptive",
                 "reuse", "internal", "operating", "system", "bottle", "storefront",
                 "platform", "full", "stack", "headless", "commerce", "desktop",
                 "calculator", "mental", "health", "rehabilitation", "building"}


def project_tokens(profile: dict) -> set[str]:
    """The distinctive tokens of the user's own project names.

    A project name in the profile reads "<name>, dash, <gloss>" or "<name>
    (<context>)", so only the head is a name; the gloss is prose and would match anything. Tokens are
    kept whole (`arch-ive`, `torq-brain`, `unified-data-platform`) because splitting
    them on the hyphen is what turns a name back into a common word.
    """
    out: set[str] = set()
    for entry in profile.get("projects", []) or []:
        head = re.split(r"\s[\u2014\u2013\-]\s|\s*\(", str(entry.get("name", "")))[0]
        for tok in re.findall(r"[A-Za-z][\w.+-]{2,}", head):
            if tok.lower() not in _PROJECT_STOP:
                out.add(tok.lower())
    return out


def jd_technologies(jd_text: str) -> set[str]:
    """The tools the EMPLOYER named, from the same extraction the JD MATCH report uses.

    That extraction alone is too wide to mean "technology": it yields every content
    word on a requirement line, so "collaborate" would count. It is narrowed to names
    two ways, both cheap and both wrong-in-the-safe-direction (a missed name costs an
    advisory line, never a pass):
      - the term is one this file already knows as a tool (KNOWN_TECH), or
      - the JD itself capitalises it somewhere that is not the start of a sentence or
        a bullet, which is how TypeScript, Figma and Kubernetes read and how
        "Experience" and "Working" do not.
    """
    words = set()
    for raw in jd_text.splitlines():
        line = raw.strip(" -*•\t")
        if 25 <= len(line) <= 160:
            words.update(jd_line_words(line))
    known = {t.lower() for t in KNOWN_TECH}
    named = set()
    for raw in jd_text.splitlines():
        toks = list(re.finditer(r"[A-Za-z][\w.+#/-]{2,}", raw))
        for i, m in enumerate(toks):
            tok = m.group(0)
            if tok[1:] != tok[1:].lower() or tok.lower() in known:
                named.add(tok.lower())          # internal capital, or a known tool
                continue
            if not tok[0].isupper() or i == 0:
                continue
            if raw[:m.start()].rstrip().endswith((".", "!", "?", ":", ";", "•", "-")):
                continue
            named.add(tok.lower())
    return {w for w in words if w in named} | (words & known)


def letter_paragraphs(letter: str) -> list[str]:
    """Body paragraphs of a letter, in order, with the fixtures stripped.

    Dropped: the CV-style header block above the `---` rule, the recipient address,
    the salutation, the `**Re:**` subject line, and everything from the sign-off down.
    What is left is the argument, which is the only part that has to say something.
    """
    body = letter.split("\n---\n", 1)[-1]
    paras = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    out: list[str] = []
    for p in paras:
        if _SIGNOFF.match(p.splitlines()[0]):
            break
        if _SALUTATION.match(p):
            out = []          # anything above the salutation is letterhead
            continue
        if re.match(r"^\*{0,2}re:", p, re.I):
            continue
        out.append(p)
    return out


def names_something(flat: str, projects: set[str], jd_tech: set[str]) -> bool:
    """Does this run of prose name a number, one of their projects, or a JD tool?

    Shared by the letter gate (check_specificity) and the CV gate
    (check_quantified_bullets) for the same reason jd_line_words is shared with the
    match report: two copies of "what counts as specific" drift, and then a letter
    and a CV in the SAME package disagree about the same sentence.
    """
    if re.search(r"\d", _YEAR.sub(" ", flat)):
        return True
    low = flat.lower()
    return any(re.search(r"(?<![\w])" + re.escape(t) + r"(?![\w])", low)
               for t in (projects | jd_tech))


# --------------------------------------------------------------- proof of work
# 2026-09-16. Measured across the corpus: 169 of 176 CVs carried NO link a reader
# could open, and 88 of them used the word "GitHub" without one. The profile has
# held the URLs the whole time; only the form-filler ever read them.
#
# Why this is a gate and not a preference: when an AI writing tool was rolled out
# to part of a hiring platform, the correlation between a letter's alignment with
# the advert and its callback rate fell by about half, and employers shifted weight
# onto prior work history instead (Cui, Dias & Ye, 5M letters / 100k jobs, 2025).
# Tailoring became the entry fee. What a reader can OPEN did not.
#
# ADVISORY first, the graduation path check_handoffs and SPECIFICITY both took.
_LINK_RE = re.compile(
    r"https?://[^\s<>)\]]+"
    r"|(?<![\w.@])(?:[\w-]+\.)+(?:com|co\.uk|org|net|io|dev|ai|studio|me|xyz|app)"
    r"(?:/[^\s<>)\],]*)?", re.I)
# A profile page is contact details. It is not a thing they made.
_CONTACT_HOSTS = ("linkedin.com", "twitter.com", "x.com", "facebook.com",
                  "instagram.com")


def check_proof_links(docs: dict[str, str]) -> list[str]:
    """ADVISORY: a CV with nothing in it a reader can open and inspect."""
    out: list[str] = []
    for name, text in docs.items():
        if doc_class(name) != "cv":
            continue
        links = [m.group(0) for m in _LINK_RE.finditer(text)]
        # An email address survives the lookbehind above only rarely; drop any
        # token that a local part is still attached to.
        links = [l for l in links if "@" not in l]
        if not links:
            out.append(
                f"PROOF: {name} carries no link a reader can open. The profile holds a "
                f"repository and a site; a claim they can inspect outscores one they "
                f"cannot check.")
            continue
        if all(any(h in l.lower() for h in _CONTACT_HOSTS) for l in links):
            out.append(
                f"PROOF: the only link in {name} is a social profile, which is contact "
                f"details rather than work. Add the repository or the site.")
    return out


# ------------------------------------------------------- mirroring, not using
# The JD MATCH report is monotonic: more of the advert's vocabulary in the package
# can only ever raise coverage, so nothing in this file pushed back on stuffing.
#
# Calibrated 2026-09-16 over 80 packages, counting the most repeats of one JD word
# stem inside a SINGLE sentence or bullet: median 2, p90 3, max 4, and every 4 was a
# legitimate skills line ("**Data & Programming:** Python, SQL, data pipelines...")
# where the category label repeats its own subject. Stripping that label and flagging
# at 4 puts the threshold in an empty gap, exactly where SWAP_THRESHOLD sits. It
# fires on nothing in the corpus today, which is the point: this is a regression
# guard, not a cleanup.
_STUFF_MAX = 3
_LABEL = re.compile(r"^\s*[-*]?\s*\*\*[^*]{2,40}:?\*\*:?\s*")
_STEM_SUFFIX = re.compile(r"(?:ings|ing|ed|es|s|ions|ion|ive|al|ly)$")


def _stem(word: str) -> str:
    return _STEM_SUFFIX.sub("", word)[:7]


def check_over_alignment(docs: dict[str, str], jd_text: str) -> list[str]:
    """ADVISORY: one sentence leaning on the same JD word over and over."""
    jd_stems = {_stem(w) for w in jd_line_words(jd_text)}
    if not jd_stems:
        return []
    out: list[str] = []
    for name, text in docs.items():
        if doc_class(name) == "prose":
            continue
        for unit in re.split(r"(?<=[.!?])\s+|\n", text):
            body = _LABEL.sub("", unit)
            words = [_stem(w) for w in re.findall(r"[a-zA-Z][a-zA-Z+.#/-]{3,}", body.lower())]
            if len(words) < 6:
                continue
            counts: dict[str, int] = {}
            for w in words:
                if w in jd_stems:
                    counts[w] = counts.get(w, 0) + 1
            if not counts:
                continue
            stem, n = max(counts.items(), key=lambda kv: kv[1])
            if n > _STUFF_MAX:
                opening = " ".join(re.sub(r"\*\*", "", body).split()[:8])
                out.append(
                    f"OVER-ALIGNMENT: \"{opening}...\" leans on \"{stem}\" {n} times in one "
                    f"sentence. That reads as mirroring the advert rather than answering "
                    f"it, and the highest keyword coverage is not the best-performing "
                    f"coverage.  [{name}]")
    return out


# ------------------------------------------------ a responsibility is not a result
# SPECIFICITY has always been letter-only, so a CV of "Responsible for..." bullets
# passed clean. Same predicate, applied to the bullets under a role heading: the walk
# enters at a `###` role heading and leaves at the next `##`, so skills and education
# lines are never counted as claims about work done.
#
# Two calibration decisions, both measured 2026-09-16 over 176 CVs:
#
# 1. The letter gate asks whether a paragraph names a tool THE ADVERT named, which is
#    right for a letter and wrong for a CV: "Scripted Rhino, Grasshopper and Python
#    workflows" is specific whether or not the employer said Rhino. So the CV vocabulary
#    is widened with KNOWN_TECH. Before widening this flagged 152 of 181 packages,
#    mostly for naming their own tools.
# 2. It reports ONE ratio per CV, not one line per bullet. Per-bullet output was 369
#    lines across the corpus, which is not a finding, it is wallpaper. Bare-bullet share
#    runs median 20%, p75 40%, p90 50%, so the threshold sits at the p90 with clear air
#    below it: 13 of 176 CVs, worst 7 of 8 bullets. A CV where most of the work reads as
#    duties is a different document from one with two thin bullets in it.
_BARE_BULLET_SHARE = 0.5


def check_quantified_bullets(docs: dict[str, str], projects: set[str],
                             jd_tech: set[str]) -> list[str]:
    """ADVISORY: a CV whose experience bullets mostly describe duties, not results."""
    vocab = jd_tech | {t.lower() for t in KNOWN_TECH}
    out: list[str] = []
    for name, text in docs.items():
        if doc_class(name) != "cv":
            continue
        under_role = False
        total = 0
        bare: list[str] = []
        for line in text.splitlines():
            if line.startswith("## "):
                under_role = False
            elif line.startswith("### "):
                under_role = True
            if not under_role:
                continue
            m = re.match(r"\s*[-*]\s+(\S.*)$", line)
            if not m:
                continue
            flat = " ".join(m.group(1).split())
            if len(flat.split()) < 6:
                continue
            total += 1
            if not names_something(flat, projects, vocab):
                bare.append(flat)
        if total and len(bare) >= 2 and len(bare) / total > _BARE_BULLET_SHARE:
            opening = " ".join(re.sub(r"\*\*", "", bare[0]).split()[:8])
            out.append(
                f"QUANTIFY: {len(bare)} of {total} experience bullets in {name} name no "
                f"result: no number, no tool, no project. First: \"{opening}...\". Two "
                f"people with the same duties produce different results; only one of "
                f"them is on the page.")
    return out


def check_specificity(letter: str, projects: set[str], jd_tech: set[str]) -> list[str]:
    """ADVISORY: a body paragraph that names nothing. See the note above."""
    paras = letter_paragraphs(letter)
    issues = []
    # The opener is exempt: it sets the frame. So is the closer, once there is a
    # body between them: "I would like to show you X. My CV is attached" is a
    # hinge, and the first run over five packages flagged exactly that paragraph
    # five times and nothing else. A two-paragraph letter keeps its second
    # paragraph under the gate, because there it IS the argument.
    body = paras[1:-1] if len(paras) >= 3 else paras[1:]
    for p in body:
        flat = " ".join(p.split())
        if len(_SENTENCE_END.findall(flat)) <= 1:
            continue                         # a one-line hinge, not an argument
        if names_something(flat, projects, jd_tech):
            continue
        opening = " ".join(re.sub(r"\*\*", "", flat).split()[:8])
        issues.append(
            f"SPECIFICITY: paragraph '{opening}...' names nothing: no number, no "
            f"project of theirs, no tool the JD asked for. It reads as a template.")
    return issues


# Files inside a package that are working notes, never sent to an employer. This
# is an explicit DENY list, so an unrecognised filename is gated rather than
# skipped: one package's ScreenerAnswers.md went to an employer having never passed
# the truth gate, purely because the glob only matched CV*/CoverLetter*.
_INTERNAL = ("notes", "readme", "interviewprep", "talkingpoints", "checklist",
             "jd", "research", "draft", "scratch", "todo")

# Rehearsal and record artifacts: prep docs, cue cards, call transcripts, debriefs.
# Matched ANYWHERE in the stem rather than as a prefix, because these routinely carry
# a company or round prefix ("<Firm>_CallPrep", "CueCard_R2_Competency") and a
# prefix match silently misses every one of them.
#
# Widening a DENY list is normally the wrong direction, so the tokens here are ones
# that can only ever name an internal artifact. What is deliberately NOT here is
# anything the user actually sends: form and screener answers, follow-up and reply
# emails, withdrawal notes, an interview presentation. Those stay gated, and a test
# pins both halves. Getting this wrong in the permissive direction is how a
# ScreenerAnswers.md reached an employer having never passed the truth gate.
#
# The cost of the miss was not theoretical: prep docs were gated as sendable prose,
# so a package could hard-fail on an em-dash in a document only the user will ever
# read, and a verbatim transcript would be linted as if the interviewer's own words
# were the candidate's cover letter.
_INTERNAL_ANYWHERE = ("callprep", "cuecard", "callsheet", "callreview", "transcript",
                      "voiceprep", "videoprep", "testprep", "thinkaloud",
                      "modelanswers", "revisionpack", "debrief",
                      # match_stories.py output: an internal pick of interview stories
                      "storymatch")

# The captured job description. Written by tools/generate/save_jd.py, which owns the
# same constant; tests/quality/test_lint_application.py asserts the two agree, because
# a silent divergence would make this gate unfailable.
JD_FILENAME = "JD.md"


def is_internal(name: str) -> bool:
    stem = name.rsplit(".", 1)[0].lower().replace("_", "").replace("-", "").replace(" ", "")
    return (any(stem.startswith(k) for k in _INTERNAL)
            or any(k in stem for k in _INTERNAL_ANYWHERE))


def doc_class(name: str) -> str:
    """cv | letter | prose. Drives which checks apply and whether fit is measured."""
    low = name.lower()
    if low.startswith("cv"):
        return "cv"
    if low.startswith("coverletter"):
        return "letter"
    return "prose"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--package", type=Path, required=True, help="output/1_pending/<Company>_<Role>/")
    ap.add_argument("--jd", type=Path,
                    help=f"JD text file for the match report (default: the package's "
                         f"own {JD_FILENAME})")
    ap.add_argument("--allow-missing-jd", action="store_true",
                    help="permit a package with no JD.md (speculative applications only)")
    ap.add_argument("--min-scale", type=float, default=0.95,
                    help="fail if the rendered auto-fit scale drops below this")
    ap.add_argument("--strict", action="store_true",
                    help="exit non-zero on any issue (default: only on TRUTH/em-dash/confession)")
    args = ap.parse_args()

    if not args.package.is_dir():
        print(f"  error: --package is not a directory: {args.package}", file=sys.stderr)
        return 2
    docs = {p.name: p.read_text(encoding="utf-8")
            for p in sorted(args.package.glob("*.md")) if not is_internal(p.name)}
    if not docs:
        print(f"  error: no gateable .md documents in {args.package}", file=sys.stderr)
        return 2

    print(f"lint_application — {args.package.name}")
    print("=" * 62)
    # Print what is being gated, and as what. A silent skip is how ScreenerAnswers.md
    # reached an employer ungated.
    for name in docs:
        print(f"  gating  {name:<28} as {doc_class(name)}")
    skipped = [p.name for p in sorted(args.package.glob("*.md")) if is_internal(p.name)]
    if skipped:
        print(f"  internal, not gated: {', '.join(skipped)}")
    print()

    # TRUTH is HARD on the CV and the letter: those are pure claim documents,
    # where every tech name asserts experience. On other sent prose it is
    # ADVISORY, because a screener answer quotes the employer's question verbatim
    # ("have you worked with LangGraph, Spark, Databricks?") and answers it
    # honestly in phrasings no keyword heuristic will ever fully cover. Making it
    # hard there would mean the only way to pass was to delete the honest answer.
    claims = {n: t for n, t in docs.items() if doc_class(n) in ("cv", "letter")}
    canon, learning = canonical_corpus(), learning_terms()
    issues = check_truth(claims, canon, learning)
    # Staleness cuts the other way from TRUTH: hedging a certification the
    # profile records as completed. Hard on claim documents.
    # _profile() rather than a bare read_text(): the real profile is gitignored, so
    # on a fresh clone this line used to raise FileNotFoundError from inside main()
    # and take the whole lint down. Absent profile means no certifications to be
    # stale against, which is the correct answer, not an error.
    issues += check_stale_certs(claims, _profile().get("certifications", []))
    # ...and the mirror: claiming a credential the profile says is still in
    # progress. An employer can verify a certification; this is the cheapest
    # overclaim to catch and the most expensive to be caught at.
    issues += check_unearned_certs(claims, _profile().get("certifications", []))
    advisories = [i.replace("TRUTH:", "CHECK:", 1) for i in check_truth(
        {n: t for n, t in docs.items() if doc_class(n) == "prose"}, canon, learning)]

    # The package must carry the JD it was written against. This is a HARD failure
    # because the alternative — a note in the workflow — is exactly what the JD
    # capture already was, and it produced 118 packages with no JD in any of them.
    package_jd = args.package / JD_FILENAME
    if not package_jd.exists() and not args.allow_missing_jd:
        issues.append(
            f"JD: no {JD_FILENAME} in the package. Capture it: python "
            f"tools/generate/save_jd.py --input <jobs.json> --package {args.package} "
            f"(or --allow-missing-jd if this is speculative and has no JD).")

    # AI-ness (em-dashes, aphoristic closers, mirror-the-JD openers) applies to
    # ALL prose. CONFIDENCE does not: "never confess a gap" is a COVER-LETTER
    # rule, and a screener asked point-blank whether they have used Docker must be
    # able to say no. The file name is appended, never prepended: the hard-fail
    # test keys off the CATEGORY prefix, so a "X.md: " prefix would quietly
    # downgrade a real failure to advisory.
    written = [n for n in docs if doc_class(n) in ("letter", "prose")]
    for name in written:
        found = check_ai_ness(docs[name])
        if doc_class(name) == "letter":
            found += check_confidence(docs[name])
        issues += [f"{i}  [{name}]" for i in found] if len(written) > 1 else found
    # em-dashes anywhere at all, including every CV
    for name in docs:
        if doc_class(name) == "cv":
            em = docs[name].count(BANNED_EM_DASH)
            if em:
                issues.append(f"AI-NESS: {em} em-dash(es) in {name}.")
            issues += [f"{i}  [{name}]" if len(docs) > 1 else i
                       for i in check_cv_structure(docs[name])]

    issues += check_a_levels_line(docs)
    issues += check_placeholders(docs)
    handoffs = check_handoffs(docs)

    # An explicit --jd wins; otherwise the package's own JD.md drives both the match
    # report and the specificity gate's idea of which tools the employer named. It is
    # resolved here rather than at the match report because the specificity advisory
    # is printed with the other findings, above the fit table.
    jd_path = args.jd if args.jd else (package_jd if package_jd.exists() else None)
    if jd_path and not jd_path.exists():
        # A typo'd --jd used to skip the whole check and still print PASS.
        print(f"  error: --jd not found: {jd_path}", file=sys.stderr)
        return 2
    jd_tech = jd_technologies(
        jd_body(jd_path.read_text(encoding="utf-8"))) if jd_path else set()
    projects = project_tokens(_profile())
    specificity = []
    for name in docs:
        if doc_class(name) == "letter":
            specificity += [f"{i}  [{name}]" if len(docs) > 1 else i
                            for i in check_specificity(docs[name], projects, jd_tech)]

    # Three more advisories, sharing the specificity bucket's contract exactly:
    # printed with a "?", never part of the exit code, and each carries its own
    # file name because they can fire on any CV in a multi-document package.
    # PROOF and QUANTIFY reuse the letter gate's predicate; OVER-ALIGNMENT is the
    # ceiling the JD MATCH report has never had, since that report is monotonic.
    advice = check_proof_links(docs)
    advice += check_quantified_bullets(docs, projects, jd_tech)
    if jd_path:
        advice += check_over_alignment(
            docs, jd_body(jd_path.read_text(encoding="utf-8")))

    for i in issues:
        print(f"  ! {i}")
    for a in advisories:
        print(f"  ? {a} (advisory: sent prose, not a CV/letter claim)")
    for h in handoffs:
        print(f"  ? {h}")
    for s in specificity:
        print(f"  ? {s}")
    for a in advice:
        print(f"  ? {a}")
    if not issues:
        print("  truth / AI-ness / confidence: clean")

    print()
    fit_bad = False
    for name in docs:
        # Only one-page artifacts have a "fit". Screener answers and application
        # answers are prose of whatever length the employer's box allows;
        # measuring them through the CV renderer would fail them for being long.
        if doc_class(name) == "prose":
            continue
        pages, scale = measure_fit(args.package / name)
        if scale is None:
            continue
        flag = ""
        if pages and pages > 1:
            flag = "  <-- OVERFLOWS a page"; fit_bad = True
        elif scale < args.min_scale:
            flag = f"  <-- shrunken; CUT a block, do not rephrase"; fit_bad = True
        print(f"  fit  {name:<16} pages={pages} scale={scale:.3f}{flag}")

    # jd_path was resolved above, with the specificity gate. Before it had a default,
    # the report needed someone to remember an ad-hoc .tmp path, so the check that
    # measures coverage almost never ran.
    if jd_path:
        covered, missing = check_jd_match(
            docs, jd_body(jd_path.read_text(encoding="utf-8")))
        print(f"\n  JD match ({jd_path.name}): {len(covered)} covered / "
              f"{len(missing)} not evidenced")
        for m in missing[:8]:
            print(f"    not evidenced: {m}")
    else:
        print(f"\n  JD match: SKIPPED (no --jd and no {JD_FILENAME})")

    hard = [i for i in issues
            if i.startswith(("TRUTH", "CONFIDENCE", "JD:", "FORMAT", "PLACEHOLDER"))
            or "em-dash" in i]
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
