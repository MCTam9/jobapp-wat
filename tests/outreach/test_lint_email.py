"""The cold-email gate. Offline: no sheet, no network, no credentials."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "quality"))

from outreach import lint_email as L  # noqa: E402


def _codes(issues):
    return {i.split(":", 1)[0] for i in issues}


# ---------------------------------------------------------------- envelope
def test_a_missing_recipient_or_subject_is_caught():
    assert "ENVELOPE" in _codes(L.check_envelope({}))
    assert "ENVELOPE" in _codes(L.check_envelope({"to": "a@b.com"}))


def test_a_recipient_that_is_not_an_address_is_caught():
    assert "ENVELOPE" in _codes(L.check_envelope({"to": "the studio", "subject": "s"}))


def test_a_clean_envelope_passes():
    assert L.check_envelope({"to": "studio@fairhaven.co.uk", "subject": "A tool"}) == []


def test_an_overlong_subject_is_caught():
    issues = L.check_envelope({"to": "a@b.com", "subject": "x" * 90})
    assert any("truncated" in i for i in issues)


@pytest.mark.parametrize("subject", ["Re: our conversation", "RE: catching up",
                                     "Fwd: your project"])
def test_a_subject_faking_a_reply_is_caught(subject):
    """It gets opened once and remembered as a trick. Bad trade for one open."""
    issues = L.check_envelope({"to": "a@b.com", "subject": subject})
    assert any("fakes a reply" in i for i in issues)


def test_a_missing_attachment_is_caught(tmp_path):
    issues = L.check_envelope({"to": "a@b.com", "subject": "s",
                               "attach": ["nope.pdf"]}, repo=tmp_path)
    assert any("does not exist" in i for i in issues)


# ------------------------------------------------------------------- shape
def test_an_overlong_email_is_caught():
    body = "word " * 200 + "https://example.com/demo"
    assert "LENGTH" in _codes(L.check_shape(body))


def test_a_followup_is_held_to_a_tighter_cap():
    body = "word " * 120
    assert "LENGTH" in _codes(L.check_shape(body, followup=True))
    assert "LENGTH" not in _codes(L.check_shape(body + " https://x.com/d"))


def test_more_than_one_link_is_caught():
    body = "Look: https://a.com/demo and https://b.com/cv"
    assert "ONE LINK" in _codes(L.check_shape(body))


def test_an_email_with_no_link_is_caught_but_a_followup_may_omit_it():
    assert "ONE LINK" in _codes(L.check_shape("No demo here at all."))
    assert "ONE LINK" not in _codes(L.check_shape("Just nudging.", followup=True))


@pytest.mark.parametrize("opener", [
    "I hope this email finds you well.",
    "To whom it may concern,",
    "I am writing to enquire about opportunities.",
    "I came across your website and thought I would reach out.",
    "My name is the user and I am a Part II assistant.",
])
def test_template_openers_are_caught(opener):
    assert "OPENER" in _codes(L.check_shape(opener + " https://x.com/demo"))


def test_a_good_email_passes_the_shape_checks():
    body = ("Your Peckham co-living scheme is the reason I am writing. I build "
            "systems: a tool that watches London planning portals and flags "
            "applications matching a practice's typology. Ninety seconds of it "
            "here: https://github.com/example/planning-radar . Worth twenty "
            "minutes?")
    assert L.check_shape(body) == []


# --------------------------------------------------------- personalisation
def test_an_email_that_never_names_the_firm_is_caught():
    """If it would read identically to fifty firms, it is a mailshot."""
    issues = L.check_personal("A generic note about my work.", "Fairhaven Studio")
    assert "PERSONAL" in _codes(issues)


def test_naming_the_firm_or_the_person_satisfies_it():
    assert L.check_personal("Your Fairhaven house extension...", "Fairhaven Studio") == []
    assert L.check_personal("Hi Jane, ...", "Fairhaven Studio", "Jane Smith") == []


def test_a_legal_suffix_is_not_required():
    assert L.check_personal("Crossworks builds...", "Crossworks Ltd") == []


def test_a_dedup_key_that_squashes_a_space_still_matches_the_firms_own_spelling():
    """The target list's `name` is a key, not the firm's letterhead.

    A key routinely drops a space the practice itself writes ("Halliwellsearch"
    for one that signs itself "Halliwell Search"). If the gate cannot see
    through that, the only way to pass it is to misspell the recipient in the
    body, which is worse than the mailshot the check exists to catch.
    """
    assert L.check_personal("Halliwell Search builds...", "Halliwellsearch") == []
    assert L.check_personal("Halliwellsearch builds...", "Halliwell Search") == []


def test_boilerplate_words_alone_do_not_count_as_naming_the_firm():
    """"your studio" must not satisfy the check for "Egret West Studio"."""
    assert "PERSONAL" in _codes(
        L.check_personal("I admire your studio and its design.", "Egret West Studio"))


# ------------------------------------------------- the imported truth gates
def test_the_truth_and_tone_gates_are_the_COVER_LETTER_ones_not_copies():
    """A second copy would drift within a month, and the copy that drifted would
    be the one guarding mail to the firms they most wants to work for."""
    import lint_application as LA
    assert L.check_truth is LA.check_truth
    assert L.check_ai_ness is LA.check_ai_ness
    assert L.check_confidence is LA.check_confidence


def test_an_unevidenced_tool_name_fails_the_truth_gate():
    issues = L.check_truth({"email.md": "I use Terraform daily."}, canon="",
                           learning=set())
    assert any("Terraform" in i and i.startswith("TRUTH") for i in issues)


def test_an_em_dash_fails():
    assert any("em-dash" in i for i in L.check_ai_ness("I build systems — mostly."))


def test_a_gap_confession_fails():
    """no-gap-confessions applies to a cold email as much as a cover letter."""
    assert L.check_confidence("I do not yet work in Revit.") != []


# ---------------------------------------------------------------- grounding
def test_a_specific_email_with_no_research_file_is_flagged_as_ungrounded():
    body = ("Your Peckham scheme and your Bermondsey workshop both suggest you "
            "care about retrofit, which is what drew me to write to you today. "
            "I build systems that watch planning portals and surface the sites "
            "that match a practice's typology, and I would like to show you one "
            "of them if you have twenty minutes. https://x.com/demo")
    assert L.check_grounding(body, "") != [], "a body full of specifics needs a source"
    assert L.check_grounding(body, "- Peckham scheme (source: ...)") == []


def test_a_short_nudge_is_not_asked_to_justify_itself():
    """The advisory targets emails making firm-specific CLAIMS, not a two-line
    follow-up that makes none."""
    assert L.check_grounding("Just following up on the note below.", "") == []
