# CHANGELOG — what changed in the system, and why

This is the **de-identified engineering log**: what broke in the framework, what
was changed, and what the change was measured against. Newest first.

It is deliberately NOT the session log. Live application state — which employers,
which rounds, which salary bands, who said what — is personal data and lives in
`HANDOFF.local.md`, which is gitignored. This file is published, so an entry here
keeps the **date, the mechanism, the measurement and the consequence**, and drops
the proper noun. See CLAUDE.md "Writing about incidents".

The lessons survive that trade completely. "A `--fast` fill got a session flagged
by anti-bot scoring" is the whole finding; naming the employer adds nothing to it.

---

## 2026-09-05 — the repo can be published: a leak gate, and personal data out of tracked files

**Done:** `tools/leakcheck.py` plus two hooks and two meta-tests. The `.gitignore`
rules had held perfectly since the first commit — no ignored path was ever
committed — and the repo still carried a full identity dossier (name, email,
phone, home address with postcode, LinkedIn URL) inside one test fixture, because
real values were the convenient thing to type. Ignore rules cannot stop data that
is typed into a tracked file.

- **The gate holds its terms outside the repository.** A scanner that greps for an
  email address contains that email address. The denylist resolves from
  `$JOBAPP_DENYLIST`, then `~/.config/jobapp/denylist.txt`, then a gitignored
  `.leakcheck/`. Reports are masked (`path:line entry #N`), because a leak report
  that quotes the leak is a second copy of it and reports land in CI logs.
- **A missing denylist is a third state, not a pass.** A stranger's clone exits 0
  while printing `identifier scan SKIPPED`; hooks and the owner pass
  `--require-denylist`, where absence is `EXIT_REFUSED`. Blocking a contributor
  over a list they cannot see would be wrong; silently reporting green would be
  worse.
- **It caught its own docstring on the first run**, which is the argument for
  building the gate before doing the scrub.
- **Two meta-tests, deliberately different in kind.** One runs the gate and skips
  without a denylist. The other matches on SHAPE — personal-mail domain, UK mobile
  outside Ofcom's reserved drama range, LinkedIn URL, postcode, Sheet id — needs no
  denylist, runs on any clone, and is the one that would actually have caught the
  home address, since nobody denylists an address they forgot they wrote down.
- **A `Write|Edit` PreToolUse hook** blocks the realistic recurrence path, which is
  not someone typing their own phone number: it is an agent pasting a real company
  name into a workflow while dutifully recording an incident, exactly as the
  self-improvement loop asks it to.
- **`tests/persona.py`** is now the single synthetic identity: RFC 2606
  `example.com`, an Ofcom drama-range number (07700 900000-900999, reserved so
  fiction cannot ring a stranger), and a placeholder postcode.
- **The masking test got stronger by being de-identified.** It asserted that one
  free-mail domain was absent from the mask of a real address. It now asserts over
  every persona value that no three-character run of the input survives.
- **Config split, matching the existing `profile/*.sample.json` convention.**
  `search`, `ats_boards` and `outreach` ship as `.sample.yaml` and the real files
  are gitignored. `outreach.yaml` is non-negotiable: it holds other people's names
  and inboxes. Resolution is an explicit `cp`, not a silent fallback to the sample,
  because a silent fallback would burn a proxied browser session scraping targets
  the user never asked for.
- **Four tests were reading gitignored personal data** and could not run on a
  clone. Three now use fixtures, which is strictly better: the screening-bank test
  also runs over the committed sample, so the sample can no longer rot, and the
  render tests stopped false-failing every time a real CV was edited. The fourth
  audits the owner's real 155-package corpus, cannot be fixtured without testing
  nothing, and is now `@pytest.mark.owner`, deselected by default — it used to pass
  **vacuously** on a clone, auditing zero documents and reporting green, which is
  worse than a skip because it looks like coverage.

**Retro / system-health:** the general lesson is that "personal data" in a repo is
three separate problems with three separate fixes. Secrets want ignore rules;
operating config wants a sample/real split; incident prose wants a convention,
because the loop that makes the docs good is the same loop that puts names in them.

## 2026-09-04 — a tighter age window was silently binning live roles

**Done:** `combine_jobs.py` now refuses (exit 3) when `--max-age-days` is tighter
than the configured window, naming how many in-policy roles the tightening would
delete, and takes `--tighten-age` to proceed.

A CLI window of 14 against a configured 30 deleted **171 roles the policy would
have kept** in a single sweep, including one the user found by hand two days later
and applied to. The run printed `age:286` and looked healthy, because a count
cannot distinguish a stale posting from an in-policy one. The habit came from this
repo: `scrape_jobs.md`'s own worked example carried the override for months.

Second finding: **board `posted` dates are not reliable enough to filter tightly
on.** One aggregator dated a role eleven days earlier than the employer's own
careers page. Treat `max_age_days` as a coarse anti-archive guard, not a freshness
signal.

## 2026-09-02 — parallel renders were shipping the wrong candidate's CV

**Done:** `_chrome_print` wrote its intermediate HTML to `.tmp/<basename>.html`, so
every `CV.md` in the repo shared **one** file and a sibling render overwrote it
between the write and Chrome's read. Symptoms in escalating order: an auto-fit
scale that jittered 0.85-1.00 across identical runs (agents trimmed real content
chasing a phantom overflow), then **PDFs containing another package's CV
entirely** — measured across 150 packages, including one already-sent package
whose PDF held an unrelated role's CV.

Fixed with a per-process, per-call temp name, guarded by tests that fail against
the old shared-name code.

**Retro / system-health:** the durable lesson outlives the bug. Every quality gate
in this repo reads the **markdown**; only the fit check rendered a PDF, and a
*temporary* one. So a `CV.pdf` whose bytes were somebody else's document passed the
entire gate stack and looked perfect in every log. `verify_package_pdfs.py` closes
that blind spot by reading the artifact that actually gets sent.

## 2026-07-31 — the docs are now bound to the CLIs by a test

**Done:** nothing mechanically connected `workflows/*.md` to `tools/*.py`, so SOPs
drifted and invariants became fiction. Three meta-tests now hold the line, and they
earned their keep on arrival — the `--help` test caught four tools broken by an
earlier commit in the same series.

- **A migration tool was a loaded gun.** No `main()`, no `__name__` guard, so its
  four destructive `batchUpdate` calls ran at IMPORT time: `--help` rebuilt the
  tracker and discarded manual edits. Probing an unfamiliar tool with `--help` is
  the single most natural thing an agent does. Archived and gated behind an
  explicit `--confirm`.
- **The prescribed enrich-upsert was destroying data.** The workflow said "build a
  small JSON with the same link plus the fields to update", and an update rewrote
  all 17 cells, blanking Sector/Salary/Notes and resetting status. Updates now
  patch only supplied fields; `--replace-row` is the opt-in for the old behaviour.

## 2026-07-31 — three unevidenced claims reached submitted applications

**Done:** the writing quality gate became a **tool** (`lint_application.py`) rather
than prose guidance in a workflow, because prose guidance gets run when there is
time and skipped when there is not.

Three fabricated claims reached **six submitted applications**: a tool the user
does not use, a certification that does not exist, and a vendor name that was never
in the profile. Root cause was not carelessness. The master profile was thin, so
gaps got filled with plausible-sounding guesses, and **every one was wrong BECAUSE
it sounded right** for the profile. The third was caught by the new tool on its
very first run, across 20 files, after two rounds of careful manual checking had
missed it.

**Retro / system-health:** machines are better at this check than a person is. A
truth failure is never fixed by editing the profile to match the CV; the one
sanctioned edit is adding a genuinely-committed skill to `currently_learning`,
which evidences a "Currently building:" line only.

## 2026-07-20 — the apply flow moved off the proxy onto the user's own IP

**Done:** submissions were being blocked at the last step. A residential proxy IP
is shared and scored, and an application form is authenticated and tied to a real
identity — a genuine applicant does not arrive from a datacentre-adjacent address.
Scraping still goes through the proxy; **applying** now runs in real Chrome on the
user's own connection, in a visible window, so the human can verify and submit.

**Retro / system-health:** the two activities have opposite requirements and were
sharing one driver. Anonymity helps a scraper and hurts an applicant.

---

## Pipeline at a glance

The phases (see `workflows/README.md` for the routing table):

1. **build_master_profile** — parse your CVs (`data/profile/`) → `profile/master_profile.json`.
2. **scrape_jobs** — `config/search.yaml` → deduped job list (`.tmp/jobs_raw.json`).
3. **match_and_score** — fetch JDs, extract keywords, score against the profile.
4. **tailor_application** — render a tailored CV + cover letter per chosen role.
5. **track_application** — upsert + colour the Google Sheet tracker.
6. **fill_application** *(optional)* — fill the employer form + attach the PDFs. Static
   forms: two-pass (`form_extract_fields` → `form_fill_fields`). SPA/SuccessFactors: live
   attach-and-fill (`apply_session` → `form_autofill_live`). Never submits — the human does.

## Invariants (do not break)

- **Prepare, never auto-submit.** The agent stages materials; the human sends them.
- **No fabrication.** Only re-frame real experience from `profile/master_profile.json`.
- **Secrets stay in `.env` / `credentials.json`** (both gitignored). Never commit
  real sheet IDs, service-account keys, profile IDs, or contacts.

Onboarding (wiring the repo to your own accounts and profile) lives in
[`SETUP.md`](SETUP.md); the rolling session log is private in `HANDOFF.local.md`.
