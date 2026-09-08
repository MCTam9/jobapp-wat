"""Unit + CLI tests for tools/matching/salary_bench.py -- offline, no network,
no tracker read (--tracker-json is a JSON export the tests build by hand)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools" / "matching"))

from salary_bench import (bench_family, build_report, family_matches,  # noqa: E402
                          load_families, percentile, salary_point)

FAMILIES = ["Full Stack Engineer", "AI Engineer"]


# --------------------------------------------------------------- family_matches
def test_family_matches_literal_phrase():
    assert family_matches("Senior Full Stack Engineer", FAMILIES) == ["Full Stack Engineer"]


def test_family_matches_multiple_families_when_both_fit():
    hits = family_matches("Full Stack Engineer, also doing AI Engineer work", FAMILIES)
    assert set(hits) == {"Full Stack Engineer", "AI Engineer"}


def test_family_matches_none_for_unrelated_title():
    assert family_matches("Office Administrator", FAMILIES) == []


def test_family_matches_requires_the_whole_phrase_in_order():
    # "Engineer, Full Stack" has both words but not as the family's literal
    # phrase -- same discipline score_match uses for profile keywords.
    assert family_matches("Engineer, Full Stack", FAMILIES) == []


# ------------------------------------------------------------------ salary_point
def test_salary_point_is_the_band_midpoint():
    job = {"position": "Full Stack Engineer", "description": "£50,000 - £60,000 per year"}
    assert salary_point(job) == 55_000


def test_salary_point_none_when_no_band():
    job = {"position": "Full Stack Engineer", "description": "competitive salary"}
    assert salary_point(job) is None


def test_salary_point_none_when_band_spans_levels():
    # Ratio >= 2.0: a flattened multi-level range, refused rather than guessed.
    job = {"position": "Design Engineer", "description": "£56,000 - £149,000"}
    assert salary_point(job) is None


def test_salary_point_reads_tracker_style_salary_field():
    row = {"company": "Acme", "position": "AI Engineer", "salary": "£45,000 - £50,000"}
    assert salary_point(row) == 47_500


# ------------------------------------------------------------------- percentile
def test_percentile_matches_known_values():
    values = [10, 20, 30, 40, 50]
    assert percentile(values, 0.5) == 30
    assert percentile(values, 0.0) == 10
    assert percentile(values, 1.0) == 50


def test_percentile_single_value():
    assert percentile([42], 0.25) == 42
    assert percentile([42], 0.75) == 42


# ----------------------------------------------------------------- bench_family
def test_bench_family_reports_n_and_string_form():
    r = bench_family([50_000, 52_000, 55_000, 58_000, 60_000])
    assert r["n"] == 5
    assert r["p50"] == 55_000
    assert r["bench"].startswith("£")
    assert r["bench"].endswith("k (bench, n=5)")


def test_bench_family_empty_reports_zero_and_no_string():
    r = bench_family([])
    assert r == {"n": 0, "p25": None, "p50": None, "p75": None, "bench": None}


def test_bench_family_tight_cluster_still_yields_a_range():
    r = bench_family([50_000, 50_000, 50_000])
    lo, hi = r["bench"].split(" ")[0][1:-1].split("-")
    assert int(hi) > int(lo)


def test_bench_family_withholds_the_string_below_min_n():
    """One poster's ceiling is not a benchmark. The percentiles and n still print
    so the gap is visible; only the paste-into-a-cell string is withheld."""
    r = bench_family([120_000])
    assert r["n"] == 1 and r["p50"] == 120_000 and r["bench"] is None


def test_salary_point_skips_senior_titles():
    """The bench fills a junior row; a senior band is a different distribution."""
    assert salary_point({"title": "Senior AI Engineer", "salary": "£90,000-£110,000"}) is None
    assert salary_point({"title": "Founding Product Engineer (£100k-£120k)"}) is None
    assert salary_point({"title": "AI Engineer", "salary": "£45,000-£55,000"}) == 50_000


def test_salary_point_skips_a_ceiling_only_figure():
    """"up to £170k" is a ceiling, not a band; read as a band of one it lands
    the whole family at the top of one recruiter's range."""
    assert salary_point({"title": "Product Engineer (up to £170k)"}) is None
    assert salary_point({"title": "Product Engineer", "salary": "£70,000"}) == 70_000


# ------------------------------------------------------------------- build_report
def test_build_report_clusters_jobs_and_tracker_rows_together():
    jobs = [
        {"company": "Acme", "position": "Full Stack Engineer",
         "description": "£50,000 - £55,000"},
        {"company": "Northgate", "position": "Full Stack Engineer",
         "description": "£60,000 - £65,000"},
        {"company": "Beacon", "position": "AI Engineer",
         "description": "£70,000 - £75,000"},
    ]
    tracker_rows = [
        {"company": "Calder", "position": "Full Stack Engineer", "salary": "£58,000"},
    ]
    report = build_report(jobs, tracker_rows, FAMILIES)
    assert report["Full Stack Engineer"]["n"] == 3
    assert report["AI Engineer"]["n"] == 1


def test_build_report_includes_zero_families_so_gaps_are_visible():
    report = build_report([], [], ["Full Stack Engineer", "Design Engineer"])
    assert report["Design Engineer"]["n"] == 0
    assert report["Design Engineer"]["bench"] is None


def test_build_report_skips_spanning_bands():
    jobs = [{"company": "Marchmont", "position": "AI Engineer",
             "description": "£40,000 - £120,000"}]
    report = build_report(jobs, [], FAMILIES)
    assert report["AI Engineer"]["n"] == 0


# -------------------------------------------------------------------- load_families
def test_load_families_families_arg_overrides_config():
    assert load_families(None, "Foo, Bar,Foo") == ["Foo", "Bar"]


def test_load_families_reads_config_yaml(tmp_path):
    cfg = tmp_path / "search.yaml"
    cfg.write_text(
        "searches:\n"
        "  - query: \"Full Stack Engineer\"\n"
        "    location: \"London, United Kingdom\"\n"
        "  - query: \"AI Engineer\"\n"
        "    location: \"London, United Kingdom\"\n"
        "  - query: \"Full Stack Engineer\"\n"   # dupe, dropped
        "    location: \"Elsewhere\"\n",
        encoding="utf-8",
    )
    assert load_families(cfg, None) == ["Full Stack Engineer", "AI Engineer"]


def test_load_families_missing_config_dies_when_no_fallback(tmp_path):
    import pytest

    sys.path.insert(0, str(ROOT / "tools"))
    from _cli import CliError  # noqa: E402

    with pytest.raises(CliError):
        load_families(tmp_path / "nope.yaml", None)


# -------------------------------------------------------------------------- CLI
def test_cli_json_output_end_to_end(tmp_path):
    jobs_file = tmp_path / "jobs_all.json"
    jobs_file.write_text(json.dumps([
        {"company": "Acme", "position": "Full Stack Engineer",
         "description": "£50,000 - £55,000", "link": "https://example.com/a"},
        {"company": "Northgate", "position": "AI Engineer",
         "description": "£70,000 - £75,000", "link": "https://example.com/b"},
    ]), encoding="utf-8")
    families_csv = "Full Stack Engineer,AI Engineer"

    out = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "matching" / "salary_bench.py"),
         "--inputs", str(jobs_file), "--families", families_csv, "--json"],
        cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    report = json.loads(out.stdout)
    assert report["Full Stack Engineer"]["n"] == 1
    assert report["AI Engineer"]["n"] == 1
    # One point each: the percentiles print, the paste-string is withheld.
    assert report["Full Stack Engineer"]["p50"] == 52_500
    assert report["Full Stack Engineer"]["bench"] is None


def test_cli_exits_no_when_nothing_benchmarked(tmp_path):
    jobs_file = tmp_path / "jobs_all.json"
    jobs_file.write_text(json.dumps([
        {"company": "Fairhaven", "position": "Office Administrator",
         "description": "no salary named here", "link": "https://example.com/c"},
    ]), encoding="utf-8")

    out = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "matching" / "salary_bench.py"),
         "--inputs", str(jobs_file), "--families", "Full Stack Engineer", "--json"],
        cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.returncode == 1, out.stderr


def test_cli_help_works_with_no_credentials():
    out = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "matching" / "salary_bench.py"), "--help"],
        cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert out.returncode == 0
    assert "--inputs" in out.stdout
