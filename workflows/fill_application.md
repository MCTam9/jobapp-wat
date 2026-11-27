# Workflow: fill_application

## Objective
For a chosen job, fill out the employer's online application form: enter all of
The user's personal info, upload the tailored CV + cover-letter PDFs, and write
cohesive answers to any free-text questions so they complement the CV/letter.
**Fill and upload only — NEVER submit** (README invariant #1). The form is left
on screen for the user to verify and submit themselves. **No fabrication**
(invariant #2): a field with no real value is skipped and reported, never invented.

## When to use
- "Fill out the application for <job>", after `tailor_application` has produced
  `output/1_pending/<Company>_<Role>/CV.pdf` + `CoverLetter.pdf`.

## Two paths — pick by portal type
- **LIVE path (default for SPA portals: SAP SuccessFactors — EY, Dentons — and any
  shadow-DOM / multi-step form).** One long-lived browser the human drives (login,
  wizard navigation, captchas); a tool attaches over CDP and fills the *current*
  step against LIVE element handles. Fixes stale selectors, shadow DOM, and wizards.
  See **"Live apply session"** below. Prefer this whenever the two-pass path missed
  fields or the portal is a SPA.
- **Two-pass path (fallback for STATIC forms: Greenhouse / Lever / generic).** The
  original `form_extract_fields.py` → `form_fill_fields.py` file-handoff. Simpler,
  fine for static server-rendered forms. Steps in **"Two-pass path"** below.

## Do NOT use for
- Submitting an application (always manual, both paths).
- Auto-advancing a multi-page wizard — neither path clicks Next; the human advances
  and the fill is re-run per step (the live tool detects and reports the Next button).

## The WAT split
| Step | Who | Why |
|---|---|---|
| Scrape the form into a field map | **Tool** `form_extract_fields.py` | Deterministic DOM extraction |
| Write the free-text answers + pick dropdown-question choices (voice, framing, no fabrication) | **Agent** | Judgment — same as cover-letter prose |
| Fill fields, select dropdowns, upload files | **Tool** `form_fill_fields.py` | Deterministic; structurally cannot submit |
| Verify everything + click Submit | **The user** | Human gate |

## Tools
| Tool | Role | Status |
|---|---|---|
| `tools/apply/apply_session.py` | **LIVE path** — open one long-lived headful CDP browser (per-portal profile + proxy) the human logs into + navigates. Run in background. | Built |
| `tools/apply/form_autofill_live.py` | **LIVE path** — attach over CDP, scan the current step's LIVE DOM (pierces shadow roots + iframes), map + fill in one session; `--dry-run`. Writes `.tmp/autofill_report.json`. | Built |
| `tools/scraping/login_session.py --portal <name>` | Bank a portal login into its per-portal `.sessions/<slug>` profile (linkedin \| sap_ey \| sap_dentons). | Built |
| `tools/apply/form_extract_fields.py` | Two-pass Pass 1 — application URL → form-map JSON | Built |
| `tools/apply/form_fill_fields.py` | Two-pass Pass 2 — fill from form map + answers; `--dry-run` | Built |
| `tools/apply/select_yesno.py` | Answer custom-rendered **Yes/No** questions the fillers leave `unmatched` (Ashby-style: label/sibling-named controls in shadow DOM / iframes). Attaches over CDP, groups each Yes/No pair with its question, clicks the requested option. `--dry-run` lists them; answers map question-substring → Yes/No. Same never-submit safety. | Built |
| `tools/apply/probe_combobox.py` | Diagnostic — dump what a combobox renders for a typed query (debug `no_option_match`); read-only, selects nothing | Built |
| `form_extract_fields.py --list-add-buttons` | Diagnostic — list every "Add another …" control text on the page (to pick `--add-section` hints); read-only | Built |
| `config/site_adapters.yaml` | Per-portal quirks (match markers, combobox selectors, `field_overrides`, wizard hints). The **self-improvement surface** for the live path. | Built |

## Inputs
| Input | Source |
|---|---|
| Application URL | the job's apply link (tracker `link` / JD) |
| Field-map patterns | `config/form_field_map.yaml` |
| Recurring discrete answers | `profile/application_answers.json` (address, links, salary, sponsorship, EEO defaults) |
| Recurring **screening** answers | `profile/application_answers.json` → `screening` block (see below) |
| Identity fallback | `profile/master_profile.json` (name, email, phone) |
| Free-text answers | **agent-authored** per application (`.tmp/answers.json`) |
| Tailored PDFs | `output/1_pending/<Company>_<Role>/CV.pdf`, `CoverLetter.pdf` |

## Data contracts
- Form map: `tools/_schemas/form_map.json` (Pass-1 output).
- Answers: `tools/_schemas/answers.json` — `{ url, free_text: {selector: text},
  overrides: {canonical_key: value} }`. Value resolution in the fill tool:
  `overrides` > `application_answers.json` > `master_profile.json`.

## The screening bank — decide a recurring question ONCE (added 2026-08-06)

Screening multiple-choice questions ("Which best describes your experience building
backend systems in production?", "your hands-on experience deploying AI systems") carry
no `canonical_key`, so until now they could only live in `.tmp/answers.json` — which is
thrown away after each application. That meant re-deriving the same judgement from the
master profile on every form, and **a judgement remade repeatedly is a judgement that
drifts**: the same evidence can land on "owned end-to-end" one week and "contributed
significantly" the next. Same failure class as the fabrications the lint tool now catches.

Decide it once, in the `screening` block of `profile/application_answers.json`:

```json
"screening": {
  "<the question's visible label>": {
    "answer":   "<the full option TEXT, copied from the form>",
    "evidence": "<why it's true, traced to master_profile.json>"
  }
}
```

Rules the tool enforces (`tests/apply/test_screening_bank.py`):
- **Per-run wins.** `.tmp/answers.json` `free_text` is consulted first; the bank is only
  a fallback. A role-specific answer authored today always beats the stored default.
- **No option match → skipped, never guessed.** A different form offering different
  options gets `no_option_match` in the skipped report, not a nearest-neighbour guess.
- **Store option TEXT, not a letter.** `match_option` is substring-based, so a bare `"A"`
  would match almost any option on the page.
- **`evidence` never reaches a form.** It exists so a later pass can re-check the claim
  instead of trusting it. Keys starting with `_` are documentation, not answers.
- **Blank answer = undecided** → omitted, so the field is skipped and reported (invariant #2).

When a form asks something close to a banked question but the options differ materially,
answer it fresh in `.tmp/answers.json`. Never bend the stored answer to fit.

## Browser for the apply flow — OWN home IP, no proxy (the block fix)
The apply tools open a **headful, logged-in** window. **Apply runs on the `own`
driver by default: real Chrome (`channel="chrome"`) on the user's OWN home IP, NO
proxy.** This is the fix for submissions getting flagged: reCAPTCHA v3 / Turnstile
list *"using a VPN or proxy"* as their #1 spam signal, so filling+submitting through
the residential proxy gets flagged even with perfect human-typing. Applying is
authenticated and tied to the user's real identity — a genuine applicant uses their
own network, so the proxy is simply wrong here (it's right for *scraping*, which is
untouched and stays on the proxy).

Driver selection is **independent of scraping**: the apply tools force
`JOBAPP_BROWSER_DRIVER=own` for their own process (via `use_apply_driver()` /
`apply_session.py`), so scraping's global proxy setting is untouched and both can run
at once. Override the apply driver with `JOBAPP_APPLY_DRIVER` (own|proxy|adspower).
- **Own apply session (default):** bound to the persistent per-portal profile
  (`.sessions/<slug>`). Log in ONCE first with
  `python tools/scraping/login_session.py --portal <name>` (which now uses the OWN
  home IP for apply portals, matching where you apply). Override the dir with
  `JOBAPP_APPLY_PROFILE_DIR`. Keep the profile DEDICATED — never the user's everyday
  Chrome profile — so their daily Google/browsing identity stays isolated from automation.
- **Proxy apply session (legacy fallback):** `apply_session.py start --proxy` (or
  `JOBAPP_APPLY_DRIVER=proxy`) reverts to the residential-proxy driver. Only for the
  rare case the own IP itself is the problem — expect submit-time flagging.
- **AdsPower (backup):** pass `--profile-id <id>` (or `JOBAPP_APPLY_DRIVER=adspower`
  + `ADSPOWER_JOBAPP_PROFILE_ID`) to use the old CDP path instead.
If none is configured (driver resolves to `direct`), the fill tool refuses — a
visible, logged-in window is required so the user can verify + submit.

## Own/proxy driver: hold the window open (`--hold`)
AdsPower keeps its own window open after Playwright disconnects; the **own and proxy
drivers launch their own Chromium/Chrome and close it when the fill script exits**, so
without a hold the filled form vanishes before the user can submit. On the own/proxy
drivers ALWAYS pass `form_fill_fields.py --hold <seconds>` (e.g. 1800) and run it in the
background so the window persists for review + submit. Nothing is auto-submitted regardless.

## Live apply session (SPA portals: SAP SuccessFactors — EY / Dentons)

Why this exists: the two-pass path captures selectors in one browser session and
re-resolves them in a second. On a SPA the generated ids and iframe URLs mutate
between the passes, so the selectors go stale; BeautifulSoup also can't see
shadow-DOM widgets, and the fill tool can't traverse a wizard. The live path does
scan+map+fill in ONE attach against live element handles, so nothing goes stale,
open shadow roots + iframes are pierced automatically, and the human owns the risky
parts (login, wizard steps, captchas).

Security: tools NEVER touch credentials — the human logs in. Each portal has its
own gitignored `.sessions/<slug>` cookie jar (never mixed with LinkedIn). Log in
through the SAME proxy IP you apply from. No auto-submit / no auto-navigate.

**Steps (live):**
1. **Bank the login once** (first time on a portal):
   `python tools/scraping/login_session.py --portal sap_ey`  → log in by hand.
2. **Open the apply session** (run in the BACKGROUND — it blocks to hold the window):
   `python tools/apply/apply_session.py start --portal sap_ey`
   In that window, finish any login and **navigate to the first application step**.
3. **Author `.tmp/answers.json`** — free-text answers keyed **by the field's LABEL**
   (the live handle is ephemeral, so key by the human question, not a selector) plus
   any per-role `overrides` keyed by canonical key. Same no-fabrication rule.
4. **Dry-run, then fill the current step:**
   `python tools/apply/form_autofill_live.py --portal sap_ey --answers .tmp/answers.json --cv output/1_pending/<..>/CV.pdf --cover-letter output/1_pending/<..>/CoverLetter.pdf --screenshot .tmp/filled.png --dry-run`
   Review the plan + `.tmp/autofill_report.json`; re-run without `--dry-run` to fill
   the live window.
5. **Self-improvement loop (the adaptive bit):** for each entry in the report's
   `unmatched[]`, decide what it is and record the fix in `config/site_adapters.yaml`
   under that portal — a `field_overrides` regex (`label/name → canonical_key`) for a
   mis/unmapped field, or fix the `combobox` selectors for a picker that wouldn't
   open/match. Editing this config is WAT-legal (config, not tool logic). Re-run; the
   next pass closes the gap. (Consent checkboxes + captchas stay manual — not bugs.)
6. **Advance the wizard:** the report's `next_step_hints` names the Next button. The
   human clicks it, then re-run step 4 on the new step. Repeat to the end; the human
   reviews and **submits**. Then log the application (`track_application`).

## Two-pass path (static forms: Greenhouse / Lever / generic)

Steps
1. Confirm the tailored package exists and an apply session is ready: either the
   proxy login session (`login_session.py` has been run) or an AdsPower profile.
2. **Extract:** `python tools/apply/form_extract_fields.py --url "<apply-url>" --output .tmp/form_map.json`
   Opens the apply-session window, scrapes the form. Read `.tmp/form_map.json` —
   confirm the auto-mapped identity/contact/file fields and read `needs_answer_questions`.
3. **Author answers:** write `.tmp/answers.json` — a cohesive answer per free-text
   question (drawing only on `master_profile.json`, the tailored CV/letter, and any
   `.tmp/*_scored.json` match context) plus any per-role `overrides` (e.g. this
   role's salary). Flag any field where `application_answers.json` is blank and ask
   The user. Never guess.
4. **Dry-run, then fill:**
   `python tools/apply/form_fill_fields.py --form-map .tmp/form_map.json --answers .tmp/answers.json --cv output/1_pending/<..>/CV.pdf --cover-letter output/1_pending/<..>/CoverLetter.pdf --screenshot .tmp/filled.png --hold 1800 --dry-run`
   `--hold` is NOT optional on the own/proxy drivers (see the driver note above):
   without it the filled window closes before the user can review and submit.
   Review the printed plan + the SKIPPED list; then re-run without `--dry-run` to
   fill the live window.
5. **Hand to the user:** the window stays open with everything filled. They checks each
   field, handles anything skipped (custom dropdowns, consent boxes, captchas), and
   submits. Optionally `track_application` /
   `python tools/tracker/sheets_set_status.py --link "<url>" --status Applied --applied <date>`.

## Hard rules
- **Website / portfolio field: GitHub for tech roles, cinque.studio for design roles
  only** (the user's rule, 2026-11-06). The stored `portfolio_url` is GitHub, so tech
  roles need nothing. For a design role (design engineer, creative technologist,
  architectural or visual design), set `overrides.portfolio_url` in `.tmp/answers.json`
  to the stored `design_portfolio_url`. cinque.studio is a client's jewellery shop: a
  software recruiter who clicks it sees no engineering and no explanation.
- The fill tool's action vocabulary is ONLY {fill, select_option, check,
  set_input_files, select_combobox}. The single click codepath, `select_combobox`,
  opens a custom dropdown, optionally **types the value** to drive a type-to-filter
  list, and clicks an element whose role is exactly `option` (re-checked immediately
  before the click) AND whose text is not submit-like (`_SUBMIT_LIKE_RE`, now on BOTH
  the two-pass and live paths) — never a button or submit control, and **never
  presses Enter** — so it still cannot advance pages or press Apply/Submit.
  Submission is always the user's.
- **Navigation tripwire (both paths):** every executor action captures `page.url`
  before it runs and asserts it unchanged after; any navigation aborts the fill with
  a loud message and leaves the window for inspection (a fill/select/check must never
  navigate). This is the universal version of the guard `select_yesno` already used.
- **PII hygiene:** the printed plan MASKS field values by default (pass `--show-values`
  to reveal). `--screenshot` PNGs still capture the full filled form (contact/EEO
  answers) to `.tmp/` — treat them as sensitive. The CDP debug port is bound to
  `127.0.0.1` (loopback, but unauthenticated — anything local can drive a live session).
- Never fabricate: blank source value → skip + report (`skipped_no_value`). Consent
  checkboxes are always left for the user.
- The only other click is the guarded **add-section** click (`--add-section`): it
  clicks an in-page "Add another …" control to reveal repeated entries (2nd
  Education / Work Experience). HARD SAFETY: the element's visible text must match
  an add-section pattern and must NOT match submit/apply/next/save/etc, and the URL
  is asserted unchanged after each click (raises if it navigated) — so it can never
  submit or advance. A `hint` must appear in the button text (no cross-section
  fallback).
- Always `--dry-run` first.

## Risks / drift notes
- **Multi-step forms (SuccessFactors, Workday, LinkedIn Easy Apply):** use the LIVE
  path — `form_autofill_live.py` fills the current step and reports the Next button
  (`next_step_hints`); the human clicks Next and the tool is re-run per step. The
  two-pass path only ever fills the first loaded page. Neither auto-advances.
- **SPA / stale selectors / open shadow DOM:** handled by the LIVE path only. It
  scans + fills in one attach against live handles tagged `data-jobapp-fid`
  (Playwright's engine pierces open shadow roots and we iterate frames), so the
  regenerated ids / iframe URLs that break the two-pass path never matter.
- **Repeatable sections (multiple Education / Work Experience entries):** handled
  via `--add-section HINT=N` (repeatable) on BOTH tools. Before extracting/filling,
  the tool clicks the "Add another <HINT>" control N times to reveal the extra
  entries (so `#school--1`, `#degree--1`, … exist), then fills each — author the
  per-entry values in `answers.json` `free_text` keyed by the indexed selector
  (`#school--1`, etc.). The SAME `--add-section` must be passed to extract (to
  capture the fields) and to fill (to recreate them, since fill reloads the page).
  Use `--list-add-buttons` first to see the exact control text and pick a hint; the
  hint must be a substring of the button text (e.g. `another=1` matches "Add
  another"). A hint that matches nothing clicks 0 (no wrong-section fallback) — e.g.
  Greenhouse takes work history from the uploaded CV and has NO work-experience
  section, so a `work=N` hint correctly does nothing there. When the real value
  isn't in the picker's list, use the closest honest option (e.g. School "Other" for
  an institution Greenhouse doesn't list) — NEVER substitute a different real school.
- **iframes (Greenhouse/Lever embeds):** handled — each field is tagged with its
  frame and the fill tool resolves the right frame.
- **Custom (non-native) dropdowns (react-select / Greenhouse "combobox"):** now
  handled. `form_extract_fields.py` detects them (an `<input role="combobox">`, or
  an aria listbox popup with list autocomplete) and opens each one once to capture
  its live option labels; the fill tool drives them with `select_combobox` (open →
  click the matching `role="option"`). A value with no matching option is skipped
  `no_option_match`, never guessed. `select_option` still drives native `<select>`.
  Unique dropdown *questions* with no canonical key (e.g. "pick the best
  capability") are answered like free-text: put the chosen option label in
  `answers.json` `free_text` keyed by the field selector.
- **Autocomplete / type-to-filter dropdowns** (options render or fully render
  only after typing — e.g. a university/School picker, or a free-typed City field):
  now handled. Every custom combobox is flagged `async_combobox` at extract time;
  the executor first matches the statically-rendered list (full-list comboboxes
  like country/degree resolve with no typing), and if nothing matches it **types
  the value** into the input to populate the live/virtualised list, waits, then
  clicks the match. The planner therefore no longer skips an async combobox whose
  value is past the on-open window (e.g. "Royal College of Art" past the first ~100
  alphabetical entries) — it passes the value through for the executor to resolve.
  Caveat — **ambiguity**: typing "London" may surface "London, Ontario" before
  "London, UK"; supply a disambiguated value in `answers.json` (e.g.
  `"London, United Kingdom"`) so the substring match picks the right option. If the
  type-to-filter still finds no option, it falls back to the old behaviour
  (`no_option_match`, manual) — never worse, never a wrong guess. `select_option`
  only drives native `<select>`.
- **Substring pattern collisions (mapping bug class):** a canonical pattern can match
  a substring of an unrelated label. Live example (Rightmove Greenhouse, 2026-07-01):
  `referral_source: ['referr']` matched "P**referr**ed First Name", so the "how did
  you hear" value filled the Preferred Name box. Fixed by anchoring (`\breferr`) and
  adding a dedicated `preferred_name` key (config `form_field_map.yaml` +
  `flatten_answers` resolves `identity.preferred_name`). Lesson: when a filled field
  shows a plausible-but-wrong value, suspect a substring pattern hit — always eyeball
  the screenshot, don't trust the "N/N filled" count alone.
- **Closed shadow DOM:** OPEN shadow roots are pierced by the live path; genuinely
  CLOSED roots are still invisible — list the host in the adapter's `shadow_hosts`
  (documented) and fill those fields manually.
- **File uploads:** uses the hidden `<input type=file>` (no click). Dropzone-only
  widgets are reported `no_file` for manual drag-drop. (2026-07-10: Workable's
  resume box is a dropzone; even after mapping its hidden input to `cv_upload` the
  upload did not register in the UI and needed a manual attach. Treat the Workable
  resume field as a manual step.)
- **Captchas:** never solved; the user handles them in the open window.
- **Anti-spam / bot scoring (BOTH paths — Ashby/Workday reCAPTCHA v3 learned
  2026-07-04; Workable/Cloudflare Turnstile learned 2026-07-10):** these portals
  score the whole session's behaviour. A burst of instant programmatic `.fill()`s
  reads as a bot and the submission is "flagged as possible spam" (or Cloudflare
  verification fails) even though the human clicks Submit. Mitigation: BOTH
  `form_autofill_live.py` AND the two-pass `form_fill_fields.py` now type text
  CHARACTER BY CHARACTER with randomised delays BY DEFAULT (`_human_fill`); `--fast`
  reverts to instant fill only for forms with no bot protection. (2026-07-10: the
  two-pass tool was still instant-filling and tripped Cloudflare on a Workable form;
  The user finished it manually in a human session and it passed. Now fixed so the
  two-pass path human-types too.) **ROOT-CAUSE FIX (2026-07-20): the apply flow now
  runs on the `own` driver — real Chrome on the user's OWN home IP, NO proxy — by
  default.** reCAPTCHA v3 explicitly flags the residential PROXY itself ("Using a VPN
  or proxy" is the first reason it lists), so the OLD proxy-driver apply flow got the
  SUBMISSION "flagged as possible spam" even with perfect human-typing — the prior
  workaround was for the human to submit from their own network. Now that the whole
  fill+submit happens on the home IP in a real Chrome, that flag reason is gone at the
  source: the user submits directly in the same window. Fill still human-types by
  default (behavioural score) and the human still clicks Submit (invariant #1), which
  further raises the score. Scraping is unchanged (still on the proxy; the two flows
  now use different networks simultaneously). If a portal STILL flags on the own IP
  (rare — usually a low behavioural score, not the IP): reload for a fresh reCAPTCHA
  session, re-fill, add genuine interaction (click a field, scroll) before submitting;
  if it still flags, fall back to manual fill — the mapping is proven, the block is the
  ATS's anti-automation, not our data. The legacy proxy path is still available via
  `apply_session.py --proxy` / `JOBAPP_APPLY_DRIVER=proxy`.
- **`--fast` is now BLOCKED on bot-scoring portals (learned the hard way 2026-07-30).**
  `--fast` swaps per-character typing for one instant `.fill()`. On Workable
  that got the session flagged by Cloudflare Turnstile and the user had to redo the
  application by hand. Adapters that score behaviour now carry `bot_protection: true`
  (workable, ashby, workday, smartrecruiters, teamtailor) and `form_autofill_live.py`
  IGNORES `--fast` for them, printing a loud override notice. Only use `--fast` on a
  portal with no bot protection. If asked to "just paste it in", the honest answer for
  these portals is that humanised typing costs a minute and protects the submission.
- **Do NOT re-fill the same form repeatedly.** Every pass re-mutates every field, and
  repeated programmatic rewriting of one form in a single session is itself a bot
  signal, independent of typing speed. One form was filled FOUR times (initial,
  radio retry, a factual correction, a final paste) before it was flagged. Get the
  answers right in `answers.json` BEFORE the first fill: dry-run, read the plan, read
  the questions off a screenshot if labels are truncated, and only then execute. If a
  correction is unavoidable, prefer editing that one field by hand in the open window.
  Also note a filled textarea's LABEL absorbs its content, so its `free_text` key stops
  matching on a second pass — another reason one clean pass beats four.
- **Platforms:** two-pass path tuned for Greenhouse / Lever / generic. LIVE path
  handles SAP SuccessFactors (EY/Dentons) and other SPA/shadow-DOM portals via
  `config/site_adapters.yaml` — add a new portal by adding an adapter block (match
  markers + combobox selectors + field_overrides), no new code.

## Status
Built (two-pass v1 + custom-dropdown + type-to-filter + repeatable sections; LIVE
attach-and-fill path for SPA/SuccessFactors). LIVE path unit-tested in
`tests/apply/test_autofill_live.py` (8 passing) incl. a headless fixture proving the
scanner pierces an OPEN shadow root + a nested iframe and fills via `data-jobapp-fid`
— plus adapter detection, `field_overrides` precedence, and never-submit safety.
Two-pass pure cores unit-tested in `tests/apply/test_form_mapping.py` (25
passing) against Greenhouse/Lever/generic fixtures incl. combobox detection, the
`select_combobox` plan path, the `async_combobox` flag + value-passthrough for
type-to-filter fields, and the `--add-section` spec parser; extract→dry-run-fill
verified offline end to end.

First live run exercised against a real Greenhouse posting (Materiom AI Engineer,
2026-06-22): text/email/phone/file-upload/free-text fills succeeded; the custom
Yes/No + select-style dropdowns (right-to-work, sponsorship, country, degree,
"how did you hear", and a unique multiple-choice question) were missed by v1 and
drove the dropdown enhancement. Post-enhancement, a live re-fill against
the same Materiom form exercised the executor end to end: all 6 custom dropdowns
filled with 0 failures, and their committed values were read back from the live
DOM (`.select__single-value` / `.select__multi-value`) — country, degree, the
unique multiple-choice question, right-to-work=Yes, sponsorship=No, and the
multi-select "how did you hear"=Other all stuck. `select_combobox` is now
verified live (single- and multi-select react-select).

A second live re-fill (Materiom AI Engineer, 2026-06-23) then exposed the
remaining gap: the City field (`#candidate-location`, 0 options on open) failed at
execution and the School field (`#school--0`, only the first ~100 alphabetical
options captured) failed at planning — both because the extractor/executor read or
matched options without typing first. Fixed by the type-to-filter enhancement
above (`async_combobox` flag + executor stage-2 typing).

**Verified live (2026-06-23, post-fix re-fill):** 15/16 fields filled. City
("London") and Degree now stick via the type-to-filter path — the mechanism is
confirmed against react-select's async list. School ("Royal College of Art") still
came back `no_option_match`, but `probe_combobox.py` proved this is a **data gap,
not a tool fault**: Greenhouse's school dictionary does not contain "Royal College
of Art" at all (typing "Royal" returns only KTH and Royal Holloway; "College of
Art" returns only US art colleges). The executor correctly refused to guess a wrong
school — School stays manual for this form. Known refinement: the executor types
the *full* answer string, so a school that IS present but whose stored label
differs from the typed value (e.g. an abbreviation) could over-filter to zero; a
progressive-prefix retry is a possible future tweak (deferred — risks matching the
wrong institution).

A third live pass (Materiom AI Engineer, 2026-06-23) added the multi-entry
Education capability: `--add-section another=1` clicked "Add another" once to create
a 2nd education row, and the tool filled BOTH entries — School "Other" + Master's
Degree (RCA, which Greenhouse's school picker doesn't list) and University of Bath +
Bachelor's Degree — plus the previously-blank mission free-text. Result: 19/19
fields filled, 0 failed. `--list-add-buttons` confirmed the form has a single "Add
another" control (Education only; no Work Experience section — Greenhouse takes work
history from the CV). The guarded add-section click is verified live. No submission
occurs in any path — the tool has no submit codepath.
