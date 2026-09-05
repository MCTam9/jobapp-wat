"""Unit tests for tools/generate/save_jd.py.

The tool's whole value is that the JD is still there months later, so the things
tested here are: it refuses rather than writing an empty shell, it never guesses
which job to capture, and the description survives VERBATIM (a "tidied" JD would
mislead interview prep, which is the one job this file has).
"""
import json
import sys
from pathlib import Path

import pytest

_TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(_TOOLS))
sys.path.insert(0, str(_TOOLS / "generate"))

import save_jd as S  # noqa: E402
from _cli import EXIT_REFUSED, CliError  # noqa: E402

JOB = {"company": "Arrows", "position": "AI Engineer", "link": "https://x.test/1",
       "source": "LinkedIn", "location": "London", "salary": "£55k",
       "description": "You will build agents.\n\n- 3 years Python\n- FastAPI"}


def _write(tmp_path, jobs):
    p = tmp_path / "jobs.json"
    p.write_text(json.dumps(jobs), encoding="utf-8")
    return p


# --------------------------------------------------------------------------- #
# selection
# --------------------------------------------------------------------------- #
def test_single_job_needs_no_link():
    assert S.select_job([JOB], None)["company"] == "Arrows"


def test_many_jobs_without_a_link_is_refused_not_guessed():
    """Silently taking jobs[0] would file the wrong JD under the right company,
    which nothing downstream could ever detect."""
    with pytest.raises(CliError) as e:
        S.select_job([JOB, dict(JOB, link="https://x.test/2")], None)
    assert e.value.code == EXIT_REFUSED
    assert "--link" in str(e.value)


def test_link_selects_the_right_job():
    other = dict(JOB, link="https://x.test/2", company="Other")
    assert S.select_job([JOB, other], "https://x.test/2")["company"] == "Other"


def test_an_unmatched_link_is_refused():
    with pytest.raises(CliError) as e:
        S.select_job([JOB], "https://x.test/999")
    assert e.value.code == EXIT_REFUSED


def test_empty_input_is_refused():
    with pytest.raises(CliError) as e:
        S.select_job([], None)
    assert e.value.code == EXIT_REFUSED


# --------------------------------------------------------------------------- #
# rendering
# --------------------------------------------------------------------------- #
def test_description_is_verbatim():
    out = S.render_jd(JOB, captured="2026-08-07")
    assert JOB["description"].strip() in out


def test_header_carries_the_provenance():
    out = S.render_jd(JOB, captured="2026-08-07")
    assert out.startswith("# AI Engineer")
    for expect in ("**Company:** Arrows", "**Link:** https://x.test/1",
                   "**Source:** LinkedIn", "**Location:** London",
                   "**Salary:** £55k", "**Captured:** 2026-08-07"):
        assert expect in out, expect


def test_absent_optional_fields_are_omitted_not_blank():
    out = S.render_jd({"company": "X", "position": "Y", "link": "z",
                       "description": "text"}, captured="2026-08-07")
    assert "**Location:**" not in out and "**Salary:**" not in out


def test_no_em_dash_in_the_header():
    """the user's format rule is repo-wide, not just for sent documents."""
    assert "—" not in S.render_jd(JOB, captured="2026-08-07").split("---")[0]


# --------------------------------------------------------------------------- #
# end to end
# --------------------------------------------------------------------------- #
def test_writes_jd_and_creates_the_package(tmp_path, monkeypatch, capsys):
    src = _write(tmp_path, [JOB])
    pkg = tmp_path / "out" / "Arrows_AIEngineer"
    monkeypatch.setattr(sys, "argv", ["save_jd", "--input", str(src),
                                      "--package", str(pkg)])
    assert S.main() == 0
    written = (pkg / "JD.md").read_text(encoding="utf-8")
    assert "You will build agents." in written


def test_a_job_with_no_description_is_refused(tmp_path, monkeypatch):
    """An empty JD.md would satisfy the linter's presence gate while holding
    nothing, which is worse than no file at all."""
    src = _write(tmp_path, [dict(JOB, description="   ")])
    pkg = tmp_path / "pkg"
    monkeypatch.setattr(sys, "argv", ["save_jd", "--input", str(src),
                                      "--package", str(pkg)])
    with pytest.raises(CliError) as e:
        S.main()
    assert e.value.code == EXIT_REFUSED
    assert not pkg.exists(), "a refused capture must not leave an empty package behind"


def test_rerunning_overwrites(tmp_path, monkeypatch):
    src = _write(tmp_path, [JOB])
    pkg = tmp_path / "pkg"
    monkeypatch.setattr(sys, "argv", ["save_jd", "--input", str(src),
                                      "--package", str(pkg)])
    S.main()
    fresh = _write(tmp_path, [dict(JOB, description="Rewritten advert.")])
    monkeypatch.setattr(sys, "argv", ["save_jd", "--input", str(fresh),
                                      "--package", str(pkg)])
    S.main()
    text = (pkg / "JD.md").read_text(encoding="utf-8")
    assert "Rewritten advert." in text and "You will build agents." not in text
