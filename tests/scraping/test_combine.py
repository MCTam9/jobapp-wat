"""Tests for combine_jobs.filter_jobs — the title blocklist + Part II rescue."""
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from scraping import combine_jobs  # noqa: E402

TODAY = date(2026, 6, 25)
FILTERS = {
    "exclude_title": ["senior", "principal", "head of", "director", "lead ", "manager"],
    "keep_title_override": ["part 2", "part ii", "architectural assistant",
                            "recently qualified", "graduate", "junior"],
    "location_allow": ["london"],
    "max_age_days": 30,
}


def _job(position, location="London, UK", posted="20 June 2026"):
    return {"position": position, "location": location, "posted": posted,
            "link": "http://x/" + position.replace(" ", "-"), "source": "T"}


def test_part_ii_lead_is_rescued():
    # "Part 2 project lead" hits the "lead " blocklist but must be kept.
    jobs = [_job("Part 2 project lead or recently qualified architect")]
    kept, drops = combine_jobs.filter_jobs(jobs, FILTERS, TODAY)
    assert len(kept) == 1
    assert drops["rescued"] == 1
    assert drops["title"] == 0


def test_senior_role_still_dropped():
    # A genuine senior role with no junior marker is still dropped on title.
    jobs = [_job("Senior Architect"), _job("Design Manager")]
    kept, drops = combine_jobs.filter_jobs(jobs, FILTERS, TODAY)
    assert kept == []
    assert drops["title"] == 2
    assert drops["rescued"] == 0


def test_rescue_does_not_bypass_location():
    # Override lifts the title block only — location/age filters still apply.
    jobs = [_job("Part 2 architectural assistant", location="Manchester")]
    kept, drops = combine_jobs.filter_jobs(jobs, FILTERS, TODAY)
    assert kept == []
    assert drops["location"] == 1


def test_clean_title_unaffected():
    jobs = [_job("Computational Designer")]
    kept, drops = combine_jobs.filter_jobs(jobs, FILTERS, TODAY)
    assert len(kept) == 1
    assert drops == {"title": 0, "location": 0, "age": 0, "rescued": 0}


# --- the age-window guard (2026-09-04) ------------------------------------- #
# A --max-age-days TIGHTER than config silently deleted 171 in-policy roles on
# 2026-09-02, including Mace's Applied AI Developer, which the user then found
# themselves. The run printed only "age:286" and looked healthy. These tests hold
# the guard that makes the tightening cost visible and consented-to.

def _run_cli(tmp_path, monkeypatch, stubs, argv_extra):
    import json
    inp = tmp_path / "stubs.json"
    inp.write_text(json.dumps({"jobs": stubs}), encoding="utf-8")
    cfg = tmp_path / "search.yaml"
    cfg.write_text("filters:\n  max_age_days: 30\n  location_allow: ['london']\n",
                   encoding="utf-8")
    argv = ["combine_jobs.py", "--inputs", str(inp), "--config", str(cfg),
            "--output", str(tmp_path / "out.json")] + argv_extra
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(combine_jobs, "date", _FrozenDate)
    return combine_jobs.main()


class _FrozenDate(date):
    @classmethod
    def today(cls):
        return TODAY


def test_tighter_window_than_config_is_refused(tmp_path, monkeypatch):
    from _cli import CliError, EXIT_REFUSED
    # 19 days old: inside the configured 30-day window, outside a CLI 14.
    stubs = [_job("Applied AI Developer", posted="2026-06-06")]
    try:
        _run_cli(tmp_path, monkeypatch, stubs, ["--max-age-days", "14"])
    except CliError as e:
        assert e.code == EXIT_REFUSED
        assert "1 job(s)" in str(e)          # the cost is named, not just the rule
        assert "--tighten-age" in e.fix
    else:
        raise AssertionError("tightening past the config window must refuse")


def test_tighter_window_runs_once_acknowledged(tmp_path, monkeypatch):
    stubs = [_job("Applied AI Developer", posted="2026-06-06")]
    assert _run_cli(tmp_path, monkeypatch, stubs,
                    ["--max-age-days", "14", "--tighten-age"]) == 0


def test_widening_the_window_needs_no_acknowledgement(tmp_path, monkeypatch):
    # Only TIGHTENING loses roles, so a wider one-off window stays frictionless.
    stubs = [_job("Applied AI Developer", posted="2026-06-06")]
    assert _run_cli(tmp_path, monkeypatch, stubs, ["--max-age-days", "60"]) == 0
