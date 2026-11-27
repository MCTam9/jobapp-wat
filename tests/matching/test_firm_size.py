"""The firm-size lookup: the file that turns the strongest prior into a measurement.

Two failure modes are worth more than the rest of this file put together, and both
have a test here:

  - an unlisted firm being read as `small` rather than as unknown. An unclassified
    big firm is a MISSING zero-interview row, so folding unknown into small biases
    the big bucket's rate upward and the prior downward. The measurement would
    then quietly argue against the thing it was built to test.
  - a real employer roster reaching a tracked file. The repo is published, the
    leak gate only knows the owner's denylist, and a company name matches none of
    the PII shapes `tests/meta/test_no_personal_data.py` looks for. The sample
    config is checked here against the roster on every clone.
"""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "tools" / "matching"))
from _cli import CliError  # noqa: E402
from _firm_size import (AGENCY, BUCKETS, SAMPLE_CONFIG, classify,  # noqa: E402
                        coverage, firm_key, load_firm_sizes)

ROSTER = {"acme", "northgate", "beacon", "calder", "marchmont", "halliwell",
          "fairhaven"}


def _cfg(tmp_path, text):
    p = tmp_path / "firm_size.yaml"
    p.write_text(text, encoding="utf-8")
    return p


def test_firm_key_survives_the_ways_a_company_gets_written():
    """A hand-typed config key has to meet a hand-typed sheet cell."""
    assert firm_key("Acme Architects Ltd") == firm_key("Acme Architects")
    assert firm_key("Acme Architects") == firm_key("acme")
    assert firm_key("Calder + Partners") == firm_key("Calder and Partners")


def test_a_name_made_only_of_boilerplate_keeps_a_key():
    """normalise_company strips studio/design/architects, so "Design Studio" keys
    to the empty string and would then collide with every other such firm. It did
    not fire on the current corpus; it is one row away from doing so."""
    assert firm_key("Design Studio") != ""
    assert firm_key("Design Studio") != firm_key("Architects Studio")


def test_an_unlisted_firm_is_unknown_and_never_small(tmp_path):
    sizes = load_firm_sizes(_cfg(tmp_path, "big:\n  - Acme\n"))
    assert classify("Acme", sizes) == "big"
    assert classify("Northgate", sizes) is None, "unknown must not become a size"


def test_an_agency_is_its_own_answer_not_a_size(tmp_path):
    """The Company cell names the recruiter and the real employer is unknown, so
    these rows are reported apart rather than diluted into big/mid/small."""
    sizes = load_firm_sizes(_cfg(tmp_path, "agency:\n  - Fairhaven Talent\n"))
    assert classify("Fairhaven Talent", sizes) == AGENCY
    assert AGENCY not in ("big", "mid", "small")


def test_a_firm_in_two_buckets_is_refused_by_name(tmp_path):
    """Last-wins would make one cell of the table wrong and nothing downstream
    could detect it."""
    cfg = _cfg(tmp_path, "big:\n  - Acme\nmid:\n  - Acme\n")
    with pytest.raises(CliError) as e:
        load_firm_sizes(cfg)
    assert "Acme" in str(e.value)


def test_an_unknown_bucket_name_is_refused(tmp_path):
    with pytest.raises(CliError) as e:
        load_firm_sizes(_cfg(tmp_path, "huge:\n  - Acme\n"))
    assert "huge" in str(e.value)


def test_a_missing_explicit_config_is_an_error_not_a_silent_fallback(tmp_path):
    with pytest.raises(CliError):
        load_firm_sizes(tmp_path / "nope.yaml")


def test_the_sample_config_parses_and_uses_only_roster_names():
    """The leak tripwire. It runs on every clone, and it is the only thing between
    a 300-name employer roster and a published repository."""
    sizes = load_firm_sizes(SAMPLE_CONFIG)
    assert sizes, "the sample must be usable as a fallback"
    for key, bucket in sizes.items():
        assert bucket in BUCKETS
        assert key.split()[0] in ROSTER, f"{key!r} is not a roster name"


def test_coverage_counts_what_is_missing_and_ranks_it(tmp_path):
    sizes = load_firm_sizes(_cfg(tmp_path, "big:\n  - Acme\n"))
    rows = [{"company": "Acme"}, {"company": "Northgate"},
            {"company": "Northgate"}, {"company": "Beacon"}]
    cov = coverage(rows, sizes)
    assert cov["classified"] == 1 and cov["rows"] == 4
    assert cov["share"] == 0.25
    assert cov["unclassified_firms"][0] == ("Northgate", 2)
