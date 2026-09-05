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
    {"_row": 3, "company": "Northgate Architects", "position": "Part 2 Assistant",
     "status": "Applied", "sector": "A", "salary": "Competitive", "link": "https://x/2",
     "match_score": "40", "cv_version": "output/sent/Northgate_PartII/CV.pdf", "cover_letter": ""},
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
    row = dict(ROWS[1], cv_version="output/sent/NoSuchPackage/CV.pdf")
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
    cats = _cats([ROWS[1]], ["output/sent/SOM_Intermediate_Designer",
                      "output/sent/SOM_IntermediateDesigner"])
    assert "duplicate-package" in cats


def test_audit_flags_a_package_with_no_tracker_row():
    """The reverse direction: validate_jobs only ever checked tailor -> log."""
    cats = _cats([ROWS[0]], ["output/Orphaned_Package"])
    assert "orphan-package" in cats


def test_audit_is_quiet_on_a_clean_row(tmp_path, monkeypatch):
    pkg = tmp_path / "output" / "sent" / "Northgate_PartII"
    pkg.mkdir(parents=True)
    (pkg / "CV.pdf").write_bytes(b"%PDF-1.4")
    monkeypatch.setattr(Q, "_REPO", tmp_path)
    assert _cats([ROWS[1]], [str(pkg)]) == set()


# --------------------------------------------------------------------------- #
# THE regression tests for the pending/sent layout.
#
# query.py used to parse package names in two independent places: _packages()
# (a one-level iterdir) and a private regex over the artifact cells. Under
# nesting BOTH degrade to {"pending","sent"} -- consistently -- so
# set(names) - linked_dirs is empty, and the orphan and duplicate-package audits
# silently cancel out. --audit would exit 0 and report nothing while every
# package went unreconciled: the drift detector stops detecting, quietly.
# --------------------------------------------------------------------------- #
def test_packages_returns_package_dirs_not_state_dirs(tmp_path, monkeypatch):
    """If this fails, _packages() is returning ['pending','sent'] and every
    package-level audit below has silently become a no-op."""
    (tmp_path / "output" / "pending" / "Acme_Engineer").mkdir(parents=True)
    (tmp_path / "output" / "sent" / "Beta_Analyst").mkdir(parents=True)
    (tmp_path / "output" / "pending" / ".tmp").mkdir()
    monkeypatch.setattr(Q, "_REPO", tmp_path)
    assert {p.name for p in Q._packages()} == {"Acme_Engineer", "Beta_Analyst"}


def test_packages_surfaces_a_stray_at_the_old_flat_location(tmp_path, monkeypatch):
    """An agent following a stale doc writes to output/<Pkg>/. If _packages()
    only walked the state dirs, that package would be invisible, not merely
    unflagged."""
    (tmp_path / "output" / "sent" / "Beta_Analyst").mkdir(parents=True)
    (tmp_path / "output" / "Legacy_Package").mkdir(parents=True)
    monkeypatch.setattr(Q, "_REPO", tmp_path)
    assert "Legacy_Package" in {p.name for p in Q._packages()}
    cats = {c for c, _ in Q.audit([], Q._packages())}
    assert "stray-package" in cats


def test_the_orphan_audit_is_not_vacuous(tmp_path, monkeypatch):
    """Both directions, against the REAL _packages(), so the two vocabularies
    cannot degrade in lockstep. Either assertion alone passes trivially."""
    (tmp_path / "output" / "pending" / "Linked_Role").mkdir(parents=True)
    (tmp_path / "output" / "pending" / "Unlinked_Role").mkdir(parents=True)
    (tmp_path / "output" / "pending" / "Linked_Role" / "CV.pdf").write_bytes(b"x")
    monkeypatch.setattr(Q, "_REPO", tmp_path)
    rows = [{"_row": 2, "company": "Linked", "position": "Role", "status": "New",
             "sector": "Tech", "salary": "£1", "match_score": "50",
             "cv_version": "output/pending/Linked_Role/CV.pdf", "cover_letter": ""}]
    msgs = {m for c, m in Q.audit(rows, Q._packages()) if c == "orphan-package"}
    assert any("Unlinked_Role" in m for m in msgs), "an unclaimed package must fire"
    assert not any("Linked_Role" in m for m in msgs), "a claimed package must not"


def test_misplaced_package_is_flagged(tmp_path, monkeypatch):
    """Applied means sent/. A package sitting in pending/ with an Applied row is
    the drift this layout exists to prevent."""
    (tmp_path / "output" / "pending" / "Acme_Engineer").mkdir(parents=True)
    (tmp_path / "output" / "pending" / "Acme_Engineer" / "CV.pdf").write_bytes(b"x")
    monkeypatch.setattr(Q, "_REPO", tmp_path)
    rows = [{"_row": 2, "company": "Acme", "position": "Engineer", "status": "Applied",
             "sector": "Tech", "salary": "£1", "match_score": "50",
             "cv_version": "output/pending/Acme_Engineer/CV.pdf", "cover_letter": ""}]
    cats = {c for c, _ in Q.audit(rows, Q._packages())}
    assert "misplaced-package" in cats
