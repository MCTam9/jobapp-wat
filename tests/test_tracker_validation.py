"""Value validation on the two tracker write paths.

set_fields.py checked only that the column NAME existed, never the value, which
made it the path of least resistance for an agent and the route by which three
mutually incompatible cv_version formats reached the live tracker. And
sheets_upsert_job.py warned about everything while blocking on nothing, unless
--require-complete was passed, which appeared in no workflow doc.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "tracker"))

import set_fields as SF  # noqa: E402
import sheets_upsert_job as UP  # noqa: E402
from _sheets import ARTIFACT_SHAPE  # noqa: E402

REAL_ARTIFACT = "output/2_active/Northgate_PartII/CV.pdf"


@pytest.fixture(autouse=True)
def _fake_repo(tmp_path, monkeypatch):
    """Point the artifact checks at a tmp tree. These used to resolve against the
    real gitignored output/, so the suite depended on one of the user's live
    packages existing and broke the moment it moved."""
    real = tmp_path / REAL_ARTIFACT
    real.parent.mkdir(parents=True)
    real.write_bytes(b"%PDF-1.4")
    (tmp_path / "output" / "2_active" / "Northgate_PartII_dir").mkdir(parents=True)
    monkeypatch.setattr(SF, "_REPO", tmp_path)
    monkeypatch.setattr(UP, "_REPO", tmp_path)
    return tmp_path


@pytest.mark.parametrize("bad", [
    "PartII_Architectural_Assistant",                      # bare directory
    "FarshidMoussavi_ArchitecturalDesigner (Part II)",     # dir + parenthetical
    "output/2_active/Northgate_PartII",                           # dir, passed .exists()
    "output/Northgate_PartII/CV.pdf",                         # legacy flat form
    "output/2_active/NoSuchPackage/CV.pdf",                    # canonical but absent
])
def test_bad_artifact_paths_are_refused(bad):
    assert SF._validate("cv_version", bad) is not None


def test_the_canonical_artifact_path_is_accepted():
    assert SF._validate("cv_version", REAL_ARTIFACT) is None


@pytest.mark.parametrize("key,bad", [
    ("status", "Applyed"), ("sector", "Technology"), ("match_score", "250"),
    ("match_score", "high"), ("applied", "31 July 2026"), ("link", "dezeenjobs.com/x"),
])
def test_bad_values_are_refused(key, bad):
    assert SF._validate(key, bad) is not None


@pytest.mark.parametrize("key,ok", [
    ("status", "Applied"), ("sector", "A/D"), ("match_score", "0"),
    ("match_score", "100"), ("applied", "2026-07-31"), ("applied", "31/07/2026"),
    ("link", "https://x/1"), ("notes", "anything at all"),
])
def test_good_values_pass(key, ok):
    assert SF._validate(key, ok) is None


def test_blanking_a_cell_is_always_allowed():
    assert SF._validate("status", "") is None


# --------------------------------------------------------------------------- #
# Conditional severity in the upsert path
# --------------------------------------------------------------------------- #
def test_a_raw_scraped_row_only_warns():
    """Otherwise every routine scrape upsert would abort: scraped rows have no
    Sector/Salary until the agent triages them."""
    hard, soft = UP.validate_jobs([{"company": "Acme", "position": "Engineer"}])
    assert hard == [] and len(soft) == 2


def test_a_tailored_row_with_a_broken_path_is_hard():
    hard, _ = UP.validate_jobs([{"company": "Acme", "sector": "Tech", "salary": "£1",
                                 "match_score": "80", "cv_version": "Acme_Engineer"}])
    assert hard and ARTIFACT_SHAPE in hard[0]


def test_a_tailored_row_pointing_at_a_directory_is_hard():
    """.exists() accepted this; .is_file() is the fix."""
    hard, _ = UP.validate_jobs([{"company": "W", "sector": "A", "salary": "£1",
                                 "match_score": "40", "cv_version": "output/2_active/Northgate_PartII"}])
    assert hard


def test_a_tailored_row_with_no_score_is_hard():
    hard, _ = UP.validate_jobs([{"company": "W", "sector": "A", "salary": "£1",
                                 "cv_version": REAL_ARTIFACT}])
    assert any("match_score" in h for h in hard)


def test_a_complete_tailored_row_is_clean():
    hard, soft = UP.validate_jobs([{"company": "W", "sector": "A", "salary": "£1",
                                    "match_score": "40", "cv_version": REAL_ARTIFACT}])
    assert hard == [] and soft == []


# --------------------------------------------------------------------------- #
# Title-only scores must not reach the tracker. score_match computes has_jd, but
# it is not a tracker column, so a stale pre-rank is indistinguishable from a
# full-JD score once written. Orbital sat at "4" until a re-score put it at 50.
# --------------------------------------------------------------------------- #
def _upsert_scores(jobs, argv_extra=()):
    import _cli
    from unittest.mock import MagicMock, patch
    argv = ["sheets_upsert_job.py", "--input", "x.json", "--dry-run", *argv_extra]
    with patch.object(sys, "argv", argv), \
         patch.object(UP, "load_jobs", lambda p: jobs), \
         patch.object(UP, "resolve_sheet_id", lambda a: "sid"), \
         patch.object(UP, "get_sheets_service", MagicMock()), \
         patch.object(UP, "ensure_header", MagicMock()), \
         patch.object(UP, "read_existing_rows", lambda *a, **k: []):
        UP.main()
    return jobs


def test_a_title_only_score_is_dropped():
    jobs = [{"company": "Orbital", "position": "Product Engineer",
             "match_score": 4, "has_jd": False, "sector": "Tech", "salary": "£1"}]
    assert "match_score" not in _upsert_scores(jobs)[0]


def test_a_full_jd_score_is_kept():
    jobs = [{"company": "Orbital", "position": "Product Engineer",
             "match_score": 50, "has_jd": True, "sector": "Tech", "salary": "£1"}]
    assert _upsert_scores(jobs)[0]["match_score"] == 50


def test_allow_title_only_score_opts_back_in():
    jobs = [{"company": "Orbital", "position": "Product Engineer",
             "match_score": 4, "has_jd": False, "sector": "Tech", "salary": "£1"}]
    assert _upsert_scores(jobs, ["--allow-title-only-score"])[0]["match_score"] == 4
