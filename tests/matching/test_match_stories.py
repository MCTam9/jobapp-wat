"""match_stories: requirement weighting, fractional cover, complementary picks.

Origin (2026-11-18): interview prep for a design-to-CAD AI role picked its stories
from memory and left the role's first requirement answered by none of them. These
tests pin the three behaviours that make the index trustworthy: company blurb is not
a requirement, a project answering a requirement fully beats one sharing a single
generic tag, and the second pick adds coverage instead of repeating the first.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "matching"))
sys.path.insert(0, str(ROOT / "tools"))

from match_stories import match, requirement_lines  # noqa: E402

VOCAB = {
    "cad": [r"\bCAD\b", r"geometr"],
    "ui": [r"user[- ]facing", r"interface"],
    "agents": [r"\bagent"],
    "evals": [r"evaluat"],
    "funding": [r"seed round"],
}


def _proj(name, *tagsets):
    return {"name": name, "retell": f"{name} retell",
            "problems": [{"problem": f"{name} problem {i}", "tags": list(t)}
                         for i, t in enumerate(tagsets)]}


JD = """About Acme
Acme raised a large seed round and works with many hardware companies worldwide.

What we need
Experience building polished, user-facing interfaces over CAD and geometry systems.
Experience designing agents and their evaluation frameworks for production use.

Useful experience
Familiarity with geometry kernels and CAD file formats in an engineering setting.
"""


def test_context_lines_dropped_and_soft_lines_halved():
    lines = dict(requirement_lines(JD))
    assert not any("seed round" in ln for ln in lines)
    hard = [w for ln, w in lines.items() if "user-facing" in ln]
    soft = [w for ln, w in lines.items() if "kernels" in ln]
    assert hard == [1.0] and soft == [0.5]


def test_full_answer_beats_single_generic_tag():
    index = {"vocabulary": VOCAB, "projects": [
        _proj("Northgate", ("cad",)),                 # one of three tags
        _proj("Beacon", ("cad", "ui")),               # the whole first requirement
    ]}
    res = match(JD, index, top=1)
    assert res["chosen"][0][0]["name"] == "Beacon"


def test_second_pick_is_complementary():
    index = {"vocabulary": VOCAB, "projects": [
        _proj("Beacon", ("cad", "ui")),
        _proj("Calder", ("cad",), ("ui",)),           # same coverage as Beacon
        _proj("Marchmont", ("agents", "evals")),      # covers what Beacon does not
    ]}
    names = [p["name"] for p, _ in match(JD, index, top=2)["chosen"]]
    assert names == ["Beacon", "Marchmont"] or names == ["Calder", "Marchmont"]


def test_tie_goes_to_more_evidence():
    index = {"vocabulary": VOCAB, "projects": [
        _proj("Acme", ("cad", "ui")),
        _proj("Halliwell", ("cad", "ui"), ("cad",)),
    ]}
    assert match(JD, index, top=1)["chosen"][0][0]["name"] == "Halliwell"


def test_slots_filled_when_one_project_covers_everything():
    index = {"vocabulary": VOCAB, "projects": [
        _proj("Acme", ("cad", "ui"), ("agents", "evals")),   # answers every requirement
        _proj("Northgate", ("cad",)),
        _proj("Beacon", ("cad", "ui")),
    ]}
    res = match(JD, index, top=3)
    names = [p["name"] for p, _ in res["chosen"]]
    assert names == ["Acme", "Beacon", "Northgate"]
    assert [g for _, g in res["chosen"]][1:] == [0.0, 0.0]


def test_uncovered_and_untagged_reported():
    index = {"vocabulary": VOCAB, "projects": [_proj("Fairhaven", ("cad", "ui"))]}
    res = match(JD + "\nWhat we need\nA calm temperament under deadline pressure, always.\n",
                index, top=3)
    assert any("agents" in r["line"] for r in res["uncovered"])
    assert any("temperament" in r["line"] for r in res["untagged"])


def test_cli_writes_report_and_refuses_missing_jd(tmp_path):
    import json
    idx = tmp_path / "index.json"
    idx.write_text(json.dumps({"vocabulary": VOCAB,
                               "projects": [_proj("Beacon", ("cad", "ui"))]}))
    pkg = tmp_path / "Acme_Engineer"
    pkg.mkdir()
    tool = ROOT / "tools" / "matching" / "match_stories.py"
    r = subprocess.run([sys.executable, str(tool), "--package", str(pkg), "--index", str(idx)],
                       capture_output=True, text=True)
    assert r.returncode == 2 and "no JD" in r.stderr
    (pkg / "JD.md").write_text(JD)
    r = subprocess.run([sys.executable, str(tool), "--package", str(pkg), "--index", str(idx)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    report = (pkg / "StoryMatch.md").read_text()
    assert "Beacon" in report and "Truth ceiling" not in report


def test_a_requirement_answered_outside_the_picks_is_not_a_gap():
    """2026-11-27: a RAG requirement was reported as 'never claim these' because the
    three picks missed it, while a fourth project in the index answered it fully."""
    index = {"vocabulary": VOCAB, "projects": [
        _proj("Acme", ("cad", "ui")), _proj("Beacon", ("cad",)),
        _proj("Calder", ("ui",)), _proj("Halliwell", ("agents", "evals"))]}
    res = match(JD, index, top=1)
    assert [p["name"] for p, _ in res["chosen"]] == ["Acme"]
    assert not any("agents" in r["line"] for r in res["uncovered"])
    assert any("agents" in r["line"] and who == ["Halliwell"]
               for r, who in res["unpicked"])
