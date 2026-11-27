"""Tests for the shared job I/O (tools/_jobio.py) and the tracker upsert validator —
the pipeline-correctness fixes for silent data-shape drops and blank tracker rows.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from _jobio import as_job_list, normalize_job, load_jobs  # noqa: E402


def test_bare_job_dict_is_wrapped_not_dropped():
    # The regression: a single bare job dict (old `--url` output) must NOT vanish.
    bare = {"title": "AI Engineer", "company": "WSP", "description": "x", "link": "u"}
    jobs = as_job_list(bare, source="t")
    assert len(jobs) == 1
    assert jobs[0]["position"] == "AI Engineer"   # title mirrored to position


def test_envelope_and_list_pass_through():
    assert len(as_job_list([{"position": "a", "company": "c"}])) == 1
    assert len(as_job_list({"jobs": [{"position": "a"}, {"position": "b"}]})) == 2


def test_unknown_shape_raises_loudly():
    with pytest.raises(ValueError):
        as_job_list({"foo": "bar"}, source="t")        # not a job, not an envelope
    with pytest.raises(ValueError):
        as_job_list(42, source="t")


def test_normalize_mirrors_aliases():
    assert normalize_job({"title": "X"})["position"] == "X"
    assert normalize_job({"position": "X"})["title"] == "X"
    assert normalize_job({"score": 21})["match_score"] == 21
    assert normalize_job({"match_score": 30})["score"] == 30
    # never overwrites an existing value
    assert normalize_job({"title": "X", "position": "Y"})["position"] == "Y"


def test_load_jobs_roundtrip(tmp_path):
    p = tmp_path / "j.json"
    p.write_text('{"title": "Data Scientist", "company": "Acme", "link": "u"}')
    jobs = load_jobs(p)
    assert jobs[0]["position"] == "Data Scientist"


def test_validate_jobs_flags_and_passes():
    """validate_jobs returns (hard, soft): severity depends on what the row IS.
    A tailored row with a broken artifact pointer is a hard abort; a raw scraped
    row with no Sector/Salary yet only warns, or every scrape upsert would fail."""
    from tracker.sheets_upsert_job import validate_jobs
    # canonical shape, but nothing on disk -> the missing-file branch
    hard, soft = validate_jobs([{"company": "X", "position": "Y",
                                 "cv_version": "output/2_active/does_not_exist/CV.pdf"}])
    assert any("Sector is blank" in i for i in soft)
    assert any("Salary is blank" in i for i in soft)
    assert any("match_score" in i for i in hard)
    assert any("not a file" in i for i in hard)

    # the pre-2026-07-31 flat form is refused on SHAPE, before disk is consulted
    hard, _ = validate_jobs([{"company": "X", "position": "Y", "sector": "Tech",
                              "salary": "£1", "match_score": "50",
                              "cv_version": "output/does_not_exist/CV.pdf"}])
    from _sheets import ARTIFACT_SHAPE
    assert any(ARTIFACT_SHAPE in i for i in hard)
    hard, soft = validate_jobs([{"company": "X", "position": "Y",
                                 "sector": "Tech", "salary": "£50k"}])
    assert hard == [] and soft == []
