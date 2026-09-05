"""The follow-up cadence and the daily worklist — the parts a human drops.

A cold email that is never followed up is worth about as much as one never sent,
and "I'll remember" is what the tracker's own Next Follow-up column proved does
not scale. These are the rules that make the chase mechanical.
"""
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from outreach import query as Q  # noqa: E402
from outreach import set_fields as S  # noqa: E402

CFG = {"cadence": {"first_followup_days": 7, "second_followup_days": 14,
                   "max_followups": 2}}
TODAY = date(2026, 8, 14)


def row(**kw):
    base = {"company": "X", "status": "Sent", "email": "a@b.com",
            "last_contact": "", "next_followup": "", "followups": "", "_row": 2}
    return {**base, **kw}


# ------------------------------------------------------------------ logging
def test_logging_a_send_schedules_the_nudge_in_the_same_motion():
    """A Sent row with no follow-up date looks handled and is actually dropped.
    That is the single most common way a warm lead dies, so the two facts are
    written together or not at all."""
    cells = S.plan_send(TODAY, CFG)
    assert cells["status"] == "Sent"
    assert cells["last_contact"] == "2026-08-14"
    assert cells["next_followup"] == "2026-08-21"
    assert cells["followups"] == "0"


def test_the_first_nudge_advances_the_count_and_reschedules():
    cells = S.plan_followup(TODAY, 0, CFG)
    assert cells["followups"] == "1"
    assert cells["next_followup"] == "2026-08-28"
    assert "status" not in cells, "a first nudge must not close the row"


def test_the_last_nudge_closes_the_row_to_cold():
    """Two nudges then stop, by construction rather than by anyone deciding."""
    cells = S.plan_followup(TODAY, 1, CFG)
    assert cells["followups"] == "2"
    assert cells["next_followup"] == ""
    assert cells["status"] == "Cold"


# ----------------------------------------------------------------- worklist
def test_due_returns_rows_whose_date_has_arrived_oldest_first():
    rows = [row(company="Later", next_followup="2026-09-01"),
            row(company="Old", next_followup="2026-08-01"),
            row(company="Today", next_followup="2026-08-14")]
    assert [r["company"] for r in Q.due_rows(rows, TODAY)] == ["Old", "Today"]


def test_a_finished_conversation_never_reappears_on_the_worklist():
    """A stale date left on a Converted or Declined row is finished business.
    Surfacing it trains the reader to ignore the list, which is the only real
    failure mode a worklist has."""
    rows = [row(company="Won", status="Converted", next_followup="2026-08-01"),
            row(company="Lost", status="Declined", next_followup="2026-08-01"),
            row(company="Cold", status="Cold", next_followup="2026-08-01"),
            row(company="Live", status="Sent", next_followup="2026-08-01")]
    assert [r["company"] for r in Q.due_rows(rows, TODAY)] == ["Live"]


def test_a_row_with_no_date_is_not_due():
    assert Q.due_rows([row(next_followup="")], TODAY) == []


def test_a_malformed_date_is_left_to_the_audit_not_the_worklist():
    assert Q.due_rows([row(next_followup="14/08/2026")], TODAY) == []


# -------------------------------------------------------------------- audit
def _cats(rows):
    return {c for c, _ in Q.audit(rows, CFG)}


def test_a_sent_row_with_no_followup_date_is_reported_as_dropped():
    assert "dropped" in _cats([row(last_contact="2026-08-01", next_followup="")])


def test_a_drafted_row_with_no_address_is_reported():
    assert "no-email" in _cats([row(status="Drafted", email="")])


def test_a_status_outside_the_vocabulary_is_reported():
    assert "status" in _cats([row(status="Applied")])


def test_a_row_past_the_cadence_is_reported():
    assert "cadence" in _cats([row(followups="4", last_contact="2026-08-01",
                                   next_followup="2026-08-08")])


def test_a_closed_row_still_carrying_a_date_is_reported():
    assert "stale-date" in _cats([row(status="Declined", next_followup="2026-09-01")])


def test_two_rows_for_one_firm_are_reported():
    rows = [row(company="Cross Works", _row=2, last_contact="2026-08-01",
                next_followup="2026-08-08"),
            row(company="Crossworks", _row=9, last_contact="2026-08-01",
                next_followup="2026-08-08")]
    assert "duplicate" in _cats(rows)


def test_a_healthy_tab_audits_clean():
    rows = [row(company="Fresh", _row=2, status="Identified", email=""),
            row(company="Live", _row=3, status="Sent", last_contact="2026-08-01",
                next_followup="2026-08-08", followups="0"),
            row(company="Won", _row=4, status="Converted")]
    assert Q.audit(rows, CFG) == []


# ------------------------------------------------------------------ filters
def test_status_filter_is_case_insensitive_and_accepts_a_list():
    rows = [row(company="A", status="Sent"), row(company="B", status="Replied"),
            row(company="C", status="Cold")]
    got = Q.filter_rows(rows, status="sent,replied")
    assert {r["company"] for r in got} == {"A", "B"}


def test_company_filter_is_anchored():
    """--company ARC must not match "Marchmont", which contains those letters
    without them being a token; the tracker learned this the hard way when a
    single wrong hit was written silently."""
    rows = [row(company="ARC"), row(company="Marchmont Partners")]
    assert [r["company"] for r in Q.filter_rows(rows, company="ARC")] == ["ARC"]
