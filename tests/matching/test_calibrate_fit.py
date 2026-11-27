"""Outcome calibration: who counts as applied, who counts as interviewed, and
what the buckets do with the messy cells the tracker actually holds.

The two defects this locks are both denominator defects, and both silently halve
or double a rate rather than raising anything:
  - counting pre-application rows (New/Interested) as applications;
  - reading `status` alone for interviews, which loses every row that reached a
    screen and was then rejected.
"""
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools" / "matching"))
from calibrate_fit import (BLANK, calibrate, fit_band,  # noqa: E402
                           has_applied_date, is_applied, note_signals,
                           parse_score, reached_interview, render, tally,
                           was_rejected)


def row(**kw):
    base = {"company": "", "position": "", "sector": "", "status": "", "source": "",
            "applied": "", "match_score": "", "notes": "", "furthest_stage": ""}
    return base | kw


ROWS = [
    # applied, interviewed, then rejected: status says Rejected, stage says Interview
    row(company="Acme", sector="Tech", source="LinkedIn", status="Rejected",
        applied="2026-08-01", match_score="76", furthest_stage="Interview",
        notes="Screen passed. Trad-SWE interview risk: none."),
    row(company="Northgate", sector="Tech", source="LinkedIn", status="Interview",
        applied="2026-09-01", match_score="88", furthest_stage="Interview",
        notes="AI signals: agentic+evaluation. Trad-SWE interview risk: none."),
    row(company="Beacon", sector="A", source="Dezeen Jobs", status="Rejected",
        applied="2026-07-01", match_score="42", furthest_stage="Applied",
        notes="Large practice, sifted on paper. big-firm."),
    row(company="Calder", sector="A", source="Dezeen Jobs", status="Applied",
        applied="2026-07-02", match_score="", furthest_stage="Applied"),
    row(company="Marchmont", sector="Tech", source="Indeed", status="Closed",
        applied="", match_score="55", furthest_stage="Applied",
        notes="Trad-SWE interview risk: whiteboard, live_coding."),
    # never sent: must not reach the denominator
    row(company="Halliwell", sector="D", source="Company site", status="Interested",
        match_score="91"),
    row(company="Fairhaven", sector="D", source="Company site", status="New",
        match_score="30"),
]


# --------------------------------------------------------------- cell parsing
def test_parse_score_survives_a_hand_edited_column():
    assert parse_score("63") == 63
    assert parse_score("63%") == 63
    assert parse_score("~40") == 40
    assert parse_score("35-40") == 35          # conservative end of a hand range
    assert parse_score("") is None
    assert parse_score(None) is None
    assert parse_score("n/a") is None


def test_fit_bands_at_their_edges():
    assert fit_band("85") == "85+"
    assert fit_band("84") == "70-84"
    assert fit_band("70") == "70-84"
    assert fit_band("69") == "50-69"
    assert fit_band("49") == "0-49"
    assert fit_band("0") == "0-49"
    assert fit_band("") == BLANK


def test_note_signals_read_both_spellings_of_the_trad_swe_claim():
    assert "trad_swe:none" in note_signals("Trad-SWE interview risk: none. Package ...")
    assert "trad_swe:none" in note_signals("NO trad-SWE round mentioned")
    flagged = note_signals("Trad-SWE interview risk: whiteboard, algorithms")
    assert flagged == ["trad_swe:flagged"]
    assert note_signals("nothing structured here") == []


def test_note_signals_can_be_several_on_one_row():
    got = note_signals("AI signals: agentic. big-firm. PRIORITY this week.")
    assert set(got) == {"ai_signals", "firm_size:big", "priority"}


# ---------------------------------------------------------------- predicates
def test_applied_needs_a_date_or_a_post_send_status():
    assert is_applied(row(applied="2026-08-01", status="Interested"))
    assert is_applied(row(status="Closed"))          # date cell was left blank
    assert not is_applied(row(status="Interested"))
    assert not is_applied(row(status="New"))
    assert not is_applied(row())


def test_interview_is_read_from_the_stage_not_only_the_status():
    assert reached_interview(row(status="Rejected", furthest_stage="Interview"))
    assert reached_interview(row(status="Interview", furthest_stage=""))
    assert not reached_interview(row(status="Rejected", furthest_stage="Applied"))
    assert was_rejected(row(status="Rejected")) and not was_rejected(row(status="Closed"))


# ------------------------------------------------------------------- report
def test_pre_application_rows_stay_out_of_the_denominator():
    rep = calibrate(ROWS, ["fit"])
    assert rep["rows"] == 7
    assert rep["applied"] == 5                  # Interested + New excluded
    assert rep["interviews"] == 2
    assert rep["rejected"] == 2
    assert rep["interview_rate"] == 0.4


def test_the_narrow_denominator_drops_dateless_closed_rows():
    """Closed and Withdrawn rows with no applied date are mostly adverts that
    expired or were dropped before anything was sent. They dilute every rate,
    so --dated-only exists and the header always prints both counts."""
    wide = calibrate(ROWS, ["fit"])
    narrow = calibrate(ROWS, ["fit"], dated_only=True)
    assert wide["applied"] == 5 and narrow["applied"] == 4      # Marchmont has no date
    assert wide["applied_dated"] == narrow["applied_dated"] == 4
    assert narrow["denominator"] == "applied date only"
    assert has_applied_date(row(applied="2026-08-01"))
    assert not has_applied_date(row(applied="  "))
    assert not is_applied(row(status="Closed"), dated_only=True)


def test_tally_counts_interview_rejected_and_silent():
    by = {b["bucket"]: b for b in tally([r for r in ROWS if is_applied(r)], "source")}
    # A screen followed by a no is BOTH an interview and a rejection, so silence
    # is what is left over, never n minus the two (which would go negative here).
    assert by["LinkedIn"] == {"bucket": "LinkedIn", "n": 2, "interview": 2,
                              "rejected": 1, "silent": 0, "interview_rate": 1.0,
                              "rejection_rate": 0.5}
    dezeen = by["Dezeen Jobs"]
    assert (dezeen["n"], dezeen["interview"], dezeen["rejected"], dezeen["silent"]) == (2, 0, 1, 1)
    assert dezeen["interview_rate"] == 0.0 and dezeen["rejection_rate"] == 0.5


def test_blank_cells_bucket_rather_than_vanish():
    fit = {b["bucket"]: b["n"] for b in calibrate(ROWS, ["fit"])["dimensions"]["fit"]}
    assert fit == {"70-84": 1, "85+": 1, "0-49": 1, BLANK: 1, "50-69": 1}


def test_notes_dimension_only_sees_rows_that_carry_a_signal():
    notes = {b["bucket"]: b["n"]
             for b in calibrate(ROWS, ["notes"])["dimensions"]["notes"]}
    assert notes["trad_swe:none"] == 2
    assert notes["trad_swe:flagged"] == 1
    assert notes["firm_size:big"] == 1
    # Not a partition of the applied rows: one row carries two signals and one
    # carries none, so the bucket ns neither sum to nor cover the denominator.
    assert notes["ai_signals"] == 1
    assert BLANK not in notes


def test_an_empty_corpus_reports_rather_than_divides_by_zero():
    rep = calibrate([row(status="New")], ["fit", "sector"])
    assert rep["applied"] == 0 and rep["interview_rate"] is None
    assert rep["dimensions"]["fit"] == []
    assert "0 applied" in render(rep, 20)


def test_render_flags_small_buckets():
    out = render(calibrate(ROWS, ["source"]), min_n=20)
    assert "?" in out and "LinkedIn" in out
    assert "?" not in render(calibrate(ROWS, ["source"]), min_n=1).split("do not act on it")[1]


# ----------------------------------------------------------------------- CLI
def _run(*args, **kw):
    return subprocess.run([sys.executable, str(REPO / "tools/matching/calibrate_fit.py"),
                           *args], cwd=REPO, capture_output=True, text=True, **kw)


def test_cli_reads_input_json_without_credentials(tmp_path):
    p = tmp_path / "rows.json"
    p.write_text(json.dumps(ROWS), encoding="utf-8")
    r = _run("--input", str(p), "--json")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["applied"] == 5


def test_cli_rejects_an_unknown_dimension(tmp_path):
    """The placeholder MUST stay fictional. This test used `firm_size` as its
    example of an invalid dimension, and adding that dimension for real in
    2026-09-17 broke it. Swapping in another name that might later become real
    just re-arms the trap, so `not_a_dimension` is chosen to never be one."""
    p = tmp_path / "rows.json"
    p.write_text(json.dumps(ROWS), encoding="utf-8")
    r = _run("--input", str(p), "--dimension", "fit,not_a_dimension")
    assert r.returncode == 2 and "unknown dimension" in r.stderr


def test_cli_refuses_a_non_list_input(tmp_path):
    p = tmp_path / "rows.json"
    p.write_text(json.dumps({"rows": []}), encoding="utf-8")
    r = _run("--input", str(p))
    assert r.returncode == 2 and "JSON list" in r.stderr


def test_cli_exits_one_when_nothing_has_been_applied_to(tmp_path):
    p = tmp_path / "rows.json"
    p.write_text(json.dumps([row(company="Acme", status="New")]), encoding="utf-8")
    r = _run("--input", str(p))
    assert r.returncode == 1, r.stdout + r.stderr


def test_cli_never_writes_to_the_sheet():
    """This tool reports. If it ever grows a write, that is a different tool."""
    src = (REPO / "tools/matching/calibrate_fit.py").read_text(encoding="utf-8")
    for forbidden in ("execute_sheet_writes", "batchUpdate", "values().update"):
        assert forbidden not in src


# --------------------------------------------------------------------------- #
# firm_size (2026-09-17). The prior it measures was counted by hand once and then
# lived only in prose, which is why match_and_score.md had to record that the
# strongest signal in the system was not reproducible from the tracker.
# --------------------------------------------------------------------------- #
SIZES = {"acme": "big", "northgate": "small", "beacon": "big", "calder": "mid"}


def test_firm_size_buckets_applied_rows_by_company():
    got = {b["bucket"]: b["n"] for b in tally(
        [r for r in ROWS if is_applied(r)], "firm_size", sizes=SIZES)}
    assert got.get("big") == 2, got
    assert got.get("small") == 1, got


def test_an_unlisted_company_lands_in_unclassified_not_in_small():
    """The bias-the-answer failure: an unclassified big firm is a missing
    zero-interview row, so folding unknown into a size makes the big bucket's
    rate too high and the prior too weak."""
    got = {b["bucket"]: b["n"] for b in tally(
        [r for r in ROWS if is_applied(r)], "firm_size", sizes={"acme": "big"})}
    assert "(unclassified)" in got
    assert got.get("small") is None


def test_coverage_is_carried_beside_the_table():
    rep = calibrate(ROWS, ["firm_size"], sizes=SIZES)
    assert 0.0 < rep["firm_size_coverage"] <= 1.0
    assert rep["firm_size_classified"] >= 1


def test_a_sparse_config_refuses_to_print_rates():
    """A half-filled list producing a plausible 0.0% next to a partial n is the
    likeliest way this feature says something false, because it confirms what the
    reader already believes."""
    rep = calibrate(ROWS, ["firm_size"], sizes={"acme": "big"})
    out = render(rep, min_n=1)
    assert "too sparse" in out
    assert "n/a" in out


def test_a_zero_interview_bucket_is_marked_even_when_n_clears_min_n():
    """`?` is a DENOMINATOR warning and never fires on a respectable n, so
    without this marker a zero-interview bucket prints a clean 0.0% and reads as
    a finding."""
    rep = calibrate(ROWS, ["sector"], sizes=SIZES)
    out = render(rep, min_n=1)
    assert "0 = a zero-interview bucket" in out
    assert "by chance" in out and "upper bound" in out


def test_the_zero_marker_never_fires_on_a_dimension_made_of_outcomes():
    """status=Applied and status=Rejected hold zero interviews BY CONSTRUCTION,
    because a row that reached one carries the Interview status instead. The first
    live run marked four such buckets as findings, which is circular."""
    out = render(calibrate(ROWS, ["status", "furthest_stage"], sizes=SIZES), min_n=1)
    assert "0 = a zero-interview bucket" not in out, out


def test_the_notes_firm_size_signal_still_fires_independently():
    """The new dimension must not have quietly replaced the prose regex; the two
    disagreeing is itself a signal worth keeping."""
    got = {b["bucket"] for b in tally([r for r in ROWS if is_applied(r)], "notes")}
    assert "firm_size:big" in got


def test_cli_lists_unclassified_companies_by_count(tmp_path):
    p = tmp_path / "rows.json"
    p.write_text(json.dumps(ROWS), encoding="utf-8")
    cfg = tmp_path / "firm_size.yaml"
    cfg.write_text("big:\n  - Acme\n", encoding="utf-8")
    r = _run("--input", str(p), "--firm-size-config", str(cfg), "--list-unclassified")
    assert r.returncode == 0, r.stderr
    assert "carry no firm-size classification" in r.stdout
    assert "Northgate" in r.stdout and "Acme" not in r.stdout.split("classification")[1]
