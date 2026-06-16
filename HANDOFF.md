# HANDOFF — session-to-session catch-up

> Read this before making changes. Append the latest state at the top.

This file is the rolling log that lets a fresh agent session pick up where the
last one left off. Keep entries short, newest-first, and focused on **state**
(what is done, what is in progress, what is blocked) rather than narration.

**New here? This is not the onboarding doc** — see [`SETUP.md`](SETUP.md) to wire
the repo to your own accounts/profile, then `python tools/doctor.py` to verify.
This file is for ongoing session state only.

Your own working notes are private: keep them in `HANDOFF.local.md` (gitignored)
if they contain names, contacts, sheet IDs, or other personal data. Commit only
generic, shareable status here.

## Suggested entry format

```
## YYYY-MM-DD — one-line summary of the session

**Done:** what shipped (tools built, tests passing, workflows updated).
**In progress:** what is partially built and where it stands.
**Blocked:** anything waiting on credentials, account warm-up, rate limits, or a
  human decision.
**Next:** the obvious next step for the following session.
**Retro / system-health:** what broke or felt manual this session, and the
  workflow/tool change it implies (or "none"). This is the self-improvement hook
  — run `workflows/self_improve.md` to turn a recurring snag into a committed
  fix instead of re-hitting it next session.
```

## Pipeline at a glance

The phases (see `workflows/README.md` for the routing table):

1. **build_master_profile** — parse your CVs (`data/profile/`) → `profile/master_profile.json`.
2. **scrape_jobs** — `config/search.yaml` → deduped job list (`.tmp/jobs_raw.json`).
3. **match_and_score** — fetch JDs, extract keywords, score against the profile.
4. **tailor_application** — render a tailored CV + cover letter per chosen role.
5. **track_application** — upsert + colour the Google Sheet tracker.

## Invariants (do not break)

- **Prepare, never auto-submit.** The agent stages materials; the human sends them.
- **No fabrication.** Only re-frame real experience from `profile/master_profile.json`.
- **Secrets stay in `.env` / `credentials.json`** (both gitignored). Never commit
  real sheet IDs, service-account keys, profile IDs, or contacts.

---

> Onboarding (wiring the repo to your own accounts, profile, and search targets)
> moved to [`SETUP.md`](SETUP.md). This file stays session-state only.
