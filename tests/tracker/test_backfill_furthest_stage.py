"""notes_evidence() false positives found running the real backfill on
2026-09-10: the scorer's own "interview risk"/"interview signals" phrase is on
nearly every scored row, and a note calibrating one row's score against
ANOTHER company's outcome ("Northgate interview came at 42") read as this
row's own evidence. Six rows were about to be wrongly bumped to Interview,
two of them not even submitted yet. Regression coverage so the veto list
can't quietly narrow back to missing these. Company names here are the
roster (CLAUDE.md), not any row that was actually in the tracker."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from tracker.backfill_furthest_stage import notes_evidence  # noqa: E402

FALSE_POSITIVES = [
    ("Trad-SWE interview risk: none. Package output/1_pending/Beacon/.",
     "score-dimension label, not an event"),
    ("AI signals: agentic+evaluation. NO trad-SWE interview signals in the JD.",
     "score-dimension label, not an event"),
    ("Score 42 is median for him (Northgate interview came at 42, Calder at 30).",
     "another row's outcome, cited for calibration"),
    ("Tailored 2026-09-08, NOT yet submitted. Trad-SWE interview risk: none.",
     "not submitted; scorer phrase only"),
    ("status check + short-notice interview availability + graceful-exit ask",
     "asking about availability, not confirming one happened"),
]

TRUE_POSITIVES = [
    "Phone interview 09/09, went well, awaiting feedback.",
    "Interviewed 03/09 for the AI Engineer role.",
    "Post-technical panel now, second stage booked.",
]

NEGATIVES = [
    "No interview, rejected at CV sift.",
    "Interview process 3-4 rounds per the advert.",
    "Next step is a call with the hiring manager.",
]


@pytest.mark.parametrize("notes,reason", FALSE_POSITIVES)
def test_scorer_language_and_cross_row_refs_are_not_evidence(notes, reason):
    assert notes_evidence(notes) is None, f"false positive: {reason}"


@pytest.mark.parametrize("notes", TRUE_POSITIVES)
def test_real_interview_language_still_matches(notes):
    assert notes_evidence(notes) is not None


@pytest.mark.parametrize("notes", NEGATIVES)
def test_advertised_process_and_explicit_denials_still_vetoed(notes):
    assert notes_evidence(notes) is None
