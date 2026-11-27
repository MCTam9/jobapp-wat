"""Unit tests for the ATS slug harvester.

The config is edited as TEXT so its 70 comment lines survive, which means the
insertion logic is the risky part and gets the coverage. Everything here is pure:
no network, no tracker, no credentials.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "scraping"))

import harvest_ats_boards as H  # noqa: E402


def test_slugs_come_off_every_supported_platform():
    text = """
    https://jobs.ashbyhq.com/northgate/abc-123
    https://boards.greenhouse.io/calder?gh_src=x
    https://job-boards.greenhouse.io/beacon/jobs/4000
    https://jobs.lever.co/marchmont/uuid/apply
    https://jobs.smartrecruiters.com/Halliwell2/744000
    https://jobs.gem.com/fairhaven/am9icG9zdDphYmM?utm_source=GemJobBoardLink
    """
    got = H.slugs_from_text(text)
    assert got["ashby"] == {"northgate"}
    assert got["greenhouse"] == {"calder", "beacon"}
    assert got["lever"] == {"marchmont"}
    assert got["smartrecruiters"] == {"Halliwell2"}
    # Gem puts tracking params on the links it hands out, so the slug capture has
    # to stop at the path separator and not swallow the query string.
    assert got["gem"] == {"fairhaven"}


def test_site_path_segments_are_not_companies():
    """Every embedded Greenhouse iframe URL carries /embed/, which would
    otherwise be harvested as a company and probed on every sweep."""
    text = "https://boards.greenhouse.io/embed/job_board?for=calder"
    assert H.slugs_from_text(text).get("greenhouse") is None


def test_a_non_ats_host_contributes_nothing():
    """Anchored to the ATS's own host, so a careers page merely linking to one
    cannot invent a slug."""
    assert H.slugs_from_text("https://fixture.co.uk/jobs/ashbyhq/northgate") == {}


def test_insert_preserves_every_comment():
    cfg = (
        "boards:\n"
        "  ashby:\n"
        "    - northgate        # the original\n"
        "                       # wrapped justification line\n"
        "\n"
        "  lever:\n"
        "    - calder\n"
    )
    out = H.insert_slugs(cfg, "ashby", ["beacon"], "2026-01-01")
    assert "# the original" in out and "# wrapped justification line" in out
    assert "- beacon   # harvested from the tracker 2026-01-01" in out


def test_insert_never_splits_an_entry_from_its_own_comment():
    """Caught on the first live run: the back-up loop stepped over a wrapped
    inline comment and put eleven new slugs between a board and the reasoning
    that explains why it is watched, reattaching that text to a new entry."""
    cfg = (
        "boards:\n"
        "  ashby:\n"
        "    - northgate        # construction robotics, mostly remote\n"
        "                       # kept anyway because they do hire here\n"
        "\n"
        "  lever:\n"
        "    - calder\n"
    )
    out = H.insert_slugs(cfg, "ashby", ["beacon"], "2026-01-01").splitlines()
    justification = next(i for i, l in enumerate(out) if "kept anyway" in l)
    added = next(i for i, l in enumerate(out) if "beacon" in l)
    assert justification < added, "the wrapped comment must stay with its entry"


def test_insert_goes_before_a_standalone_trailing_comment():
    """A comment at the ITEM's own indent is a block note about the platform, not
    a continuation, so a new entry belongs above it."""
    cfg = (
        "boards:\n"
        "  ashby:\n"
        "    - northgate\n"
        "    # PRUNED 2026-01-01: calder 404s, do not re-add.\n"
        "\n"
        "  lever:\n"
        "    - marchmont\n"
    )
    out = H.insert_slugs(cfg, "ashby", ["beacon"], "2026-01-01").splitlines()
    assert next(i for i, l in enumerate(out) if "beacon" in l) \
        < next(i for i, l in enumerate(out) if "PRUNED" in l)


def test_insert_stays_inside_its_own_platform():
    cfg = ("boards:\n  ashby:\n    - northgate\n\n  lever:\n    - calder\n")
    out = H.insert_slugs(cfg, "ashby", ["beacon"], "2026-01-01").splitlines()
    assert next(i for i, l in enumerate(out) if "beacon" in l) \
        < next(i for i, l in enumerate(out) if "lever:" in l)


def test_the_result_is_still_valid_yaml():
    import yaml
    cfg = ("boards:\n  ashby:\n    - northgate   # note\n\n  lever:\n    - calder\n")
    out = H.insert_slugs(cfg, "ashby", ["beacon", "fairhaven"], "2026-01-01")
    assert yaml.safe_load(out)["boards"]["ashby"] == ["northgate", "beacon", "fairhaven"]


def test_an_unknown_platform_raises_rather_than_writing_nothing():
    import pytest
    with pytest.raises(KeyError):
        H.insert_slugs("boards:\n  ashby:\n    - northgate\n", "greenhouse",
                       ["beacon"], "2026-01-01")


def test_configured_reads_through_yaml_not_a_regex():
    """A slug can be quoted or carry a trailing comment; both break a raw-text
    scan and neither breaks the reader."""
    cfg = ('boards:\n  ashby:\n    - "Northgate"   # quoted and commented\n'
           '  lever: []\n  greenhouse: []\n  smartrecruiters: []\n')
    assert H.configured(cfg)["ashby"] == {"northgate"}
