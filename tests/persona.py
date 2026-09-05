"""One synthetic identity, shared by every test that needs a person.

Tests used to carry the owner's real name, email, phone, home address and
LinkedIn URL, because real values were the convenient thing to type. That put a
complete identity dossier into a tracked file and into git history.

Every value here is drawn from a reserved range, so none of it can ever collide
with a real person:

- `example.com` is reserved by RFC 2606 and can never be registered.
- `+44 7700 900123` is in Ofcom's drama range (07700 900000-900999), set aside
  precisely so fiction does not ring a stranger's phone.
- `AA1 1AA` is not a valid UK postcode and is already this repo's placeholder in
  `profile/application_answers.sample.json`.

`tests/meta/test_no_personal_data.py` allowlists this file by name, so it is the
only place in the tree where contact-shaped strings are permitted. Anything that
needs a person imports from here.
"""
from __future__ import annotations

FIRST_NAME = "Alex"
LAST_NAME = "Rivera"
FULL_NAME = "Alex Jordan Rivera"
DISPLAY_NAME = "ALEX JORDAN RIVERA"

EMAIL = "alex.rivera@example.com"
PHONE = "+44 7700 900123"
PHONE_COMPACT = "+447700900123"

ADDRESS = {"line1": "1 Example Mews", "city": "London",
           "postcode": "AA1 1AA", "country": "United Kingdom"}
LINKEDIN_URL = "https://www.linkedin.com/in/alex-rivera-example"

# The two shapes the apply tools consume. Keys mirror profile/*.sample.json, so a
# change to the real schema shows up here as a test failure rather than as drift.
PERSONA_MASTER = {
    "name": FULL_NAME,
    "contact": {"email": EMAIL, "phone": PHONE_COMPACT},
}

PERSONA_ANSWERS = {
    "identity": {"first_name": FIRST_NAME, "last_name": LAST_NAME,
                 "full_name": FULL_NAME},
    "contact": {"email": EMAIL, "phone": PHONE_COMPACT},
    "address": dict(ADDRESS),
    "links": {"linkedin_url": LINKEDIN_URL, "portfolio_url": "", "github_url": ""},
    "work_logistics": {"requires_sponsorship": "No",
                       "work_authorisation_text": "Right to work, no sponsorship required",
                       "notice_period": "2 weeks",
                       "salary_expectation": "£40,000–45,000",
                       "willing_to_relocate": "No"},
    "referral": {"how_did_you_hear": "Company website"},
    "eeo_defaults": {"gender": "Prefer not to say", "ethnicity": "Prefer not to say",
                     "disability_status": "Prefer not to say",
                     "veteran_status": "Prefer not to say"},
}

# Every PII-shaped value above, for the masking test: it asserts a property over
# all of them rather than over one hard-coded string.
PII_VALUES = (FULL_NAME, EMAIL, PHONE, PHONE_COMPACT, ADDRESS["line1"],
              ADDRESS["postcode"], LINKEDIN_URL)
