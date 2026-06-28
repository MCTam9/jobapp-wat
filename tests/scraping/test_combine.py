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
