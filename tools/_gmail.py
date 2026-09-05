"""Shared Gmail helper for the outreach channel — builds a message, creates a DRAFT.

THIS MODULE CANNOT SEND, AND THAT IS THE POINT. There is no send call anywhere in
it, and `tests/meta/test_tool_conventions.py::test_no_tool_ever_sends_email`
greps the whole tool layer to keep it that way. The rule is the same one that
governs Phase 6 form-filling: the system prepares, the human presses the button.
An agent that can send email on your behalf is a different and much larger trust
decision than an agent that can write a draft, and nothing here needs the larger
one.

Two things about the auth are worth knowing before you touch it:

**This is a SECOND Google identity, not the tracker's.** `tools/_sheets.py`
signs in with a service-account key. A service account has no Gmail mailbox of
its own, and domain-wide delegation (the usual workaround) is a Workspace
feature that a consumer Gmail account cannot grant. So a draft that must appear
in the user's own mailbox has to be authorised BY the user: an installed-app
OAuth flow, consented once, cached in token.json. The two auth paths coexist and
neither knows about the other.

**The scope is wider than the capability.** Google publishes no drafts-only
scope; `gmail.compose` is the narrowest one that can create a draft, and it
technically permits sending too. The gap between "what the token allows" and
"what the code does" is closed in code and in a test, not by the API.

Pure functions (parse_email_md, build_mime, word_count) take data and return
data, so they are unit-tested without a network or a token. google-auth-oauthlib
is imported lazily, so --help works on a checkout that has not installed it.
"""
from __future__ import annotations

import base64
import mimetypes
import os
import re
import sys
from email.message import EmailMessage
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _cli import EXIT_ENV, EXIT_USAGE, die, load_env  # noqa: E402

load_env()

# The narrowest scope that can create a draft. Declared HERE and nowhere else, so
# a future tool cannot quietly widen it (gmail.send, gmail.modify) in its own file.
GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.compose"]

_REPO_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_CLIENT_FILE = "oauth_client.json"
DEFAULT_TOKEN_FILE = "token.json"


def _resolve(path_str: str) -> Path:
    p = Path(path_str)
    return p if p.is_absolute() else _REPO_ROOT / p


def client_file() -> Path:
    return _resolve(os.environ.get("GMAIL_OAUTH_CLIENT_FILE") or DEFAULT_CLIENT_FILE)


def token_file() -> Path:
    return _resolve(os.environ.get("GMAIL_TOKEN_FILE") or DEFAULT_TOKEN_FILE)


# ------------------------------------------------------------------- pure
_FRONT_MATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.S)


def parse_email_md(text: str) -> tuple[dict, str]:
    """Split an email.md into (front-matter dict, body).

    The front matter carries the envelope (to / subject / attach) so that the
    address travels WITH the words. Keeping them in one file is what lets
    lint_email.py check that the email addressed to a firm is the one that talks
    about that firm; when the address lives in a separate command-line flag, that
    check is impossible and the paste-the-wrong-address failure is silent.
    """
    m = _FRONT_MATTER.match(text.lstrip("﻿"))
    if not m:
        return {}, text.strip()
    import yaml  # local: keeps this module importable without pyyaml

    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as e:
        die(f"email front matter is not valid YAML: {e}", EXIT_USAGE)
    if not isinstance(meta, dict):
        die("email front matter must be key: value pairs", EXIT_USAGE)
    return meta, m.group(2).strip()


def word_count(body: str) -> int:
    """Words a reader actually reads: no markdown bullets, no bare URLs.

    A link is one token to the eye but seven to str.split(), so counting raw
    tokens made a long email look short precisely when it carried a long URL.
    """
    text = re.sub(r"https?://\S+", " ", body)
    text = re.sub(r"^\s*[-*>]\s*", " ", text, flags=re.M)
    return len(re.findall(r"[A-Za-z0-9'’]+", text))


def build_mime(to: str, subject: str, body: str, *, attachments=(),
               sender: str | None = None, cc: str | None = None) -> str:
    """A plain-text message, base64url-encoded the way the Gmail API wants it.

    Plain text on purpose. An HTML cold email from an individual is a mailshot
    tell: it is what the mail-merge tools emit, and the firms worth writing to
    read their own mail. Plain text also survives every client unchanged.
    """
    if not str(to or "").strip():
        die("no recipient: the email's front matter needs a `to:` address", EXIT_USAGE)
    if not str(subject or "").strip():
        die("no subject: the email's front matter needs a `subject:` line", EXIT_USAGE)

    msg = EmailMessage()
    msg["To"] = str(to).strip()
    msg["Subject"] = str(subject).strip()
    if sender:
        msg["From"] = sender
    if cc:
        msg["Cc"] = cc
    msg.set_content(body.rstrip() + "\n")

    for raw in attachments or ():
        p = _resolve(str(raw))
        if not p.is_file():
            die(f"attachment not found: {raw}", EXIT_USAGE,
                fix="fix the `attach:` path in the email's front matter, or drop it")
        ctype, _ = mimetypes.guess_type(p.name)
        maintype, _, subtype = (ctype or "application/octet-stream").partition("/")
        msg.add_attachment(p.read_bytes(), maintype=maintype, subtype=subtype,
                           filename=p.name)

    return base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")


# -------------------------------------------------------------------- I/O
def load_credentials(*, allow_missing: bool = False):
    """Cached OAuth credentials, refreshed if stale. None when not yet consented
    and `allow_missing` (so `gmail_auth.py --check` can report rather than die)."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    tok = token_file()
    creds = None
    if tok.exists():
        try:
            creds = Credentials.from_authorized_user_file(str(tok), GMAIL_SCOPES)
        except ValueError as e:
            die(f"{tok.name} is not a usable OAuth token: {e}", EXIT_ENV,
                fix=f"delete {tok.name} and re-run "
                    f"python tools/outreach/gmail_auth.py --consent")
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        # A refresh that FAILS is the expected weekly event, not an exceptional
        # one: while the OAuth consent screen is in Testing mode, Google expires
        # every refresh token after 7 days. Left as a raw RefreshError this
        # surfaces as a traceback from deep inside google.auth, which reads like
        # the tool is broken rather than "sign in again" — and it would surface
        # mid-batch, after the emails were written. The repo's contract is that a
        # traceback always means a genuine bug, never a routine environment
        # state, so this is caught and named.
        from google.auth.exceptions import RefreshError
        try:
            creds.refresh(Request())
        except RefreshError as e:
            if allow_missing:
                return None
            die(f"the cached Gmail sign-in has expired ({e})", EXIT_ENV,
                fix="re-run: python tools/outreach/gmail_auth.py --consent  "
                    "(tokens last only 7 days while the OAuth consent screen is "
                    "in Testing; publishing the app stops the weekly expiry)")
        tok.write_text(creds.to_json(), encoding="utf-8")
        return creds
    if allow_missing:
        return None
    die("Gmail is not authorised yet", EXIT_ENV,
        fix="run: python tools/outreach/gmail_auth.py --consent")


def consent() -> "object":
    """Run the one-time browser consent and cache the token. Interactive."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    cf = client_file()
    if not cf.exists():
        die(f"no OAuth client file at {cf}", EXIT_ENV,
            fix="in Google Cloud (same project as the tracker): enable the Gmail "
                "API, create an OAuth client ID of type 'Desktop app', download "
                f"the JSON to {cf.name}, then re-run this")
    flow = InstalledAppFlow.from_client_secrets_file(str(cf), GMAIL_SCOPES)
    creds = flow.run_local_server(port=0)
    tok = token_file()
    tok.write_text(creds.to_json(), encoding="utf-8")
    try:
        tok.chmod(0o600)     # it is a live credential to a personal mailbox
    except OSError:
        pass
    return creds


def get_gmail_service(creds=None):
    from googleapiclient.discovery import build
    return build("gmail", "v1", credentials=creds or load_credentials(),
                 cache_discovery=False)


def account_email(service) -> str:
    return service.users().getProfile(userId="me").execute().get("emailAddress", "")


def create_draft(service, raw: str, *, thread_id: str | None = None) -> dict:
    """Create a draft. The ONLY write this module performs.

    Returns the API's draft resource: {"id": ..., "message": {...}}. The caller
    records that id on the Outreach tab in the same motion, so a draft cannot
    exist in Gmail with nothing on the tab pointing at it.
    """
    message: dict = {"raw": raw}
    if thread_id:
        message["threadId"] = thread_id
    return service.users().drafts().create(
        userId="me", body={"message": message}).execute()


def draft_url(draft_id: str) -> str:
    return f"https://mail.google.com/mail/u/0/#drafts?compose={draft_id}"
