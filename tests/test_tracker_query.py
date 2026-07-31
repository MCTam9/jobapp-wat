"""Unit tests for tools/tracker/query.py — pure filter + audit logic, no network.

The audit exists because nothing reconciled the tracker against output/. Three
mutually incompatible cv_version formats were live simultaneously
(output/X/CV.pdf, 'Name (Part II)', bare 'Name'), the only check being
`.exists()`, which accepts a directory as readily as a file.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "tracker"))

import query as Q  # noqa: E402

ROWS = [
    {"_row": 2, "company": "Plinth", "position": "Full Stack Developer", "status": "New",
     "sector": "Tech", "salary": "£90,000+", "link": "https://x/1", "match_score": "80",
     "cv_version": "", "cover_letter": ""},
    {"_row": 3, "company": "Woldon Architects", "position": "Part 2 Assistant",
     "status": "Applied", "sector": "A", "salary": "Competitive", "link": "https://x/2",
     "match_score": "40", "cv_version": "output/Woldon_PartII/CV.pdf", "cover_letter": ""},
    {"_row": 4, "company": "Acme", "position": "Engineer", "status": "New", "sector": "",
     "salary": "", "link": "https://x/1", "match_score": "", "cv_version": "", "cover_letter": ""},
]


def test_filter_by_status_is_case_insensitive_and_multi():
    assert [r["_row"] for r in Q.filter_rows(ROWS, status="new")] == [2, 4]
    assert len(Q.filter_rows(ROWS, status="New,Applied")) == 3


def test_filter_company_is_anchored():
    """'Acme' must not match via a naked substring somewhere else."""
    assert [r["_row"] for r in Q.filter_rows(ROWS, company="Acme")] == [4]
    assert Q.filter_rows(ROWS, company="Plin") == []


def test_filter_missing_finds_blank_columns():
    assert [r["_row"] for r in Q.filter_rows(ROWS, missing=["sector", "salary"])] == [4]


def test_filters_are_anded():
    assert Q.filter_rows(ROWS, status="New", sector="Tech")[0]["_row"] == 2


def _cats(rows, packages=()):
    return {c for c, _ in Q.audit(list(rows), [Path(p) for p in packages])}


def test_audit_flags_a_bare_directory_as_a_bad_artifact_path():
    """`.exists()` passed these, which is how three formats coexisted."""
    row = dict(ROWS[1], cv_version="PartII_Architectural_Assistant")
    assert "artifact-format" in _cats([row])


def test_audit_flags_the_parenthetical_format():
    row = dict(ROWS[1], cv_version="FarshidMoussavi_ArchitecturalDesigner (Part II)")
    assert "artifact-format" in _cats([row])


def test_audit_accepts_the_canonical_format():
    assert "artifact-format" not in _cats([ROWS[1]])


def test_audit_flags_a_canonical_path_that_does_not_exist():
    row = dict(ROWS[1], cv_version="output/NoSuchPackage/CV.pdf")
    assert "artifact-missing" in _cats([row])


def test_audit_flags_duplicate_links():
    assert "duplicate" in _cats(ROWS)


def test_audit_flags_a_tailored_row_with_no_score():
    row = dict(ROWS[1], match_score="")
    assert "score" in _cats([row])


def test_audit_flags_a_non_canonical_status():
    row = dict(ROWS[0], status="Applyed")
    assert "status" in _cats([row])


def test_audit_flags_near_duplicate_package_dirs():
    """SOM_Intermediate_Designer vs SOM_IntermediateDesigner: one is stale, and
    the tracker pointed at the older of the two."""
    cats = _cats([ROWS[1]], ["output/SOM_Intermediate_Designer", "output/SOM_IntermediateDesigner"])
    assert "duplicate-package" in cats


def test_audit_flags_a_package_with_no_tracker_row():
    """The reverse direction: validate_jobs only ever checked tailor -> log."""
    cats = _cats([ROWS[0]], ["output/Orphaned_Package"])
    assert "orphan-package" in cats


def test_audit_is_quiet_on_a_clean_row():
    assert _cats([ROWS[1]], ["output/Woldon_PartII"]) == set()
