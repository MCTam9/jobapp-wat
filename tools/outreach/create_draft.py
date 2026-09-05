"""Turn a linted email.md into a Gmail DRAFT, and record it on the Outreach tab.

THIS TOOL DOES NOT SEND, AND NO TOOL IN THIS REPO DOES. It leaves a draft in
The user's mailbox; they reads it and presses send. That is the same rule as Phase
6, which fills an application form and stops before submit, and it is here for
the same reason: the review is where the mistakes get caught, and a system that
sends is a system whose mistakes are already in someone else's inbox.

    python tools/outreach/create_draft.py --target data/outreach/Crossworks --company Crossworks
    python tools/outreach/create_draft.py --target data/outreach/Crossworks --company Crossworks --dry-run

Three things happen in ONE motion, on purpose:

  1. the lint gate runs (the same checks as lint_email.py, in-process),
  2. the draft is created,
  3. the Outreach row is patched to Drafted with the draft id.

Splitting them is what produces a draft in Gmail that nothing on the tab points
at, which then gets sent twice or forgotten entirely. If the row cannot be found,
the tool refuses BEFORE creating anything, so the failure is "nothing happened"
rather than "half of it happened".

The recipient check lives here rather than in lint_email.py because this is where
the row is loaded: the `to:` in the email must match the Email cell for the firm
the email is about. Pasting the right words to the wrong studio is a silent,
unrecoverable error, and it is exactly the kind a tired human makes at draft 11.

Env: GMAIL_OAUTH_CLIENT_FILE + GMAIL_TOKEN_FILE (see gmail_auth.py),
GOOGLE_APPLICATION_CREDENTIALS, JOB_TRACKER_SHEET_ID (or --sheet-id).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _cli import EXIT_OK, EXIT_REFUSED, EXIT_USAGE, die, run  # noqa: E402
from _gmail import (build_mime, create_draft, draft_url,  # noqa: E402
                    get_gmail_service, parse_email_md, word_count)
from _sheets import _col_letter, get_sheets_service, resolve_sheet_id  # noqa: E402
from _outreach import (OUTREACH_COLUMNS, add_outreach_args,  # noqa: E402
                       find_outreach_row, read_outreach_rows)
import lint_email as L  # noqa: E402

_COL = {key: i for i, (_, key) in enumerate(OUTREACH_COLUMNS)}


def gate(meta: dict, body: str, company: str, research: str, *,
         followup: bool = False) -> list[str]:
    """Every lint_email check, in-process. One implementation, two entry points."""
    issues = L.check_envelope(meta)
    issues += L.check_shape(body, followup=followup)
    issues += L.check_personal(body, company, str(meta.get("contact") or ""))
    issues += L.check_truth({"email.md": body}, L.canonical_corpus(), L.learning_terms())
    issues += L.check_ai_ness(body)
    issues += L.check_confidence(body)
    return issues


def check_recipient(to: str, row: dict) -> list[str]:
    """The address in the email must be the one on this firm's row."""
    on_row = str(row.get("email") or "").strip().lower()
    if not on_row:
        return [f"RECIPIENT: the Outreach row for {row.get('company')} has no email "
                f"address, so nothing confirms {to!r} is the right one. Set it: "
                f"tools/outreach/set_fields.py --company {row.get('company')!r} "
                f"email={to}"]
    if on_row != to.strip().lower():
        return [f"RECIPIENT: this email is addressed to {to!r} but the Outreach row "
                f"for {row.get('company')} says {on_row!r}. One of them is wrong; "
                f"a right email to the wrong studio cannot be undone."]
    return []


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--target", type=Path, required=True,
                    help="data/outreach/<Company>/ holding email.md")
    ap.add_argument("--company", help="the Outreach row to record this on "
                                      "(default: the target directory's name)")
    ap.add_argument("--file", default=L.EMAIL_FILENAME,
                    help=f"which file in the target dir (default: {L.EMAIL_FILENAME}; "
                         f"use email_followup1.md for a nudge)")
    ap.add_argument("--followup", action="store_true",
                    help="lint under the follow-up rules and thread the reply")
    ap.add_argument("--thread-id", help="Gmail thread to attach the draft to")
    ap.add_argument("--dry-run", action="store_true",
                    help="print exactly what would be created; write nothing")
    ap.add_argument("--allow-lint-fail", action="store_true",
                    help="draft anyway despite lint failures (deliberate override)")
    add_outreach_args(ap)
    args = ap.parse_args()

    if not args.target.is_dir():
        die(f"--target is not a directory: {args.target}", EXIT_USAGE)
    path = args.target / args.file
    if not path.is_file():
        die(f"no {path}", EXIT_USAGE,
            fix="write the email first (workflows/outreach.md step 3)")

    company = args.company or args.target.name.replace("_", " ")
    meta, body = parse_email_md(path.read_text(encoding="utf-8"))
    research_path = args.target / L.RESEARCH_FILENAME
    research = research_path.read_text(encoding="utf-8") if research_path.is_file() else ""

    # Resolve the row FIRST. Refusing before anything is created is what keeps a
    # failure to "nothing happened" instead of "a draft exists and nothing knows".
    args.sheet_id = resolve_sheet_id(args.sheet_id)
    sheets = get_sheets_service()
    rows = read_outreach_rows(sheets, args.sheet_id, args.tab)
    row = find_outreach_row(rows, company=company)

    issues = gate(meta, body, company, research, followup=args.followup)
    issues += check_recipient(str(meta.get("to") or ""), row)

    print(f"create_draft — {args.target.name}/{args.file}")
    print("=" * 62)
    print(f"  to       {meta.get('to')}")
    print(f"  subject  {meta.get('subject')}")
    print(f"  words    {word_count(body)}")
    print(f"  row      {row['_row']} ({row.get('company')}, {row.get('status') or 'no status'})")
    attach = meta.get("attach") or []
    if isinstance(attach, str):
        attach = [attach]
    if attach:
        print(f"  attach   {', '.join(str(a) for a in attach)}")
    print()
    for i in issues:
        print(f"  ! {i}")
    if issues and not args.allow_lint_fail:
        print(f"\n  REFUSED: {len(issues)} lint issue(s). Fix them, or pass "
              f"--allow-lint-fail if you truly mean it.")
        return EXIT_REFUSED
    if issues:
        print(f"\n  {len(issues)} issue(s) overridden by --allow-lint-fail.")

    raw = build_mime(str(meta.get("to") or ""), str(meta.get("subject") or ""),
                     body, attachments=attach, cc=meta.get("cc"))

    if args.dry_run:
        print("\n  dry-run: no draft created, no cell written.")
        print("  ---- body ----")
        for line in body.splitlines():
            print(f"  | {line}")
        return EXIT_OK

    draft = create_draft(get_gmail_service(), raw, thread_id=args.thread_id)
    draft_id = draft.get("id", "")

    # Same motion: the tab learns about the draft as it is created.
    cells = {"status": "Drafted", "draft_id": draft_id}
    sheets.spreadsheets().values().batchUpdate(
        spreadsheetId=args.sheet_id,
        body={"valueInputOption": "USER_ENTERED",
              "data": [{"range": f"{args.tab}!{_col_letter(_COL[k])}{row['_row']}",
                        "values": [[v]]} for k, v in cells.items()]}).execute()

    print(f"\n  draft created: {draft_id}")
    print(f"  {draft_url(draft_id)}")
    print(f"  row {row['_row']} -> Drafted")
    print("\n  Nothing has been sent. Read it in Gmail, then send it yourself.")
    print(f"  After sending: python tools/outreach/set_fields.py --company "
          f"{row.get('company')!r} --sent")
    return EXIT_OK


if __name__ == "__main__":
    run(main)
