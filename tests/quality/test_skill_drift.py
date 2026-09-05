"""The profile must be a SUPERSET of every CV and letter. It quietly stopped being one.

A sweep on 2026-08-14 found 17 tool nouns claimed across output/ that
master_profile.json did not carry -- V-Ray in 19 documents, including
CV_Master_PartII.md itself. lint_application.py gates a package at write time
against the profile, so it could never see this: it only ever asked whether the
document overreaches the profile, never whether the profile had fallen behind.

These tests pin the three judgements the audit has to get right, because each one
was wrong in a draft and each failure mode is worse than no audit at all:
a note counted as evidence, an honest negation reported as a lie, and a letter's
addressee mistaken for a skill claim.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "quality"))

import audit_skill_drift as asd  # noqa: E402


def _profile(tmp_path: Path, payload: dict) -> Path:
    p = tmp_path / "master_profile.json"
    p.write_text(json.dumps(payload))
    return p


def _doc(tmp_path: Path, package: str, name: str, body: str) -> Path:
    d = tmp_path / "output" / package
    d.mkdir(parents=True, exist_ok=True)
    f = d / name
    f.write_text(body)
    return f


def test_flat_claim_absent_from_profile_is_drift(tmp_path):
    prof = _profile(tmp_path, {"skills": {"tools": ["Rhino"]}})
    doc = _doc(tmp_path, "Acme_Designer", "CV.md",
               "**Visualisation:** V-Ray, Enscape, Adobe Suite.")
    found = asd.scan([doc], asd.profile_corpus(prof))
    assert found["V-Ray"]["flat"], "a flat claim with no profile backing must surface"


def test_a_skill_the_profile_carries_is_not_reported(tmp_path):
    prof = _profile(tmp_path, {"skills": {"tools": ["V-Ray", "Rhino"]}})
    doc = _doc(tmp_path, "Acme_Designer", "CV.md", "**Visualisation:** V-Ray.")
    assert asd.scan([doc], asd.profile_corpus(prof)) == {}


def test_evidence_is_taken_from_skills_not_from_do_not_claim_notes(tmp_path):
    """The failure that would have made the audit useless.

    _ai_tooling_note names OpenAI precisely to forbid it; _evidence_notes names
    LangChain and CrewAI to forbid them. A whole-file substring corpus counted
    those as evidence, so writing "never claim X" was what licensed claiming X --
    and the audit went silent exactly where it should have shouted.
    """
    prof = _profile(tmp_path, {
        "skills": {"tools": ["Rhino"]},
        "_ai_tooling_note": "They does NOT use CrewAI. Never write CrewAI.",
    })
    doc = _doc(tmp_path, "Acme_AIEngineer", "CV.md",
               "**AI:** agent frameworks (CrewAI), prompt engineering.")
    found = asd.scan([doc], asd.profile_corpus(prof))
    assert found["CrewAI"]["flat"]


@pytest.mark.parametrize("line", [
    "I have not used ArchiCAD specifically, but my BIM grounding transfers.",
    "**Software:** AutoCAD, Rhino. ArchiCAD: learning.",
    "Revit (BIM; ArchiCAD readily picked up with training), AutoCAD.",
    "**Currently building:** ArchiCAD and cloud deployment.",
])
def test_an_honest_gap_is_a_learning_item_never_a_false_claim(tmp_path, line):
    """Reporting "I have not used ArchiCAD" as a fabrication would teach exactly
    the wrong lesson: it is the most honest sentence in the corpus. Hedged terms
    are a separate, non-failing class -- declare them in currently_learning."""
    prof = _profile(tmp_path, {"skills": {"tools": ["Rhino"]}})
    doc = _doc(tmp_path, "Acme_PartII", "CV.md", line)
    found = asd.scan([doc], asd.profile_corpus(prof))
    assert found["ArchiCAD"]["learning"] and not found["ArchiCAD"]["flat"]


def test_deep_learning_does_not_hedge_a_neighbouring_claim(tmp_path):
    """The ':(  learning' cue is punctuation-anchored so it cannot swallow this."""
    prof = _profile(tmp_path, {"skills": {"tools": ["Rhino"]}})
    doc = _doc(tmp_path, "Acme_MLEngineer", "CV.md",
               "Built deep learning pipelines in PyTorch for production inference.")
    found = asd.scan([doc], asd.profile_corpus(prof))
    assert found["PyTorch"]["flat"]


def test_the_addressee_company_is_not_a_skill_claim(tmp_path):
    """A letter TO OpenAI names OpenAI on every other line. That is who it is
    addressed to, not a tool the profile is missing."""
    prof = _profile(tmp_path, {"skills": {"tools": ["Rhino"]}})
    doc = _doc(tmp_path, "OpenAI_AIDeploymentEngineer", "CoverLetter.md",
               "I am applying to OpenAI because OpenAI ships fastest.")
    assert asd.scan([doc], asd.profile_corpus(prof)) == {}


def test_a_truncated_profile_refuses_instead_of_reporting_total_drift(tmp_path):
    import _cli
    bad = tmp_path / "master_profile.json"
    bad.write_text('{"skills": {"tools": ["Rhino"')
    with pytest.raises(_cli.CliError) as e:
        asd.profile_corpus(bad)
    assert e.value.code == _cli.EXIT_USAGE


def test_a_contrast_is_not_a_claim(tmp_path):
    """Positioning against a tool is some of the strongest writing in the corpus.

    "Having built the layer that LangGraph abstracts" says more than "LangGraph"
    ever would. Flagging it as a false claim would push every CV toward vaguer,
    safer prose, which is the opposite of what this audit is for.
    """
    prof = _profile(tmp_path, {"skills": {"tools": ["Rhino"]}})
    doc = _doc(tmp_path, "Acme_AIEngineer", "CoverLetter.md",
               "Having built the layer that LangGraph abstracts, I know what it does.")
    # Silent, not merely non-failing: a contrast needs no currently_learning entry
    # either. Asking them to declare an intent to learn LangGraph here would be
    # asking them to weaken the sentence.
    assert asd.scan([doc], asd.profile_corpus(prof)) == {}


def test_the_employers_own_product_is_not_a_skill_claim(tmp_path):
    """"the workflows Orbital Copilot transforms" names their product, not GitHub
    Copilot. Only "<company> <term>" is suppressed, so a bare mention still counts."""
    prof = _profile(tmp_path, {"skills": {"tools": ["Rhino"]}})
    ok = _doc(tmp_path, "Orbital_ProductEngineer", "CV.md",
              "the due-diligence workflows Orbital Copilot transforms")
    assert asd.scan([ok], asd.profile_corpus(prof)) == {}
    bare = _doc(tmp_path, "Orbital_ProductEngineer", "CoverLetter.md",
                "**AI tooling:** Claude Code, Copilot, Gemini.")
    assert asd.scan([bare], asd.profile_corpus(prof))["Copilot"]["flat"]


def test_the_audit_and_the_write_time_gate_share_one_watchlist():
    """Two lists would drift silently in the worst direction: a term this tool
    knows about but lint_application does not is a fabrication the audit reports
    and the gate waves through. That is exactly how ArcGIS, CrewAI and LlamaIndex
    reached sent CVs -- they were absent from KNOWN_TECH, so nothing checked them."""
    import lint_application
    assert asd.WATCHLIST is lint_application.KNOWN_TECH
    for term in ("ArcGIS", "CrewAI", "LlamaIndex"):
        assert term in asd.WATCHLIST, f"{term} was ruled out by the user; the gate must check it"


LEARNABLE = ("ArcGIS", "CrewAI", "LlamaIndex", "n8n", "Zapier",
             "Power Automate", "Microsoft Copilot")


def test_a_learnable_adjacent_tool_is_hedged_only_never_evidence(tmp_path):
    """The user's standing rule (2026-08-15): a tool that is easily learnable and
    adjacent to the current stack may appear in a CV or letter.

    That makes it a FLAT-vs-HEDGED question, not true-vs-false. A declared to-do
    may appear behind "Currently building:" and must stay OUT of the evidence
    corpus, or declaring an intent to learn a tool would silently license it as a
    flat skills-line entry, which is the overreach being caught.

    Built on a fixture rather than the live profile: the property is generic, and
    binding it to a gitignored file made it unrunnable on a fresh clone.
    """
    prof = _profile(tmp_path, {
        "skills": {"tools": ["Python", "Rhino"]},
        "currently_learning": list(LEARNABLE),
    })
    corpus, declared = asd.profile_corpus(prof), asd.learning_terms(prof)
    for term in LEARNABLE:
        assert any(asd._mentions(e, term) for e in declared), f"{term} must be declared"
        assert not asd._mentions(corpus, term), \
            f"{term} is a to-do but leaked into the evidence corpus"


@pytest.mark.parametrize("line,term", [
    ("Learning Power BI / DAX on top of an existing Power Query model.", "Power BI"),
    ("I am putting Vectorworks in place now so I arrive able to work in your files.", "Vectorworks"),
    ("Azure, Docker and CI/CD are areas I am actively learning.", "Azure"),
])
def test_a_hedge_that_attaches_to_the_term_still_counts(tmp_path, line, term):
    """These read as honest to any human and were reported as lies by a line-level
    regex, because the cue sits immediately before the term rather than in the
    sentence's shape. "deep learning" is why the naive fix was unavailable."""
    prof = _profile(tmp_path, {"skills": {"tools": ["Rhino"]}})
    doc = _doc(tmp_path, "Acme_Analyst", "CV.md", line)
    found = asd.scan([doc], asd.profile_corpus(prof))
    assert found[term]["learning"] and not found[term]["flat"]


def test_a_declared_todo_stated_flat_is_still_drift(tmp_path):
    """The whole point of the distinction. Declaring pandas as a to-do does not
    license "Python (pandas, data wrangling)" on a skills line."""
    prof = _profile(tmp_path, {"skills": {"tools": ["Rhino"]},
                               "currently_learning": ["pandas"]})
    doc = _doc(tmp_path, "Acme_DataAnalyst", "CV.md",
               "**Data & Tools:** Python (pandas, data wrangling), Power Query.")
    found = asd.scan([doc], asd.profile_corpus(prof), asd.learning_terms(prof))
    assert found["pandas"]["flat"]


def test_a_declared_todo_stated_as_a_todo_is_silent(tmp_path):
    prof = _profile(tmp_path, {"skills": {"tools": ["Rhino"]},
                               "currently_learning": ["vector databases (Pinecone, pgvector)"]})
    doc = _doc(tmp_path, "Acme_AIEngineer", "CV.md",
               "**Currently building:** Pinecone and pgvector for RAG at scale.")
    # Matched inside the parenthesised entry: the declaration carries its scope.
    assert asd.scan([doc], asd.profile_corpus(prof), asd.learning_terms(prof)) == {}


@pytest.mark.owner
def test_the_live_profile_and_output_tree_agree_on_the_hedged_terms():
    """Regression on the OWNER'S real corpus: no NEW flat drift may appear.

    Every known claim is named so this test STATES the debt rather than hiding it,
    and fails the moment a new one is introduced. Some are ruled-out fabrications
    left in place because the documents are already sent and are the record of what
    the employer holds; the rest await the user's call.

    Marked `owner` and deselected by default: its subject is the real profile and
    the real package tree, both gitignored, so it cannot be fixtured without
    testing nothing. It also used to pass VACUOUSLY on a clone — rglob returned
    nothing, so the empty set was trivially a subset of `known` and the suite went
    green having audited zero documents. The `assert docs` below is what stops that
    ever reading as a pass again.

        python -m pytest -m owner
    """
    known = {"LlamaIndex", "CrewAI", "ArcGIS", "Zapier", "Copilot", "n8n",
             "Docker", "Azure", "pandas", "Vertex AI", "Terraform"}
    prof = ROOT / "profile" / "master_profile.json"
    assert prof.exists(), "owner-only test: no real profile present"
    docs = sorted(p for p in (ROOT / "output").rglob("*.md")
                  if p.name.startswith(("CV", "CoverLetter", "FollowUp")))
    assert docs, "output/ holds no packages — this audit must never green-out empty"
    found = asd.scan(docs, asd.profile_corpus(prof), asd.learning_terms(prof))
    flat = {t for t, r in found.items() if r["flat"]}
    assert flat <= known, f"new unevidenced claim(s): {sorted(flat - known)}"


def test_extending_a_skill_is_a_to_do_not_a_claim(tmp_path):
    """The user's ruling, 2026-08-19: it is okay to state that a skill is being
    extended. One sent letter said "I am extending that side through
    Rhino.Inside.Revit and Dynamo" and the audit read it as a flat claim.
    """
    prof = _profile(tmp_path, {"skills": {"tools": ["Revit", "AutoCAD"]},
                               "currently_learning": ["Rhino.Inside.Revit", "Dynamo for Revit"]})
    doc = _doc(tmp_path, "Northgate_ArchitecturalAssistant", "CoverLetter.md",
               "I work in Revit and AutoCAD, and I am extending that side "
               "through Rhino.Inside.Revit and Dynamo.")
    assert asd.scan([doc], asd.profile_corpus(prof), asd.learning_terms(prof)) == {}


def test_extending_an_object_is_still_a_flat_claim(tmp_path):
    """The cue is first-person development, not the verb alone. "extending the
    API with Docker" claims Docker and must stay reported."""
    prof = _profile(tmp_path, {"skills": {"tools": ["Rhino"]}, "currently_learning": []})
    doc = _doc(tmp_path, "Acme_Eng", "CV.md",
               "Built the service, extending the API with Docker and Redis.")
    found = asd.scan([doc], asd.profile_corpus(prof), asd.learning_terms(prof))
    assert found["Docker"]["flat"]


def test_the_two_gates_share_one_hedge_definition():
    """lint_application and audit_skill_drift disagreed until 2026-08-19: the
    linter accepted only a "Currently building:" line prefix, so the same
    sentence passed one gate and failed the other."""
    import lint_application
    line = "I am extending that side through Docker."
    assert asd.is_hedged(line, "Docker")
    assert not lint_application.check_truth(
        {"CoverLetter.md": line}, canon="", learning={"docker"})


def test_hedging_a_completed_certification_is_stale(tmp_path):
    """2026-08-23: 15 sent CVs said "CS50 ... (in progress)"; all predated the
    Jul 2026 award, so each was true when sent — but tailoring copies precedent
    packages, so the first post-award CV tailored from a June package would have
    shipped the understatement. Gate the path, not the luck. Truth checks only
    catch overclaiming; this is the reverse direction."""
    import lint_application as lint
    certs = ["CS50's Introduction to Databases with SQL — Harvard (Jul 2026)",
             "BIM Professional Certification (Revit, Navisworks) — NTU (in progress)"]
    stale = lint.check_stale_certs(
        {"CV.md": "CS50 Databases with SQL (HarvardX, in progress)"}, certs)
    assert stale and "STALE" in stale[0]
    # one line holding a completed cert AND a genuinely in-progress one is clean:
    # the claim is the span since the last separator, never the whole line
    ok = lint.check_stale_certs(
        {"CV.md": "CS50 Databases/SQL (Harvard) / Revit & Navisworks BIM (in progress)"},
        certs)
    assert ok == []
