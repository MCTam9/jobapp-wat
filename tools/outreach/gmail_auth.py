"""Authorise Gmail for outreach drafting, once, and check it afterwards.

This is a SEPARATE sign-in from the tracker's. The tracker uses a service-account
key (a robot with no mailbox); a draft has to land in the user's own mailbox, so
this one signs in as the user. Consent is a browser round-trip, so it cannot be
done by an agent on their behalf: run it, approve it, and it never asks again.

    python tools/outreach/gmail_auth.py --consent     # once, opens a browser
    python tools/outreach/gmail_auth.py --check       # is it still good?
    python tools/outreach/gmail_auth.py --check --json

The granted scope is gmail.compose, which is the narrowest scope Google offers
that can create a draft. It technically permits sending; nothing in tools/ ever
does, and a meta-test enforces that. If you ever want the token to be able to do
less, there is no smaller scope to ask for.

Exit: 0 ready, 1 not authorised (--check), 4 no client file / consent failed.

Env: GMAIL_OAUTH_CLIENT_FILE (default oauth_client.json), GMAIL_TOKEN_FILE
(default token.json).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _cli import EXIT_NO, EXIT_OK, die, run  # noqa: E402
from _gmail import (GMAIL_SCOPES, account_email, client_file,  # noqa: E402
                    consent, get_gmail_service, load_credentials, token_file)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--consent", action="store_true",
                    help="run the one-time browser consent and write the token")
    ap.add_argument("--check", action="store_true",
                    help="report whether the cached token still works")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if not (args.consent or args.check):
        args.check = True          # the harmless default; --consent is the loaded one

    if args.consent:
        print(f"  client file: {client_file()}")
        print("  opening a browser for Google consent (scope: gmail.compose)...")
        consent()
        print(f"  authorised. token written to {token_file()}")

    creds = load_credentials(allow_missing=True)
    if creds is None:
        if args.json:
            print(json.dumps({"authorised": False, "token": str(token_file()),
                              "client_file": str(client_file()),
                              "client_file_present": client_file().exists()}, indent=2))
        else:
            print("  Gmail: NOT authorised")
            print(f"  client file {'found' if client_file().exists() else 'MISSING'}: "
                  f"{client_file()}")
            # Distinguish "never signed in" from "signed in, then it lapsed".
            # They need the same command but mean very different things: the
            # second is the routine 7-day Testing-mode expiry, and reading it as
            # a broken setup sends you back into the Cloud console for nothing.
            if token_file().exists():
                print("  a token exists but is no longer usable — this is the "
                      "routine expiry (7 days, while the consent screen is in "
                      "Testing mode), not a setup fault.")
            print("  fix: python tools/outreach/gmail_auth.py --consent")
        return EXIT_NO

    # Prove the token actually works rather than merely parsing. An expired
    # refresh token deserializes fine and fails at the first real call, which
    # would otherwise surface halfway through drafting a batch.
    email = account_email(get_gmail_service(creds))
    if args.json:
        print(json.dumps({"authorised": True, "account": email,
                          "scopes": GMAIL_SCOPES, "token": str(token_file())}, indent=2))
    else:
        print(f"  Gmail: authorised as {email}")
        print(f"  scopes: {', '.join(GMAIL_SCOPES)}")
        print("  drafts only: no tool in this repo can send.")
    return EXIT_OK


if __name__ == "__main__":
    run(main)
