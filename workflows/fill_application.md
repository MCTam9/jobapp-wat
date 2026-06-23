# Workflow: fill_application

## Objective
For a chosen job, fill out the employer's online application form: enter all of
Vincent's personal info, upload the tailored CV + cover-letter PDFs, and write
cohesive answers to any free-text questions so they complement the CV/letter.
**Fill and upload only — NEVER submit** (README invariant #1). The form is left
on screen for Vincent to verify and submit himself. **No fabrication**
(invariant #2): a field with no real value is skipped and reported, never invented.

## When to use
- "Fill out the application for <job>", after `tailor_application` has produced
  `output/<Company>_<Role>/CV.pdf` + `CoverLetter.pdf`.

## Do NOT use for
- Submitting an application (always manual).
- Multi-page wizards in one shot — v1 fills only the currently-loaded page; the
  user clicks Next/Continue and the workflow is re-run per page (see Risks).

## The WAT split
| Step | Who | Why |
|---|---|---|
| Scrape the form into a field map | **Tool** `form_extract_fields.py` | Deterministic DOM extraction |
| Write the free-text answers + pick dropdown-question choices (voice, framing, no fabrication) | **Agent** | Judgment — same as cover-letter prose |
| Fill fields, select dropdowns, upload files | **Tool** `form_fill_fields.py` | Deterministic; structurally cannot submit |
| Verify everything + click Submit | **Vincent** | Human gate |

## Tools
| Tool | Role | Status |
|---|---|---|
| `tools/apply/form_extract_fields.py` | Pass 1 — application URL → form-map JSON | Built |
| `tools/apply/form_fill_fields.py` | Pass 2 — fill from form map + answers; `--dry-run` | Built |
| `tools/apply/probe_combobox.py` | Diagnostic — dump what a combobox renders for a typed query (debug `no_option_match`); read-only, selects nothing | Built |
| `form_extract_fields.py --list-add-buttons` | Diagnostic — list every "Add another …" control text on the page (to pick `--add-section` hints); read-only | Built |

## Inputs
| Input | Source |
|---|---|
| Application URL | the job's apply link (tracker `link` / JD) |
| Field-map patterns | `config/form_field_map.yaml` |
| Recurring discrete answers | `profile/application_answers.json` (address, links, salary, sponsorship, EEO defaults) |
| Identity fallback | `profile/master_profile.json` (name, email, phone) |
| Free-text answers | **agent-authored** per application (`.tmp/answers.json`) |
| Tailored PDFs | `output/<Company>_<Role>/CV.pdf`, `CoverLetter.pdf` |

## Data contracts
- Form map: `tools/_schemas/form_map.json` (Pass-1 output).
- Answers: `tools/_schemas/answers.json` — `{ url, free_text: {selector: text},
  overrides: {canonical_key: value} }`. Value resolution in the fill tool:
  `overrides` > `application_answers.json` > `master_profile.json`.

## Steps
1. Confirm the tailored package exists and `ADSPOWER_JOBAPP_PROFILE_ID` is set
   (the visible window is required so Vincent can verify + submit).
2. **Extract:** `python tools/apply/form_extract_fields.py --url "<apply-url>" --output .tmp/form_map.json`
   Opens the AdsPower window, scrapes the form. Read `.tmp/form_map.json` — confirm
   the auto-mapped identity/contact/file fields and read `needs_answer_questions`.
3. **Author answers:** write `.tmp/answers.json` — a cohesive answer per free-text
   question (drawing only on `master_profile.json`, the tailored CV/letter, and any
   `.tmp/*_scored.json` match context) plus any per-role `overrides` (e.g. this
   role's salary). Flag any field where `application_answers.json` is blank and ask
   Vincent rather than guessing.
4. **Dry-run, then fill:**
   `python tools/apply/form_fill_fields.py --form-map .tmp/form_map.json --answers .tmp/answers.json --cv output/<..>/CV.pdf --cover-letter output/<..>/CoverLetter.pdf --screenshot .tmp/filled.png --dry-run`
   Review the printed plan + the SKIPPED list; then re-run without `--dry-run` to
   fill the live window.
5. **Hand to Vincent:** the window stays open with everything filled. He checks each
   field, handles anything skipped (custom dropdowns, consent boxes, captchas), and
   submits. Optionally `track_application` /
   `python tools/tracker/sheets_set_status.py --link "<url>" --status Applied --applied <date>`.

## Hard rules
- The fill tool's action vocabulary is ONLY {fill, select_option, check,
  set_input_files, select_combobox}. The single click codepath, `select_combobox`,
  opens a custom dropdown, optionally **types the value** to drive a type-to-filter
  list, and clicks an element whose role is exactly `option` (re-checked immediately
  before the click) — never a button or submit control, and **never presses Enter**
  — so it still cannot advance pages or press Apply/Submit. Submission is always
  Vincent's.
- Never fabricate: blank source value → skip + report (`skipped_no_value`). Consent
  checkboxes are always left for Vincent.
- The only other click is the guarded **add-section** click (`--add-section`): it
  clicks an in-page "Add another …" control to reveal repeated entries (2nd
  Education / Work Experience). HARD SAFETY: the element's visible text must match
  an add-section pattern and must NOT match submit/apply/next/save/etc, and the URL
  is asserted unchanged after each click (raises if it navigated) — so it can never
  submit or advance. A `hint` must appear in the button text (no cross-section
  fallback).
- Always `--dry-run` first.

## Risks / drift notes
- **Multi-step forms (Workday, LinkedIn Easy Apply):** v1 fills only the loaded
  page and never advances. Re-run extract + fill per page. Auto-advancing is a
  deliberate future enhancement.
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
- **Closed shadow DOM:** still reported unmapped, filled manually.
- **File uploads:** uses the hidden `<input type=file>` (no click). Dropzone-only
  widgets are reported `no_file` for manual drag-drop.
- **Captchas:** never solved; Vincent handles them in the open window.
- **Platforms tuned for v1:** Greenhouse / Lever / generic. SmartRecruiters,
  LinkedIn Easy Apply, Workday are fast-follows (add patterns to
  `config/form_field_map.yaml` + an `ats_overrides` block).

## Status
Built (v1 + custom-dropdown support + type-to-filter autocomplete + repeatable
sections). Pure cores unit-tested in `tests/apply/test_form_mapping.py` (25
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
