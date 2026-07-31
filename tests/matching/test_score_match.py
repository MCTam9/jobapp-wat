"""Regression tests for the score_match matcher fix (2026-07-29).

Locks the two defects that made a strong fit (Orbital) score 4:
  - short tokens matched inside unrelated words ('ai' in 'detail'/'email');
  - punctuation/spacing variants and high-value synonyms were missed.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "matching"))
from score_match import build_matchers, score_job, _norm, _covers  # noqa: E402

PROFILE_KW = [
    "ai agents", "llm", "react", "next.js", "typescript", "full-stack",
    "real estate investment", "python", "revit", "sql",
]
M = build_matchers(PROFILE_KW)


def _hits(text):
    return {kw for kw, rx in M if rx.search(_norm(text))}


def test_short_token_not_matched_inside_words():
    # 'ai' must NOT fire on detail/email/chair/staircase; 'sql' not inside 'mysql-ish' prose.
    assert not _hits("we detail our email campaign in a chair by the staircase")


def test_bare_ai_synonym_credits_ai_agents():
    assert "ai agents" in _hits("strong enthusiasm for AI in production")
    assert "ai agents" in _hits("we use artificial intelligence heavily")


def test_react_and_nextjs_variants():
    assert "react" in _hits("built with ReactJS")
    assert "react" in _hits("built with React")
    assert "next.js" in _hits("shipped on Next.js")
    assert "next.js" in _hits("shipped on nextjs")
    assert "next.js" in _hits("shipped on next js")


def test_real_estate_synonym():
    assert "real estate investment" in _hits("software for commercial real estate law")


def test_word_boundary_keeps_sql_clean():
    assert "sql" in _hits("experience with SQL databases")
    assert "sql" not in _hits("a mysqlish orm wrapper")  # no standalone 'sql' token


def test_strong_jd_beats_control_and_scores_fairly():
    strong = {"position": "Product Engineer",
              "description": "Build with React, TypeScript or Next.js; integrate AI models "
                             "into production; real estate domain."}
    control = {"position": "Office Administrator",
               "description": "attention to detail across email campaigns; chair meetings; "
                              "maintain a logistics spreadsheet"}
    s_strong = score_job(strong, M)["score"]
    s_control = score_job(control, M)["score"]
    assert s_control == 0
    assert s_strong >= 40  # a genuine multi-skill fit is a clear contender, not the teens


def test_gaps_use_boundary_matching():
    job = {"position": "Engineer", "description": "python role",
           "jd_keywords": ["python", "kubernetes", "email campaigns"]}
    out = score_job(job, M)
    assert "python" not in out["gaps"]          # evidenced -> not a gap
    assert "kubernetes" in out["gaps"]           # genuinely missing -> a gap
