"""Pass 2 of auto-apply: fill an application form from a form map + answers.

Consumes the Pass-1 form map, the agent-authored answers JSON, the recurring
answers store (profile/application_answers.json — including its `screening` block
of once-decided screening-question answers) and master profile, plus the
tailored CV / cover-letter PDFs. Resolves a value for each field and FILLS it —
text typed CHARACTER BY CHARACTER (human-like, to pass Cloudflare/reCAPTCHA bot
scoring; `--fast` for instant fill on unprotected forms), dropdowns via
select_option, single radios via check, files via set_input_files, then
screenshots and STOPS.

NEVER SUBMITS. The action vocabulary is exactly {fill, select_option, check,
set_input_files, select_combobox}. The only click codepath, select_combobox, opens
a custom dropdown and clicks an element whose role is exactly "option" (re-checked
immediately before the click) — never a button or submit control — so the tool
still cannot advance pages or press Apply/Submit. The user reviews the filled,
still-open window and submits manually (README invariant #1). Blank source value →
the field is skipped and reported, never fabricated (invariant #2).

Run --dry-run first to review the plan; it touches nothing.

Usage:
    python tools/apply/form_fill_fields.py --form-map .tmp/form_map.json \
        --answers .tmp/answers.json \
        --cv output/1_pending/<Co>_<Role>/CV.pdf --cover-letter output/1_pending/<Co>_<Role>/CoverLetter.pdf \
        --screenshot .tmp/filled.png --dry-run

Env: ADSPOWER_JOBAPP_PROFILE_ID (+ ADSPOWER_API_KEY) — required for the live
visible window (a headless fill would defeat "you verify and submit").
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _browser import (_SUBMIT_LIKE_RE, _select_driver, click_add_section,  # noqa: E402
                      dismiss_cookies, open_apply_browser, polite_delay, settle,
                      use_apply_driver)
from _cli import mask_value  # noqa: E402
from apply.form_extract_fields import _parse_add_sections  # noqa: E402


class NavigationError(RuntimeError):
    """Raised when the page URL changes during a fill action — a fill/select/check
    must NEVER navigate or submit, so a URL change means the tool tripped a submit
    or a link. The executor aborts the fill (does not continue typing into a page
    that has moved on)."""


def _guard_no_nav(page, before_url: str, action: str) -> None:
    """Assert the page did not navigate as a side effect of `action`. This is the
    universal 'did this submit/navigate?' tripwire — the same guard select_yesno.py
    applies to Yes/No clicks, now around every executor action."""
    if page.url != before_url:
        raise NavigationError(
            f"page navigated after {action!r} ({before_url} -> {page.url}); "
            "aborting fill — a fill/select/check must never navigate or submit.")

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_DEFAULT_APP_ANSWERS = _REPO_ROOT / "profile" / "application_answers.json"
_DEFAULT_MASTER = _REPO_ROOT / "profile" / "master_profile.json"
_DEFAULT_FIELD_MAP = _REPO_ROOT / "config" / "form_field_map.yaml"

# The ONLY actions the executor will perform. Anything else aborts the run.
# select_combobox opens a custom dropdown and clicks a matching role="option" item
# (and nothing else) — it has no button/submit codepath, so the never-submit
# invariant holds.
ALLOWED_ACTIONS = {"fill", "select_option", "check", "set_input_files", "select_combobox",
                   "check_radio"}


# --------------------------------------------------------------------------- #
# Pure helpers (offline-testable)
# --------------------------------------------------------------------------- #
# Declarative canonical_key <- dotted-path map. Roots: `master` (master_profile.json)
# and `app` (application_answers.json). ORDER IS PRECEDENCE: a later non-empty value
# overrides an earlier one (so master fallbacks come first, app values override).
# Adding a new field is now a one-line entry here, OR an `answer_paths:` entry in
# config/form_field_map.yaml (loaded below) — no edit to the function body.
_ANSWER_PATHS: list[tuple[str, str]] = [
    ("full_name", "master.name"),
    ("email", "master.contact.email"),
    ("phone", "master.contact.phone"),
    ("first_name", "app.identity.first_name"),
    ("last_name", "app.identity.last_name"),
    ("full_name", "app.identity.full_name"),
    # legal_name is deliberately distinct from full_name (legal docs omit "the user");
    # full_name is the fallback, legal_name overrides it when present.
    ("legal_name", "app.identity.full_name"),
    ("legal_name", "app.identity.legal_name"),
    ("preferred_name", "app.identity.preferred_name"),
    ("email", "app.contact.email"),
    ("phone", "app.contact.phone"),
    ("address_line1", "app.address.line1"),
    ("city", "app.address.city"),
    ("postcode", "app.address.postcode"),
    ("country", "app.address.country"),
    ("linkedin_url", "app.links.linkedin_url"),
    ("portfolio_url", "app.links.portfolio_url"),
    ("github_url", "app.links.github_url"),
    ("requires_sponsorship", "app.work_logistics.requires_sponsorship"),
    ("work_authorisation", "app.work_logistics.work_authorisation_text"),
    ("notice_period", "app.work_logistics.notice_period"),
    ("salary_expectation", "app.work_logistics.salary_expectation"),
    ("available_start_date", "app.work_logistics.available_start_date"),
    ("willing_to_relocate", "app.work_logistics.willing_to_relocate"),
    ("referral_source", "app.referral.how_did_you_hear"),
    ("how_did_you_hear", "app.referral.how_did_you_hear"),
    ("gender", "app.eeo_defaults.gender"),
    ("ethnicity", "app.eeo_defaults.ethnicity"),
    ("disability_status", "app.eeo_defaults.disability_status"),
    ("veteran_status", "app.eeo_defaults.veteran_status"),
]


def _dig(root: dict, dotted: str):
    """Resolve a dotted path into a nested dict; '' if any hop is missing."""
    cur = root
    for part in dotted.split("."):
        if not isinstance(cur, dict):
            return ""
        cur = cur.get(part)
        if cur is None:
            return ""
    return cur if isinstance(cur, str) else ("" if cur is None else str(cur))


def _extra_answer_paths(map_path: Path) -> list[tuple[str, str]]:
    """Optional `answer_paths:` extension from config/form_field_map.yaml — a list of
    `{key: <canonical_key>, path: <root.dotted.path>}` (or `{<key>: <path>}`) so a new
    field can be wired in pure config. Best-effort: missing file/section -> []."""
    try:
        import yaml
        data = yaml.safe_load(map_path.read_text(encoding="utf-8")) or {}
    except Exception:
        return []
    out: list[tuple[str, str]] = []
    for row in (data.get("answer_paths") or []):
        if isinstance(row, dict) and "key" in row and "path" in row:
            out.append((str(row["key"]), str(row["path"])))
        elif isinstance(row, dict):
            for k, v in row.items():
                out.append((str(k), str(v)))
    return out


def flatten_answers(app: dict, master: dict, *, map_path: Path | None = None) -> dict:
    """Flatten the nested stores into canonical_key -> value, driven by the
    declarative `_ANSWER_PATHS` table (plus any `answer_paths:` config extension).
    Only non-empty values are set, so a blank in application_answers.json never
    overrides a master fallback (and is later skipped, never fabricated)."""
    roots = {"app": app or {}, "master": master or {}}
    paths = _ANSWER_PATHS + _extra_answer_paths(map_path or _DEFAULT_FIELD_MAP)
    vals: dict[str, str] = {}
    for key, dotted in paths:
        root_name, _, rest = dotted.partition(".")
        v = _dig(roots.get(root_name, {}), rest)
        if v:
            vals[key] = v
    return vals


def _norm_label(s: str) -> str:
    """Normalise a question label for screening-bank matching. Forms render the same
    question with a trailing required-marker asterisk, stray whitespace or a colon,
    so exact string equality misses far too often to be useful."""
    s = (s or "").replace("*", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s.rstrip(" :?").lower()


def screening_answers(app: dict) -> dict:
    """Flatten the persistent `screening` block of application_answers.json into
    normalised-label -> answer text.

    WHY THIS EXISTS (2026-08-06). Recurring screening questions ("Which best describes
    your experience building backend systems in production?") carry no canonical_key,
    so they could only ever live in the per-run answers file, which is thrown away.
    That meant re-deriving the same judgement from the master profile on every form,
    and a judgement remade repeatedly is a judgement that drifts. Deciding it once and
    storing the evidence alongside makes it auditable instead.

    Each entry is a bare string or {answer, evidence}. `evidence` is documentation for
    the human and the agent; it is NEVER sent to a form. A blank answer is omitted, so
    an undecided question is skipped and reported rather than fabricated (invariant #2).
    Stored answers must be the substantive option TEXT, not a letter: match_option does
    substring matching, so a bare "A" would match almost any option.
    """
    out: dict[str, str] = {}
    for label, entry in (app.get("screening") or {}).items():
        if label.startswith("_"):      # `_notes` and friends are documentation, not answers
            continue
        ans = entry.get("answer", "") if isinstance(entry, dict) else entry
        if isinstance(ans, str) and ans.strip():
            out[_norm_label(label)] = ans.strip()
    return out


def match_option(value: str, options: list[str]) -> str | None:
    """Closest option to a desired value: exact (case-insensitive) then contains."""
    v = (value or "").strip().lower()
    if not v:
        return None
    for o in options:
        if v == o.strip().lower():
            return o
    # Every ATS words "prefer not to say" differently ("Decline To Self Identify",
    # "I don't wish to answer"), so the stored EEO default matched nothing and two
    # Greenhouse demographic questions were left blank. Match on meaning, and do it
    # BEFORE the substring step: "prefer NOt to say" contains "no", so the substring
    # match would otherwise answer a decline with the option "No".
    if _DECLINE.search(v):
        return next((o for o in options if _DECLINE.search(o.lower())), None)
    for o in options:
        ol = o.strip().lower()
        if ol and (v in ol or ol in v):
            return o
    return None


_DECLINE = re.compile(r"prefer not|decline|don.?t wish|do not wish|rather not|not to (say|disclose|answer)")


def resolve_fills(form_map: dict, answers: dict, app_answers: dict, master: dict,
                  cv_path: str | None, cover_letter_path: str | None) -> dict:
    """Pure: build the fill plan from the inputs without touching a browser.
    Returns {actions: [...], skipped: [...]}. Only ever emits ALLOWED_ACTIONS."""
    free_text = answers.get("free_text", {}) or {}
    # Persistent screening bank, consulted only AFTER the per-run answers file, so a
    # role-specific answer I author today always beats the stored default.
    screening = screening_answers(app_answers or {})
    overrides = answers.get("overrides", {}) or {}
    vals = flatten_answers(app_answers, master)
    for k, v in overrides.items():
        if v:
            vals[k] = v

    file_for = {"cv_upload": cv_path, "cover_letter_upload": cover_letter_path}
    actions: list[dict] = []
    skipped: list[dict] = []

    def skip(f, reason):
        skipped.append({"selector": f.get("selector", ""),
                        "label": f.get("label", ""), "reason": reason})

    for f in form_map.get("fields", []):
        sel, ftype, key = f.get("selector", ""), f.get("type"), f.get("canonical_key")
        # Answer keyed by selector OR by field label — so an answers file authored for
        # the live path (label-keyed) also resolves here, and vice-versa (no footgun).
        ft_ans = (free_text.get(sel, "") or free_text.get(f.get("label", ""), "")
                  or screening.get(_norm_label(f.get("label", "")), ""))

        # Agent-authored answer for THIS field, by selector. Covers free-text
        # textareas AND unique dropdown questions (e.g. "pick the best capability"),
        # which carry no canonical key. Routed to the right action by field type.
        if f.get("needs_answer") or (ft_ans and not key):
            if not sel:
                skip(f, "no_selector")
            elif ft_ans:
                act, reason = _value_action(f, sel, ftype, ft_ans, "answers.free_text")
                actions.append(act) if act else skip(f, reason)
            else:
                skip(f, "no_answer")
            continue

        if not key:
            skip(f, "unmapped")
            continue
        if not sel:
            skip(f, "no_selector")
            continue

        if ftype == "file":
            path = file_for.get(key)
            if path and Path(path).exists():
                actions.append({"selector": sel, "frame": f.get("frame", "main"),
                                "action": "set_input_files", "path": str(path),
                                "source": key, "label": f.get("label", "")})
            else:
                skip(f, "no_file")
            continue

        if ftype == "checkbox":
            # Consent/agreement boxes are left for the user to tick deliberately.
            skip(f, "checkbox_manual")
            continue

        value = vals.get(key, "")
        if not value:
            skip(f, "no_value")
            continue
        act, reason = _value_action(f, sel, ftype, value, key)
        actions.append(act) if act else skip(f, reason)

    return {"actions": actions, "skipped": skipped}


def _value_action(f, sel, ftype, value, source):
    """Route a resolved value to the type-appropriate fill action. Returns
    (action|None, skip_reason|None). Dropdowns require an option match (never
    guess a wrong choice); for a combobox with no options captured the raw value
    is passed through for the executor to match live."""
    base = {"selector": sel, "frame": f.get("frame", "main"),
            "source": source, "label": f.get("label", "")}
    if ftype in ("text", "email", "tel", "textarea"):
        return {**base, "action": "fill", "value": value}, None
    if ftype == "combobox":
        opts = f.get("options", [])
        opt = match_option(value, opts) if opts else value
        if opt:
            return {**base, "action": "select_combobox", "value": opt}, None
        # No match among the captured options. For a type-to-filter combobox the
        # captured list is partial (empty/virtualised), so defer to the executor:
        # it types the value to populate the live list, then clicks the match.
        if f.get("async_combobox"):
            return {**base, "action": "select_combobox", "value": value}, None
        return None, "no_option_match"
    if ftype == "select":
        opt = match_option(value, f.get("options", []))
        return ({**base, "action": "select_option", "value": opt}, None) if opt \
            else (None, "no_option_match")
    if ftype == "radio":
        opt = match_option(value, f.get("options", []))
        name = f.get("name", "")
        if opt and name:
            return {**base, "selector": f'input[name="{name}"][value="{opt}"]',
                    "action": "check"}, None
        return None, "no_option_match"
    return None, "unsupported_type"


def assert_safe(plan: dict) -> None:
    """Belt-and-braces: refuse to run a plan containing any non-allowed action."""
    bad = [a for a in plan["actions"] if a.get("action") not in ALLOWED_ACTIONS]
    if bad:
        raise SystemExit(f"ABORT: plan contains disallowed action(s): {bad}")


# --------------------------------------------------------------------------- #
# Execution (deterministic, AdsPower visible window)
# --------------------------------------------------------------------------- #
def _frame_for(page, label):
    if label == "main":
        return page.main_frame
    for fr in page.frames:
        if fr.url == label or fr.name == label:
            return fr
    return page.main_frame


def _match_option(frame, value: str):
    """Locator for a rendered option matching `value`: exact (case-insensitive)
    text first, then substring. Returns the locator (may have .count() == 0)."""
    option = frame.get_by_role("option", name=value, exact=True)
    if option.count() == 0:
        option = frame.locator('[role="option"]').filter(has_text=value)
    return option


def _select_combobox(frame, selector: str, value: str) -> None:
    """Open a custom (react-select style) dropdown and click the option whose text
    matches `value`. HARD SAFETY: this only ever clicks the combobox input (to
    open), TYPES the value into it, and clicks an element whose role is exactly
    "option" — never a button, and never Enter — so it cannot advance pages or
    submit. Raises if no matching option is found.

    The open-target must itself be a role=combobox input; the click-target is
    re-checked to be role=option immediately before clicking. Neither can be a
    submit/apply control.

    Two-stage match: (1) open and match the statically-rendered list (handles
    full-list comboboxes like country/degree without typing); (2) if nothing
    matches, TYPE the value to drive a type-to-filter / async list (City, School,
    or any virtualised list whose value is past the on-open window), wait for
    options to render, then match again."""
    combo = frame.locator(selector).first
    if (combo.get_attribute("role", timeout=4_000) or "").lower() != "combobox":
        raise RuntimeError(f"refusing to open non-combobox element: {selector}")
    combo.click(timeout=8_000)               # open the listbox
    frame.wait_for_timeout(350)
    option = _match_option(frame, value)     # stage 1: static list
    if option.count() == 0:                  # stage 2: type-to-filter fallback
        try:
            combo.fill("", timeout=4_000)    # clear any pre-filled text
        except Exception:
            pass
        combo.press_sequentially(value, delay=40, timeout=8_000)  # keystrokes, never Enter
        try:
            frame.wait_for_selector('[role="option"]', timeout=4_000)
        except Exception:
            pass
        frame.wait_for_timeout(400)          # let async results settle
        option = _match_option(frame, value)
    if option.count() == 0:
        combo.press("Escape")
        raise RuntimeError(f"no option matching {value!r} in dropdown {selector}")
    target = option.first
    if (target.get_attribute("role", timeout=4_000) or "") != "option":
        combo.press("Escape")
        raise RuntimeError("refusing to click a non-option element")
    # Parity with the live path: refuse an option whose text is submit-like, so a
    # "Continue"/"Submit" element mis-marked role=option can never be clicked.
    try:
        otext = (target.inner_text(timeout=2_000) or "").strip()
    except Exception:
        otext = ""
    if _SUBMIT_LIKE_RE.search(otext):
        combo.press("Escape")
        raise RuntimeError(f"refusing to click submit-like option {otext!r}")
    target.click(timeout=8_000)


def _human_fill(page, loc, value: str) -> None:
    """Type a text field the way a person would: scroll in, hover, click to focus,
    clear, then enter it CHARACTER BY CHARACTER with randomised delays. This emits
    real focus/key/input events and behavioural entropy, which is what Cloudflare
    Turnstile and reCAPTCHA v3 score on. A plain `.fill()` sets the whole value in
    one synthetic event and reads as a bot, tripping the challenge even though the
    human clicks Submit (learned on a Workable/Cloudflare form, 2026-07-10). Mirrors
    `form_autofill_live._human_fill`. `--fast` reverts to instant fill for forms
    with no bot protection."""
    try:
        loc.scroll_into_view_if_needed(timeout=5_000)
    except Exception:
        pass
    try:
        loc.hover(timeout=3_000)
        page.wait_for_timeout(int(random.uniform(80, 220)))
    except Exception:
        pass
    loc.click(timeout=8_000)
    try:
        loc.fill("", timeout=3_000)          # clear any prior value
    except Exception:
        pass
    for ch in value:                          # real keystrokes, never Enter
        loc.press_sequentially(ch, delay=random.uniform(35, 120), timeout=8_000)
        if random.random() < 0.06:            # occasional longer "thinking" pause
            page.wait_for_timeout(int(random.uniform(120, 350)))
    page.wait_for_timeout(int(random.uniform(120, 300)))


def execute_plan(plan: dict, *, url: str, profile_id: str | None,
                 screenshot: Path | None,
                 add_sections: list[tuple[str, int]] | None = None,
                 hold_s: float = 0, humanize: bool = True) -> dict:
    """Fill the live form per the plan. The only clicks are select_combobox option
    clicks and (optionally) guarded 'Add another <hint>' section clicks — never a
    submit/next control.

    On the proxy driver the browser is launched by us and closes when this returns,
    so pass `hold_s` to keep the window open that long for the user to review and
    submit (AdsPower keeps its own window open, so hold_s is only needed for proxy).
    Nothing is ever auto-submitted regardless of hold."""
    assert_safe(plan)
    done, failed = 0, []
    with open_apply_browser(profile_id=profile_id) as page:
        page.goto(url, wait_until="load", timeout=60_000)
        settle(page)
        if dismiss_cookies(page):
            settle(page)
        # Recreate repeated entries (e.g. 2nd Education / Work Experience) so their
        # fields exist before we fill them — guarded: never a submit/next control.
        for hint, times in (add_sections or []):
            made = click_add_section(page, hint, times=times)
            print(f"  add-section {hint!r}: clicked {made}/{times}", flush=True)
        if add_sections:
            page.wait_for_timeout(500)
        for a in plan["actions"]:
            before_url = page.url
            try:
                loc = _frame_for(page, a.get("frame", "main")).locator(a["selector"]).first
                if a["action"] == "fill":
                    if humanize:
                        _human_fill(page, loc, a["value"])
                    else:
                        loc.fill(a["value"], timeout=8_000)
                elif a["action"] == "select_option":
                    loc.select_option(label=a["value"], timeout=8_000)
                elif a["action"] == "check":
                    loc.check(timeout=8_000)
                elif a["action"] == "set_input_files":
                    loc.set_input_files(a["path"], timeout=8_000)
                elif a["action"] == "select_combobox":
                    _select_combobox(_frame_for(page, a.get("frame", "main")),
                                     a["selector"], a["value"])
                _guard_no_nav(page, before_url, a["action"])   # submit/navigation tripwire
                done += 1
                print(f"  ✓ {a['action']:16} {a.get('source', a['selector'])[:40]}", flush=True)
                polite_delay(0.3, 0.9)
            except NavigationError as e:
                failed.append({"selector": a.get("selector", ""), "error": str(e)})
                print(f"\n  ✗ ABORT — {e}\n  Stopping fill; the window is left as-is for "
                      "you to inspect. Nothing was auto-submitted by this tool.", flush=True)
                break
            except Exception as e:
                failed.append({"selector": a["selector"], "error": str(e).splitlines()[0]})
                print(f"  ✗ {a['action']:16} {a['selector'][:40]} — {str(e).splitlines()[0]}", flush=True)
        if screenshot:
            try:
                page.screenshot(path=str(screenshot), full_page=True)
            except Exception:
                pass
        if hold_s and hold_s > 0:
            print(f"\n  Window held open for ~{int(hold_s)}s — review and SUBMIT it "
                  "yourself. Nothing is auto-submitted; it closes when the timer ends.",
                  flush=True)
            try:
                page.wait_for_timeout(int(hold_s * 1000))
            except Exception:
                pass
    return {"filled": done, "failed": failed}


def _mask(value: str) -> str:
    """Redact a value for display so PII (email/phone/address/salary/EEO answers)
    doesn't sit in terminal logs. Kept as a name here because callers and tests
    import it; the implementation moved to _cli so `leakcheck.py`, which runs in a
    git hook, can share it without importing Playwright through _browser."""
    return mask_value(value)


def _print_plan(plan: dict, *, show_values: bool = False) -> None:
    print(f"\n  PLAN: {len(plan['actions'])} field(s) to fill, "
          f"{len(plan['skipped'])} skipped\n", flush=True)
    if not show_values:
        print("  (values masked — pass --show-values to reveal PII; note --screenshot "
              "PNGs capture the full filled form incl. contact/EEO answers)\n", flush=True)
    for a in plan["actions"]:
        preview = a.get("value", a.get("path", ""))
        shown = str(preview)[:50] if show_values else _mask(preview)
        print(f"    {a['action']:16} {a['source']:22} {shown}", flush=True)
    if plan["skipped"]:
        print("\n  SKIPPED (review and fill manually if needed):", flush=True)
        for s in plan["skipped"]:
            print(f"    [{s['reason']:16}] {s['label'][:60]}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--form-map", type=Path, required=True, help="Pass-1 form map JSON")
    ap.add_argument("--answers", type=Path, help="agent-authored answers JSON")
    ap.add_argument("--app-answers", type=Path, default=_DEFAULT_APP_ANSWERS,
                    help="recurring discrete answers (default: profile/application_answers.json)")
    ap.add_argument("--master", type=Path, default=_DEFAULT_MASTER,
                    help="master profile (default: profile/master_profile.json)")
    ap.add_argument("--cv", type=Path, help="CV PDF to upload")
    ap.add_argument("--cover-letter", type=Path, help="cover-letter PDF to upload")
    ap.add_argument("--screenshot", type=Path, help="write a screenshot of the filled form here")
    ap.add_argument("--profile-id", default=None, help="AdsPower profile id override")
    ap.add_argument("--hold", type=float, default=0,
                    help="seconds to keep the window open after filling so you can review + "
                         "submit (needed on the own/proxy drivers, which launch their own "
                         "window and else close it on exit; run this tool in the background)")
    ap.add_argument("--add-section", action="append", default=[], metavar="HINT=N",
                    help="before filling, click the 'Add another <HINT>' control N times "
                         "to recreate repeated entries (e.g. education=1 work=3). Must "
                         "match the --add-section used at extract. Repeatable.")
    ap.add_argument("--fast", action="store_true",
                    help="instant .fill instead of human-like per-character typing. "
                         "Faster, but trips Cloudflare Turnstile / reCAPTCHA v3 bot "
                         "scoring — only use on forms with NO bot protection.")
    ap.add_argument("--dry-run", action="store_true", help="print the plan, touch nothing")
    ap.add_argument("--show-values", action="store_true",
                    help="reveal field values in the printed plan (default: masked, so "
                         "PII/answers don't land in terminal logs)")
    args = ap.parse_args()

    add_sections = _parse_add_sections(args.add_section)

    form_map = json.loads(args.form_map.read_text(encoding="utf-8"))
    answers = json.loads(args.answers.read_text(encoding="utf-8")) if args.answers else {}
    app_answers = json.loads(args.app_answers.read_text(encoding="utf-8")) if args.app_answers.exists() else {}
    master = json.loads(args.master.read_text(encoding="utf-8")) if args.master.exists() else {}

    plan = resolve_fills(form_map, answers, app_answers, master,
                         str(args.cv) if args.cv else None,
                         str(args.cover_letter) if args.cover_letter else None)
    assert_safe(plan)
    _print_plan(plan, show_values=args.show_values)

    if args.dry_run:
        print("\n  dry-run: nothing filled.", flush=True)
        return 0

    # Apply on the OWN driver (real Chrome, home IP, no proxy) by default, independent
    # of scraping's JOBAPP_BROWSER_DRIVER. An explicit --profile-id still means AdsPower.
    use_apply_driver(args.profile_id)
    if _select_driver(args.profile_id) == "direct":
        print("  error: no apply browser configured. Set JOBAPP_APPLY_DRIVER=own "
              "(default) and run login_session.py --portal <name> first, or provide "
              "--profile-id / ADSPOWER_JOBAPP_PROFILE_ID. A visible window is needed "
              "so you can verify and submit.", file=sys.stderr)
        return 2

    url = form_map.get("url", "")
    if not url:
        print("  error: form map has no url to navigate to", file=sys.stderr)
        return 2

    result = execute_plan(plan, url=url, profile_id=args.profile_id,
                          screenshot=args.screenshot, add_sections=add_sections,
                          hold_s=args.hold, humanize=not args.fast)
    print(f"\n  filled {result['filled']}/{len(plan['actions'])} field(s); "
          f"{len(result['failed'])} failed. Window left open — review and submit yourself.",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
