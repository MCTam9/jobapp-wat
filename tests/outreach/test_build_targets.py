"""Target assembly and the bucketing that decides who gets written to.

The bucketing is the one place in this channel where a quiet mistake is
expensive: a firm wrongly excluded never appears again, and nothing anywhere
reports that it was dropped.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from outreach import build_targets as B  # noqa: E402


def tr(company, status):
    return {"company": company, "status": status, "_row": 2}


def names(bucket):
    return [t["company"] for t in bucket]


# ------------------------------------------------------------- letter names
def test_a_company_is_read_off_a_cover_letter_filename():
    assert B.company_from_letter("TAM_Cover Letter_Fairhaven Studio") == "Fairhaven Studio"
    assert B.company_from_letter("TAM_Cover Letter_ACME") == "ACME"


def test_a_log_or_template_never_becomes_a_target():
    """_Follow Up.docx is a log of past emails, not a firm to email."""
    assert B.company_from_letter("_Follow Up") is None
    assert B.company_from_letter("Berkeley Group") is None      # not a letter


def test_a_role_suffix_is_trimmed_from_the_firm_name():
    assert B.company_from_letter("TAM_Cover Letter_KPF - Applied Tech") == "KPF"


# ---------------------------------------------------------------- bucketing
def test_a_firm_mid_process_is_excluded():
    got = B.bucket([{"company": "Busy"}], [tr("Busy", "Applied")], [])
    assert names(got["active"]) == ["Busy"] and got["new"] == []


def test_a_firm_that_said_no_is_excluded():
    got = B.bucket([{"company": "Nope"}], [tr("Nope", "Rejected")], [])
    assert names(got["closed"]) == ["Nope"]


def test_a_firm_already_on_the_outreach_tab_is_excluded():
    got = B.bucket([{"company": "Known"}], [], [{"company": "Known", "_row": 2}])
    assert names(got["targeted"]) == ["Known"]


def test_a_firm_that_interviewed_him_is_warm_not_excluded():
    """Having interviewed is the best reason to make contact, not a reason to
    drop them. The tracker's status says the ROLE ended; it says nothing about
    whether the relationship did."""
    got = B.bucket([{"company": "MetHim"}], [tr("MetHim", "Interview")], [])
    assert names(got["warm"]) == ["MetHim"]
    assert got["active"] == [] and got["closed"] == []


def test_an_explicit_warm_flag_beats_a_closed_tracker_row():
    """THE bug this test exists for. Crossworks reads 'Closed' and Divercity
    'Rejected', but those record a role that ended, not a person turned down.
    Letting the tracker win here silently dropped both of the highest-conversion
    contacts in the whole list."""
    got = B.bucket(
        [{"company": "Crossworks", "_warm": True},
         {"company": "Divercity", "_warm": True}],
        [tr("Cross Works", "Closed"), tr("Divercity", "Rejected")], [])
    assert set(names(got["warm"])) == {"Crossworks", "Divercity"}
    assert got["closed"] == []


def test_an_explicit_warm_flag_does_NOT_override_a_live_application():
    """Emailing a firm while they are reading your application is noise."""
    got = B.bucket([{"company": "Busy", "_warm": True}], [tr("Busy", "Applied")], [])
    assert names(got["active"]) == ["Busy"] and got["warm"] == []


def test_the_tracker_verdict_travels_with_the_target():
    """The agent writing the email must know they said no in March; re-approaching
    someone as though you had never spoken is worse than not writing."""
    got = B.bucket([{"company": "Divercity", "_warm": True}],
                   [tr("Divercity", "Rejected")], [])
    assert got["warm"][0]["_tracker_status"] == ["rejected"]


def test_spelling_drift_between_config_and_tracker_still_matches_one_firm():
    """'Crossworks' in config and 'Cross Works' in the tracker are one firm."""
    got = B.bucket([{"company": "Crossworks"}], [tr("Cross Works", "Rejected")], [])
    assert names(got["closed"]) == ["Crossworks"] and got["new"] == []


def test_a_firm_nobody_has_touched_is_new():
    got = B.bucket([{"company": "Fresh"}], [tr("Other", "Applied")], [])
    assert names(got["new"]) == ["Fresh"]


def test_the_same_firm_listed_twice_is_bucketed_once():
    got = B.bucket([{"company": "Dup"}, {"company": "Dup Ltd"}], [], [])
    assert len(got["new"]) == 1


# ------------------------------------------------------------ tracker source
def test_only_never_pursued_tracker_rows_become_targets():
    rows = [tr("Open", "Interested"), tr("Fresh", "New"), tr("Gone", "Applied")]
    assert {t["company"] for t in B.targets_from_tracker(rows)} == {"Open", "Fresh"}


def test_the_tracker_source_can_be_narrowed_by_sector():
    rows = [{"company": "ArchCo", "status": "New", "sector": "A", "_row": 2},
            {"company": "TechCo", "status": "New", "sector": "Tech", "_row": 3},
            {"company": "OtherCo", "status": "New", "sector": "I", "_row": 4}]
    got = B.targets_from_tracker(rows, {"a", "tech"})
    assert {t["company"] for t in got} == {"ArchCo", "TechCo"}


def test_config_targets_carry_their_flags_through():
    got = B.targets_from_config({"firms": [
        {"name": "Warm Co", "warm": True, "priority": 1, "email": "a@b.com"},
        {"name": "", "website": "https://ignored.com"},      # nameless: skipped
    ]})
    assert len(got) == 1
    assert got[0]["_warm"] is True and got[0]["_priority"] == 1
    assert got[0]["email"] == "a@b.com"
