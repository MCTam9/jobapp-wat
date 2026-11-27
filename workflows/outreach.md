# Workflow: Cold outreach to firms (Phase 7)

**Objective.** Reach firms directly, before they advertise, with a working demo
attached to the message. Produce a reviewed Gmail draft per firm and a tracked
conversation per firm. **Never send anything.**

## Why this phase exists

165 applications through the boards produced a ~1.8% interview rate. Every
interview that went anywhere came from a small or mid-sized firm, and the two
that went furthest (Crossworks, Divercity) stalled on timing, not on them. The
boards are not broken, they are crowded: an advertised role has hundreds of
applicants and a sift that reads paper, which is the format their profile reads
worst in. A firm that has not advertised has no queue, and a principal who
watches a two-minute demo has seen something a CV cannot carry.

The channel is also already proven here, by hand:
`data/profile/Letters/_Follow Up.docx` is a log of cold and follow-up emails to
studios, with the addresses that answered. This workflow is that, made repeatable
and impossible to drop.

## When to use

- "Cold email some firms", "reach out to studios directly", "who should I be
  emailing?"
- "Follow up on the people I emailed" (step 8 — run it weekly)
- Re-approaching a firm that interviewed them before, now that there is something
  new to show.

## Do NOT use for

- **Applying to an advertised role.** That is Phases 2→5. If the firm has posted
  the job, the application is the right move and this is not.
- **Anything that sends.** No tool here sends, and none ever should. If asked to
  send, say no and point at invariant #1 in `workflows/README.md`.
- **Big practices.** 36 applications to mega/big firms produced 0 interviews.
  They sift on paper and a cold email lands with the same sift. Spend the
  attention on firms where one person can decide. That 36 was counted by hand;
  re-check it, never requote it, with
  `python tools/matching/calibrate_fit.py --dimension firm_size`, and read the `0`
  marker beside the bucket before treating it as settled.
- **Gambling / iGaming employers.** Hard exclude, as everywhere else.

## Where things live

| Thing | Path |
|---|---|
| Target list + rules | `config/outreach.yaml` |
| Per-firm research + email | `data/outreach/<Company>/research.md`, `email.md` |
| The conversation record | the **Outreach** tab (not Tracker v2 — see below) |
| Follow-up worklist | `python tools/outreach/query.py --due` |

**The Outreach tab is a different tab from Tracker v2, deliberately.** A firm you
have emailed is not a job you have applied to: it has no link, no salary, no
package, and no place in `output/1_pending/`, `output/2_active/` or `output/3_closed/`. Forcing it into the
tracker would bend five invariants at once. The two meet at exactly one point —
step 9, when a conversation becomes a real role.

---

## One-time setup

Gmail drafting signs in **as the user**, which is a second, separate Google
identity from the tracker's service account (a service account has no mailbox, so
it cannot hold a draft). Consent is a browser round-trip: the user runs it, the
agent cannot.

1. In Google Cloud, same project as the tracker: enable the **Gmail API**, create
   an **OAuth client ID of type "Desktop app"**, download it to `oauth_client.json`.
2. `python tools/outreach/gmail_auth.py --consent`
3. Verify: `python tools/outreach/gmail_auth.py --check`

The scope granted is `gmail.compose`, the narrowest one Google offers that can
create a draft. It technically permits sending; nothing in `tools/` ever does,
and `tests/meta/test_tool_conventions.py` greps the tool layer to keep it so.

**A second one-time step, only if the Outreach tab already exists** (2026-09-08):
`OUTREACH_COLUMNS` gained a `Tracker Link` column, appended after `Notes` so no
existing cell moves. `ensure_header` extends a header that is a strict PREFIX of
the code's (an appended column is the one drift that moves nothing) and still
refuses any other mismatch (exit 3, "header mismatch"). Run it once:

```bash
python tools/outreach/upsert_target.py --migrate-header
```

That creates the tab if absent, writes only the new tail cell on an existing
one, and touches no target row. Applied to the live tab 2026-09-08.

---

## Steps

### 1. Build the target list

```bash
python tools/outreach/build_targets.py --from-config --from-letters --output .tmp/outreach_targets.json
python tools/outreach/build_targets.py --from-tracker --sector A,Tech --output .tmp/outreach_targets.json
```

Every candidate is bucketed against Tracker v2 first. Firms mid-process
(Applied/Interview/Offer) and firms that said no are **excluded**; firms they have
interviewed with are **kept and flagged warm**, because they belong at the top of
the list, not off it. Read the `.buckets.json` sidecar before a batch: acronyms
do not normalise (RSHP will not match Rogers Stirk Harbour), so spot-check the
names you recognise.

### 2. Find the right inbox

```bash
python tools/outreach/find_contacts.py --input .tmp/outreach_targets.json --output .tmp/outreach_enriched.json
```

Ranking is deliberate: a named person first, then `studio@`/`hello@`/`info@`,
then `careers@`/`recruitment@` last. That inversion is right for small practices,
where the generic inbox reaches a director and the careers inbox is a CV dump.

Read the outcome tally. **`fetch-failed` is not `none-found`** — a site that
could not be read tells you nothing about whether the firm has a public address.
Check those by hand and put the address in `config/outreach.yaml` as an `email:`
override, which always wins over anything the scraper finds.

### 3. Put them on the tab

```bash
python tools/outreach/upsert_target.py --input .tmp/outreach_enriched.json --dry-run
python tools/outreach/upsert_target.py --input .tmp/outreach_enriched.json
```

Creates the tab and header on first run. Dedup is by normalised company, so
re-running enriches, never duplicates, and never restates Status.

### 4. Research the firm — AGENT WORK

For each target, write `data/outreach/<Company>/research.md`: **3 to 5 specific,
dated observations, each with the URL it came from.** A completed project and its
name, the tools they talk about using, what they have been hiring for, something
they published. This file is the evidence base; the email may claim nothing that
is not in it.

If you cannot find three specific things, that firm is not ready to write to.
Move on — a generic email to a good firm burns the address permanently, and there
is no second first contact.

### 5. Write the email — AGENT WORK

Write `data/outreach/<Company>/email.md`. Front matter carries the envelope so
the address travels with the words:

```markdown
---
to: studio@example.com
subject: A tool that watches Southwark planning applications
---

Body, 120-180 words.
```

Calibrate tone on the two or three nearest letters in `data/profile/Letters/`
(for studios: `TAM_Cover Letter_Cross Works.docx` and its neighbours). The shape
that works:

1. **Open on something true about them** — from `research.md`, not from their
   About page's adjectives. One sentence.
2. **What they built, once** — the systems/computational angle, concrete.
3. **One link.** The demo. Not the CV, not the portfolio, not all three.
4. **A small, concrete ask** — twenty minutes, or "worth a conversation?".

Rules that are enforced, not suggested: 180 words, exactly one link, the firm's
name in the body, no em-dashes, no gap confessions, no "I hope this email finds
you well", and every tool or technology named must trace to
`profile/master_profile.json`. Attachments are off by default: a cold email with
a PDF stapled to it reads as a mailshot.

### 6. Lint it

```bash
python tools/outreach/lint_email.py --target data/outreach/PLACEHOLDER
```

Fix until PASS. The truth/tone checks are the same ones that guard cover letters,
imported from `tools/quality/lint_application.py`, never copied.

### 7. Create the draft

```bash
python tools/outreach/create_draft.py --target data/outreach/PLACEHOLDER --company "Example Studio" --dry-run
python tools/outreach/create_draft.py --target data/outreach/PLACEHOLDER --company "Example Studio"
```

Lints again in-process, creates the Gmail draft, and stamps the row `Drafted`
with the draft id in one motion. It also checks the `to:` against the address on
that firm's row, which lint cannot do offline: the right words sent to the wrong
studio is silent and unrecoverable.

**Then stop.** Tell the user the drafts are ready and where. They reads and sends.

### 8. Log the send, then work the cadence

After they sends:

```bash
python tools/outreach/set_fields.py --company "Example Studio" --sent
```

That stamps the date and schedules the nudge together, because a `Sent` row with
no follow-up date looks handled and is actually dropped. Weekly:

```bash
python tools/outreach/query.py --due
python tools/outreach/query.py --audit
```

Draft each nudge as `email_followup1.md` in the same folder, lint it with
`--followup` (100 words, no new link needed), draft it with `--file
email_followup1.md --followup`, and after sending:

```bash
python tools/outreach/set_fields.py --company "Example Studio" --followup-sent
```

Two nudges, then the row closes itself to `Cold`. That is not a failure: it is a
firm to re-approach in six months with something new.

### 9. When a conversation becomes a role

Run the normal pipeline — `tools/generate/save_jd.py`, Phase 4 tailoring, then
`tools/tracker/sheets_upsert_job.py` with `source: Outreach` and status
`Interested`. Then close the outreach row:

```bash
python tools/outreach/set_fields.py --company "Example Studio" status=Converted
```

From that point the Tracker v2 row owns it: the package, the artifacts, the
audit. Nothing is tracked twice.

**The reverse direction also exists.** Step 9 is a cold conversation growing a
tracker row; `workflows/tailor_application.md`'s "The warm path for tier 1"
runs the same tools the other way round, for a role that already had an
advert: after a tier-1 application is submitted, it finds a contact with
`find_contacts.py`, upserts an Outreach row carrying `tracker_link` (that
row's `link` cell, so the two tabs join on a value instead of a name), and
drafts a short warm note. Same tab, same statuses, same "never sends" rule;
only the direction of travel differs.

---

## Statuses on this tab

`Identified` → `Drafted` → `Sent` → `Replied` → `Meeting` → `Converted`, with
`Declined` and `Cold` as the ends. Deliberately disjoint from the tracker's
statuses so the two vocabularies can never be confused for one another.

## Recovery

| Symptom | Cause | Fix |
|---|---|---|
| `gmail_auth.py --check` exits 1 | never consented, or the token expired | `python tools/outreach/gmail_auth.py --consent` |
| `create_draft.py` exits 3, "no outreach row" | drafting for a firm never upserted | run step 3 first |
| `create_draft.py` exits 3, RECIPIENT mismatch | the email and the row disagree on the address | fix whichever is wrong; do not override |
| `upsert_target.py` exits 3, header mismatch | the tab's columns drifted from `OUTREACH_COLUMNS` | reconcile the tab; do not let a tool relabel it |
| `find_contacts.py` reports `fetch-failed` | site blocked or down | check by hand, add an `email:` override in `config/outreach.yaml` |
| `query.py --audit` reports `dropped` | a Sent row with no follow-up date | `set_fields.py --company X --sent`, or set `next_followup` |

## What this workflow does NOT do

- **It does not send email.** It creates drafts. The user sends. This is the same
  rule as never auto-submitting an application form, for the same reason.
- It does not decide who to write to. Bucketing is mechanical; whether a firm is
  worth the attention is a judgment, and it is the user's or the agent's.
- It does not write the email. Research and prose are agent work; the tools carry
  the envelope, the gate, and the record.
- It does not manage applications. The moment a role is real, Phases 2→5 own it.
