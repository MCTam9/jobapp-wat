"""Screening bank: recurring multiple-choice screening answers decided ONCE and stored
in profile/application_answers.json, instead of re-derived from the master profile on
every form (a judgement remade repeatedly is a judgement that drifts).

The properties that matter are the safety ones: the per-run answers file must always
win, an answer matching no live option must be skipped rather than guessed, and the
`evidence` documentation must never reach a form.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from apply import form_fill_fields as ff  # noqa: E402

Q = "Which best describes your experience building backend systems in production?"
OPT_A = "I have owned and shipped backend services used in production, including design and operational responsibility"
OPT_B = "I have contributed significantly to production backend systems but did not own them end-to-end"

APP = {"screening": {Q: {"answer": OPT_A, "evidence": "FastAPI publish service; 9-table schema"}}}


def _radio(label, options, name="q1"):
    return {"fields": [{"selector": "#q1", "type": "radio", "label": label,
                        "options": options, "name": name, "canonical_key": None}]}


def test_norm_label_absorbs_asterisk_whitespace_and_punctuation():
    # Forms render the same question with a required marker, stray spaces, a colon.
    assert ff._norm_label("Backend experience?*") == ff._norm_label("  Backend   experience ")
    assert ff._norm_label("Level of English:") == ff._norm_label("Level of English")


def test_screening_answers_flattens_both_entry_shapes():
    got = ff.screening_answers({"screening": {"Q one": {"answer": "yes"}, "Q two": "no"}})
    assert got == {"q one": "yes", "q two": "no"}


def test_screening_answers_skips_blanks_and_notes():
    # A blank answer is an UNDECIDED question: it must be omitted so the field is
    # skipped and reported, never fabricated. `_notes` is documentation, not an answer.
    got = ff.screening_answers({"screening": {"Q": {"answer": "  "}, "_notes": "read me"}})
    assert got == {}


def test_stored_answer_fills_a_recurring_radio():
    plan = ff.resolve_fills(_radio(Q + " *", [OPT_A, OPT_B]), {}, APP, {}, None, None)
    assert [a["action"] for a in plan["actions"]] == ["check"]
    assert OPT_A in plan["actions"][0]["selector"]


def test_per_run_answer_overrides_the_bank():
    # The whole point of a FALLBACK: a role-specific answer authored today must beat
    # the stored default, or the bank silently overrides my current judgement.
    answers = {"free_text": {Q + " *": OPT_B}}
    plan = ff.resolve_fills(_radio(Q + " *", [OPT_A, OPT_B]), answers, APP, {}, None, None)
    assert OPT_B in plan["actions"][0]["selector"]


def test_no_option_match_is_skipped_never_guessed():
    # Same question, but this form offers wholly different options. Guessing here is
    # how a false claim reaches a submitted application.
    plan = ff.resolve_fills(_radio(Q, ["Yes", "No"]), {}, APP, {}, None, None)
    assert plan["actions"] == []
    assert [s["reason"] for s in plan["skipped"]] == ["no_option_match"]


def test_evidence_text_never_reaches_the_form():
    plan = ff.resolve_fills(_radio(Q, [OPT_A, OPT_B]), {}, APP, {}, None, None)
    blob = repr(plan)
    assert "FastAPI publish service" not in blob


def test_absent_bank_changes_nothing():
    plan = ff.resolve_fills(_radio(Q, [OPT_A, OPT_B]), {}, {}, {}, None, None)
    assert plan["actions"] == []


@pytest.mark.parametrize("name", ["application_answers.json",
                                  "application_answers.sample.json"])
def test_store_entries_are_shaped_and_evidenced(name):
    """Every screening entry carries a non-empty answer AND the evidence that
    justifies it.

    Runs over the real store when it exists AND over the committed sample, which
    means the sample can no longer rot: a schema change that breaks a new user's
    first run now fails here. The real file is gitignored, so it is skipped rather
    than required — a clean clone must be able to run the suite."""
    import json
    path = ROOT / "profile" / name
    if not path.exists():
        pytest.skip(f"{name} not present (gitignored)")
    store = json.loads(path.read_text())
    block = store.get("screening") or {}
    entries = {k: v for k, v in block.items() if not k.startswith("_")}
    assert entries, "screening block is empty"
    for label, entry in entries.items():
        assert isinstance(entry, dict), f"{label}: use the {{answer, evidence}} form"
        assert entry.get("answer", "").strip(), f"{label}: blank answer"
        assert entry.get("evidence", "").strip(), f"{label}: answer with no evidence"
        # A bare letter would substring-match almost any option on a live form.
        assert len(entry["answer"].strip()) > 3, f"{label}: store option TEXT, not a letter"
