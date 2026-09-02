"""is_challenged() must catch every known way a fetch can silently return junk
instead of a real JD — not just Cloudflare, but a site's own auth wall too.
Regression for the LinkedIn "Join LinkedIn" sign-in wall (2026-09-02): 3/37
listings in one shortlist came back as an identical 1,341-char login page,
`cleared=True`, and were scored as if it were the real JD.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import _browser  # noqa: E402

LINKEDIN_SIGNIN_WALL = """LinkedIn
Join LinkedIn
Not you?
Remove photo
Email
Password (6+ characters)
First name
Last name
By clicking Agree & Join, you agree to the LinkedIn
User Agreement
,
Privacy Policy
, and
Cookie Policy
.
Agree & Join
or
Already on Linkedin?
Sign in
Security verification
Sign in
Email or phone
Password"""

REAL_JD_BODY = """Full Stack Engineer
Signal
About the role
We're looking for a Full Stack Engineer to join our growing team, working across
React on the frontend and .NET on the backend to ship features for our clients.
Requirements
3+ years experience with React and C#/.NET
"""


class _FakePage:
    def __init__(self, title: str, body: str):
        self._title = title
        self._body = body

    def title(self):
        return self._title

    def inner_text(self, _selector, timeout=2_000):
        return self._body


def test_linkedin_signin_wall_is_challenged():
    page = _FakePage("Sign Up | LinkedIn", LINKEDIN_SIGNIN_WALL)
    assert _browser.is_challenged(page) is True


def test_real_jd_is_not_challenged():
    page = _FakePage("Full Stack Engineer | Signal", REAL_JD_BODY)
    assert _browser.is_challenged(page) is False


def test_cloudflare_challenge_still_detected():
    page = _FakePage("Just a moment...", "Checking your browser before accessing")
    assert _browser.is_challenged(page) is True
