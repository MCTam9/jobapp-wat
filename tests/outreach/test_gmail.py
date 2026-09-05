"""The mail layer: message building, draft creation, and the send that never happens."""
import base64
import sys
from email import message_from_bytes
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import _gmail as G  # noqa: E402


def _decode(raw: str):
    return message_from_bytes(base64.urlsafe_b64decode(raw.encode("ascii")))


# ------------------------------------------------------------- front matter
def test_front_matter_splits_envelope_from_body():
    meta, body = G.parse_email_md(
        "---\nto: studio@fairhaven.co.uk\nsubject: A tool\n---\n\nHello there.\n")
    assert meta == {"to": "studio@fairhaven.co.uk", "subject": "A tool"}
    assert body == "Hello there."


def test_a_file_with_no_front_matter_is_all_body():
    meta, body = G.parse_email_md("Just prose.")
    assert meta == {} and body == "Just prose."


def test_attach_parses_as_a_list():
    meta, _ = G.parse_email_md(
        "---\nto: a@b.com\nsubject: s\nattach:\n  - README.md\n---\nbody")
    assert meta["attach"] == ["README.md"]


# -------------------------------------------------------------- word count
def test_a_long_url_does_not_inflate_the_word_count():
    """A link is one token to the eye and seven to str.split(), which made a long
    email look short exactly when it carried a long URL."""
    plain = "one two three"
    linked = "one two three https://github.com/example/planning-radar/blob/main/README.md"
    assert G.word_count(plain) == G.word_count(linked) == 3


def test_markdown_bullets_are_not_words():
    assert G.word_count("- alpha\n- beta") == 2


# --------------------------------------------------------------- build_mime
def test_headers_and_body_survive_the_round_trip():
    msg = _decode(G.build_mime("studio@fairhaven.co.uk", "A tool", "Hello there."))
    assert msg["To"] == "studio@fairhaven.co.uk"
    assert msg["Subject"] == "A tool"
    assert "Hello there." in msg.get_payload(decode=True).decode()


def test_the_message_is_plain_text_not_html():
    """An HTML cold email from an individual is the mail-merge tell."""
    msg = _decode(G.build_mime("a@b.com", "s", "body"))
    assert msg.get_content_type() == "text/plain"


def test_an_attachment_becomes_a_part_with_its_filename():
    msg = _decode(G.build_mime("a@b.com", "s", "body", attachments=["README.md"]))
    names = [p.get_filename() for p in msg.walk()]
    assert "README.md" in names


def test_a_missing_attachment_refuses_rather_than_drafting_without_it():
    from _cli import CliError
    with pytest.raises(CliError):
        G.build_mime("a@b.com", "s", "body", attachments=["no/such/file.pdf"])


@pytest.mark.parametrize("to,subject", [("", "s"), ("a@b.com", "")])
def test_an_incomplete_envelope_refuses(to, subject):
    from _cli import CliError
    with pytest.raises(CliError):
        G.build_mime(to, subject, "body")


# ------------------------------------------------------------------ drafts
def test_create_draft_calls_the_drafts_endpoint_as_me():
    service = MagicMock()
    service.users().drafts().create().execute.return_value = {"id": "r123"}
    out = G.create_draft(service, "cmF3")
    assert out["id"] == "r123"
    _, kwargs = service.users().drafts().create.call_args
    assert kwargs["userId"] == "me"
    assert kwargs["body"] == {"message": {"raw": "cmF3"}}


def test_a_followup_draft_can_be_threaded():
    service = MagicMock()
    service.users().drafts().create().execute.return_value = {"id": "r1"}
    G.create_draft(service, "cmF3", thread_id="t9")
    _, kwargs = service.users().drafts().create.call_args
    assert kwargs["body"]["message"]["threadId"] == "t9"


def test_creating_a_draft_never_touches_a_send_endpoint():
    """The structural half of "the agent drafts, the human sends".

    The token's scope (gmail.compose) permits sending, because Google publishes
    no drafts-only scope. So the guarantee lives in the code, and this asserts it
    at the one place that talks to Gmail at all.
    """
    service = MagicMock()
    service.users().drafts().create().execute.return_value = {"id": "r1"}
    G.create_draft(service, "cmF3")
    sends = [str(c) for c in service.mock_calls if ".send(" in str(c)]
    assert not sends, f"a send endpoint was called: {sends}"


def test_an_expired_signin_reports_cleanly_instead_of_tracebacking(tmp_path, monkeypatch):
    """While the OAuth consent screen is in Testing mode Google expires every
    refresh token after 7 days, so this is a WEEKLY event, not an exceptional
    one. As a raw RefreshError it surfaced as a traceback from inside
    google.auth, mid-batch, after the emails were already written — and in this
    repo a traceback always means a genuine bug, never a routine state.
    """
    from google.auth.exceptions import RefreshError
    from _cli import CliError

    tok = tmp_path / "token.json"
    tok.write_text("{}")
    monkeypatch.setattr(G, "token_file", lambda: tok)

    stale = MagicMock(valid=False, expired=True, refresh_token="r")
    stale.refresh.side_effect = RefreshError("Token has been expired or revoked.")

    import google.oauth2.credentials as gc
    monkeypatch.setattr(gc.Credentials, "from_authorized_user_file",
                        classmethod(lambda cls, *a, **k: stale))

    with pytest.raises(CliError) as e:
        G.load_credentials()
    assert "expired" in str(e.value)
    assert e.value.code == 4, "an expired sign-in is an ENVIRONMENT problem (4)"
    assert "gmail_auth.py --consent" in e.value.fix

    # --check must be able to REPORT the same state rather than dying, so the
    # daily readiness check does not itself become the thing that breaks.
    assert G.load_credentials(allow_missing=True) is None


def test_the_module_declares_only_the_compose_scope():
    assert G.GMAIL_SCOPES == ["https://www.googleapis.com/auth/gmail.compose"]
    assert not any("gmail.send" in s or "mail.google.com" in s for s in G.GMAIL_SCOPES)
