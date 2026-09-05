"""Security tests for the fill executors: the universal navigation tripwire, PII
redaction in the printed plan, and the submit-like guard shared by both combobox
paths. Pure (no browser) — the guard logic is exercised with a fake page.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

from apply.form_fill_fields import NavigationError, _guard_no_nav, _mask  # noqa: E402
from _browser import _SUBMIT_LIKE_RE  # noqa: E402
from persona import PII_VALUES  # noqa: E402


class _FakePage:
    def __init__(self, url):
        self.url = url


def test_guard_passes_when_url_unchanged():
    page = _FakePage("https://ats.example/apply/step1")
    _guard_no_nav(page, page.url, "fill")   # must not raise


def test_guard_raises_on_navigation():
    page = _FakePage("https://ats.example/apply/step1")
    before = page.url
    page.url = "https://ats.example/apply/confirmation"   # a submit navigated us
    with pytest.raises(NavigationError):
        _guard_no_nav(page, before, "select_combobox")


@pytest.mark.parametrize("value", PII_VALUES)
def test_mask_redacts_pii(value):
    """The property, not one hard-coded string: nothing recognisable survives.

    This used to assert that one free-mail domain was absent from the mask of a
    real address, which both put that address in a tracked file and checked only
    that one substring. Asserting
    that no 3-character run survives is the general form, and it catches a
    partial leak the domain check would miss."""
    masked = _mask(value)
    assert masked.startswith(value[0])
    assert masked.endswith(f"[{len(value)} chars]")
    runs = {value[i:i + 3] for i in range(len(value) - 2)}
    assert not [r for r in runs if r in masked], "a 3-char run of the input survived"


def test_mask_edge_cases():
    assert _mask("") == "(empty)"
    assert _mask("Y") == "•"          # short values fully hidden
    assert _mask("Yo") == "••"


@pytest.mark.parametrize("txt", ["Submit", "Continue", "Next", "Apply now", "Save", "Review"])
def test_submit_like_regex_flags_submit_controls(txt):
    # The combobox guard rejects an option whose text is submit-like, in both paths.
    assert _SUBMIT_LIKE_RE.search(txt)


@pytest.mark.parametrize("txt", ["United Kingdom", "Master's Degree", "Yes", "London"])
def test_submit_like_regex_allows_real_options(txt):
    assert not _SUBMIT_LIKE_RE.search(txt)
