"""LIVE autofill: attach to a running apply session, scan the CURRENT page, fill.

The root-cause fix for SPA portals (SAP SuccessFactors — EY, Dentons). The legacy
two-pass tools (form_extract_fields.py → form_fill_fields.py) capture selectors to
a JSON file in one browser session and re-resolve them in a second session; on a
SPA the generated ids and iframe URLs mutate between the passes, so the selectors
go stale, and BeautifulSoup never saw the shadow-DOM widgets. This tool does
everything in ONE live attach:

  1. connect over CDP to the apply session the human is driving (apply_session.py);
  2. scan every live frame's DOM — piercing OPEN shadow roots — tagging each
     fillable element with `data-jobapp-fid` (a handle WE own, stable for this page
     load even though the portal regenerates its own ids, and resolvable through
     shadow roots by Playwright's selector engine);
  3. map each field to a canonical key (site adapter field_overrides → ATS
     overrides → generic patterns) and resolve a value from the profile;
  4. fill immediately against the live handles — no file handoff, no stale window.

It fills only the CURRENTLY rendered wizard step, then reports the next-step button
(DETECTION ONLY — never clicked). The human clicks Next and re-runs this tool on
the new step. NEVER submits: the action vocabulary is exactly {fill, select_option,
check, set_input_files, select_combobox, check_radio} (assert_safe); the only click
paths open a dropdown / check a radio by visible text (both guarded against
submit-like text), so it cannot advance or submit.

Text fields are typed CHARACTER BY CHARACTER with mouse + delays by default so
anti-spam / reCAPTCHA-v3 (e.g. Ashby) doesn't score the fills as a bot; --fast
reverts to instant .fill for forms with no bot protection.

Usage (in a second terminal, after apply_session.py is up and you've navigated to
the form):
    python tools/apply/form_autofill_live.py --portal sap_ey \
        --cv output/pending/<Co>_<Role>/CV.pdf --cover-letter output/pending/<Co>_<Role>/CoverLetter.pdf \
        --answers .tmp/answers.json --screenshot .tmp/filled.png --dry-run
    # then drop --dry-run to fill for real. Review, click Next, re-run.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _browser import (_DEFAULT_CDP_PORT, _SUBMIT_LIKE_RE, APPLY_PORTALS,  # noqa: E402
                      attach_apply_session, dismiss_cookies, polite_delay, settle)
from apply.form_extract_fields import (detect_adapter, load_field_patterns,  # noqa: E402
                                       load_site_adapters, map_canonical_key)
from apply.form_fill_fields import (NavigationError, assert_safe,  # noqa: E402
                                    flatten_answers, _guard_no_nav, _mask, _value_action)

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_DEFAULT_APP_ANSWERS = _REPO_ROOT / "profile" / "application_answers.json"
_DEFAULT_MASTER = _REPO_ROOT / "profile" / "master_profile.json"

# In-page DOM scan. Recurses OPEN shadow roots (BeautifulSoup can't), computes an
# accessible label per field, tags each with data-jobapp-fid, returns descriptors.
_SCAN_JS = r"""
() => {
  const SKIP = new Set(['hidden','submit','button','reset','image']);
  const out = [];
  let fid = 0;
  const seenRadio = new Set();

  function labelFor(el){
    try {
      if (el.labels && el.labels.length) {
        const t = Array.from(el.labels).map(l=>l.textContent.trim()).filter(Boolean).join(' ');
        if (t) return t;
      }
    } catch(e){}
    const al = el.getAttribute('aria-label'); if (al) return al.trim();
    const lb = el.getAttribute('aria-labelledby');
    if (lb) {
      const root = el.getRootNode();
      const parts = lb.split(/\s+/).map(id=>{
        const n = (root && root.getElementById) ? root.getElementById(id) : document.getElementById(id);
        return n ? n.textContent.trim() : '';
      }).filter(Boolean);
      if (parts.length) return parts.join(' ');
    }
    const wl = el.closest && el.closest('label');
    if (wl) { const t = wl.textContent.trim(); if (t) return t; }
    const ph = el.getAttribute('placeholder'); if (ph) return ph.trim();
    let p = el.previousElementSibling;
    while (p) {
      const t = (p.textContent||'').trim();
      if (t && t.length < 120) return t;
      p = p.previousElementSibling;
    }
    return '';
  }

  function isCombo(el){
    const role = (el.getAttribute('role')||'').toLowerCase();
    if (role === 'combobox') return true;
    const hp = (el.getAttribute('aria-haspopup')||'').toLowerCase();
    const ac = (el.getAttribute('aria-autocomplete')||'').toLowerCase();
    return (hp==='listbox'||hp==='true') && ac==='list';
  }

  function classify(el){
    const tag = el.tagName.toLowerCase();
    if (tag === 'textarea') return 'textarea';
    if (tag === 'select') return 'select';
    if (el.getAttribute && el.getAttribute('contenteditable') === 'true') return 'textarea';
    if (tag === 'input'){
      const t = (el.getAttribute('type')||'text').toLowerCase();
      if (SKIP.has(t)) return null;
      if (isCombo(el)) return 'combobox';
      if (t==='file') return 'file';
      if (t==='checkbox') return 'checkbox';
      if (t==='radio') return 'radio';
      if (t==='email' || t==='tel') return t;
      return 'text';
    }
    if (isCombo(el)) return 'combobox';
    return null;
  }

  function optionsFor(el, ftype){
    if (ftype==='select'){
      return Array.from(el.querySelectorAll('option'))
        .map(o=>o.textContent.trim()).filter(Boolean);
    }
    if (ftype==='radio'){
      const name = el.getAttribute('name')||'';
      if (!name) return [(el.getAttribute('value')||labelFor(el))].filter(Boolean);
      const root = el.getRootNode();
      const scope = (root && root.querySelectorAll) ? root : document;
      return Array.from(scope.querySelectorAll('input[type=radio][name="'+CSS.escape(name)+'"]'))
        .map(r=>r.getAttribute('value')||labelFor(r)).filter(Boolean);
    }
    return [];
  }

  function collect(el){
    const ftype = classify(el);
    if (!ftype) return;
    if (ftype==='radio'){
      const name = el.getAttribute('name');
      if (name){ if (seenRadio.has(name)) return; seenRadio.add(name); }
    }
    // Assign a fresh handle each scan (overwriting any prior one) so re-running on
    // the same page re-reports fields with consistent ids rather than skipping them.
    const myfid = ++fid;
    el.setAttribute('data-jobapp-fid', String(myfid));
    out.push({
      fid: myfid,
      tag: el.tagName.toLowerCase(),
      type: ftype,
      label: labelFor(el),
      name: el.getAttribute('name')||'',
      id: el.getAttribute('id')||'',
      placeholder: el.getAttribute('placeholder')||'',
      aria: el.getAttribute('aria-label')||'',
      autocomplete: el.getAttribute('autocomplete')||'',
      role: el.getAttribute('role')||'',
      required: el.hasAttribute('required') || el.getAttribute('aria-required')==='true',
      options: optionsFor(el, ftype),
      in_shadow: (typeof ShadowRoot !== 'undefined') && (el.getRootNode() instanceof ShadowRoot)
    });
  }

  function visit(root){
    const sel = 'input,textarea,select,[role=combobox],[contenteditable=true]';
    if (root.querySelectorAll) root.querySelectorAll(sel).forEach(collect);
    // descend into open shadow roots
    if (root.querySelectorAll) root.querySelectorAll('*').forEach(el=>{
      if (el.shadowRoot) visit(el.shadowRoot);
    });
  }

  visit(document);
  return out;
}
"""


# --------------------------------------------------------------------------- #
# Scan + plan (pure-ish: scan needs a live page; plan is offline-testable)
# --------------------------------------------------------------------------- #
def scan_frames(page) -> tuple[dict, list[dict]]:
    """Scan every frame's live DOM. Returns (frames_by_label, descriptors) where
    each descriptor carries its frame label so the executor drives the right live
    frame handle (no url/name re-match → no wrong-frame bug)."""
    frames: dict = {}
    descriptors: list[dict] = []
    for idx, frame in enumerate(page.frames):
        label = "main" if frame is page.main_frame else f"frame{idx}"
        try:
            ds = frame.evaluate(_SCAN_JS)
        except Exception:
            continue
        if not ds:
            continue
        frames[label] = frame
        for d in ds:
            d["frame"] = label
            descriptors.append(d)
    return frames, descriptors


def _unmatched_entry(d: dict, reason: str) -> dict:
    return {
        "label": d.get("label") or d.get("placeholder") or d.get("name"),
        "role": d.get("role") or d.get("type"),
        "attrs": {"name": d.get("name", ""), "id": d.get("id", ""),
                  "aria": d.get("aria", ""), "autocomplete": d.get("autocomplete", "")},
        "options_seen": d.get("options", []),
        "reason": reason,
    }


def build_plan(descriptors: list[dict], answers: dict, app_answers: dict, master: dict,
               cv_path: str | None, cover_letter_path: str | None,
               field_patterns: dict, ats_overrides: dict, ats: str | None,
               adapter: dict | None) -> dict:
    """Build the fill plan from live descriptors. Reuses flatten_answers +
    _value_action + map_canonical_key (with the adapter's field_overrides winning
    first). Emits only ALLOWED_ACTIONS; unmapped/unmatched fields are reported for
    the self-improvement loop, never guessed."""
    free_text = answers.get("free_text", {}) or {}
    overrides = answers.get("overrides", {}) or {}
    vals = flatten_answers(app_answers, master)
    for k, v in overrides.items():
        if v:
            vals[k] = v
    field_overrides = (adapter or {}).get("field_overrides", {}) or {}
    file_for = {"cv_upload": cv_path, "cover_letter_upload": cover_letter_path}

    actions: list[dict] = []
    skipped: list[dict] = []
    unmatched: list[dict] = []

    for d in descriptors:
        sig = {"label": d.get("label", ""), "name": d.get("name", ""), "id": d.get("id", ""),
               "placeholder": d.get("placeholder", ""), "aria": d.get("aria", ""),
               "autocomplete": d.get("autocomplete", "")}
        key, _conf = map_canonical_key(sig, field_patterns, ats_overrides, ats, field_overrides)
        sel = f'[data-jobapp-fid="{d["fid"]}"]'
        ftype = d.get("type")
        f = {"selector": sel, "frame": d.get("frame", "main"), "type": ftype,
             "options": d.get("options", []), "async_combobox": ftype == "combobox",
             "name": d.get("name", ""), "label": d.get("label", ""), "canonical_key": key}
        label = d.get("label") or d.get("placeholder") or d.get("name") or ""

        # Agent-authored free-text answer for THIS field, keyed by its LABEL (the
        # live fid is ephemeral, so we key by the stable human question). Covers
        # free-text textareas AND unique dropdown questions with no canonical key.
        # Also accept a selector key so a two-pass answers file resolves here too.
        ft_ans = (free_text.get(label, "") or free_text.get(d.get("label", ""), "")
                  or free_text.get(d.get("selector", ""), ""))

        # Radios (native OR custom): select by VISIBLE option text. Ashby/SF radios
        # carry uuid `value` attributes, so value-attr matching fails — we match the
        # rendered label instead. Target = the agent's free_text answer (keyed by the
        # group label) or the mapped canonical value (e.g. sponsorship Yes/No).
        if ftype == "radio":
            target = ft_ans or (vals.get(key, "") if key else "")
            gname = d.get("name", "")
            if target and gname:
                actions.append({"selector": sel, "frame": f["frame"], "action": "check_radio",
                                "group_name": gname, "value": target,
                                "source": key or "answers.free_text", "label": label})
            else:
                unmatched.append(_unmatched_entry(d, "needs_answer" if not target else "no_group_name"))
            continue

        needs_answer = ftype == "textarea" and not key
        if needs_answer or (ft_ans and not key):
            if ft_ans:
                act, reason = _value_action(f, sel, ftype, ft_ans, "answers.free_text")
                actions.append(act) if act else unmatched.append(_unmatched_entry(d, reason))
            else:
                unmatched.append(_unmatched_entry(d, "needs_answer"))
            continue

        if not key:
            unmatched.append(_unmatched_entry(d, "unmapped"))
            continue

        if ftype == "file":
            path = file_for.get(key)
            if path and Path(path).exists():
                actions.append({"selector": sel, "frame": f["frame"], "action": "set_input_files",
                                "path": str(path), "source": key, "label": label})
            else:
                skipped.append({"label": label, "reason": "no_file"})
            continue

        if ftype == "checkbox":
            skipped.append({"label": label, "reason": "checkbox_manual"})
            continue

        value = vals.get(key, "")
        if not value:
            skipped.append({"label": label, "reason": "no_value"})
            continue
        act, reason = _value_action(f, sel, ftype, value, key)
        actions.append(act) if act else unmatched.append(_unmatched_entry(d, reason))

    return {"actions": actions, "skipped": skipped, "unmatched": unmatched}


# --------------------------------------------------------------------------- #
# Live execution (adapter-aware combobox; same never-submit safety)
# --------------------------------------------------------------------------- #
def _match_option_sel(frame, value: str, opt_sel: str):
    """Locator for a rendered option matching `value` over the adapter's option
    selector: exact (case-insensitive) text first, then substring."""
    opts = frame.locator(opt_sel)
    exact = opts.filter(has_text=re.compile(rf"^\s*{re.escape(value)}\s*$", re.I))
    if exact.count():
        return exact
    return opts.filter(has_text=value)


def _select_combobox_live(frame, selector: str, value: str, cfg: dict) -> None:
    """Open a custom dropdown and click the option matching `value`. HARD SAFETY:
    opens only a genuine role=combobox OR a widget the adapter explicitly describes
    (an opt-in that this portal's picker is safe); types the value to drive
    type-to-filter lists; clicks only an element from the adapter's option selector
    whose text is NOT submit/next-like — never a button, never Enter. Raises if no
    option matches."""
    cfg = cfg or {}
    opt_sel = cfg.get("option_selector") or '[role="option"]'
    input_sel = cfg.get("input_selector")
    types = cfg.get("types_to_filter", True)
    combo = frame.locator(selector).first
    role = (combo.get_attribute("role", timeout=4_000) or "").lower()
    if role != "combobox" and not cfg:
        raise RuntimeError(f"refusing to open non-combobox element with no adapter: {selector}")
    combo.click(timeout=8_000)
    frame.wait_for_timeout(350)
    option = _match_option_sel(frame, value, opt_sel)
    if option.count() == 0 and types:
        typer = combo
        if input_sel:
            ci = frame.locator(input_sel).first
            if ci.count():
                typer = ci
        try:
            typer.fill("", timeout=3_000)
        except Exception:
            pass
        try:
            typer.press_sequentially(value, delay=40, timeout=8_000)  # keystrokes, never Enter
        except Exception:
            try:
                typer.type(value, delay=40)
            except Exception:
                pass
        try:
            frame.wait_for_selector(opt_sel, timeout=4_000)
        except Exception:
            pass
        frame.wait_for_timeout(400)
        option = _match_option_sel(frame, value, opt_sel)
    if option.count() == 0:
        try:
            combo.press("Escape")
        except Exception:
            pass
        raise RuntimeError(f"no option matching {value!r} in dropdown {selector}")
    target = option.first
    try:
        txt = (target.inner_text(timeout=2_000) or "").strip().lower()
    except Exception:
        txt = ""
    if txt and _SUBMIT_LIKE_RE.search(txt):
        try:
            combo.press("Escape")
        except Exception:
            pass
        raise RuntimeError(f"refusing to click submit-like option {txt!r}")
    target.click(timeout=8_000)


def _select_radio_live(frame, group_name: str, value: str) -> None:
    """Check the radio in `group_name` whose VISIBLE label matches `value` (exact
    then substring, case-insensitive). Matches rendered text, not the value attr,
    so it works on custom radios (Ashby/SF) whose values are uuids. HARD SAFETY:
    it only ever checks an element that is an `input[type=radio]` — a radio cannot
    submit or advance the form. Raises if no option matches."""
    matched = frame.evaluate(
        """([name, want]) => {
          const norm = s => (s||'').replace(/\\s+/g,' ').trim().toLowerCase();
          const esc = (window.CSS && CSS.escape) ? CSS.escape(name) : name;
          const radios = Array.from(document.querySelectorAll('input[type=radio][name="'+esc+'"]'));
          const labelOf = (r) => {
            if (r.labels && r.labels.length) return r.labels[0].textContent;
            const wl = r.closest('label'); if (wl) return wl.textContent;
            const al = r.getAttribute('aria-label'); if (al) return al;
            const nx = r.nextElementSibling; if (nx) return nx.textContent;
            return '';
          };
          // Clear the marker DOCUMENT-WIDE, not just within this group. Clearing only
          // `radios` left the previous group's marker in place, so the Python side's
          // `input[data-jobapp-radio="1"]`.first resolved to the EARLIER group's radio
          // and re-checked it — reporting success while the current group stayed empty.
          // Live symptom (now-remote.com, 2026-07-30): async_experience=Yes checked
          // twice, timezone_overlap never checked, tool still printed "17/17, 0 failed".
          // Any form with 2+ radio groups silently lost every group after the first.
          document.querySelectorAll('[data-jobapp-radio]')
                  .forEach(r => r.removeAttribute('data-jobapp-radio'));
          const w = norm(want);
          let hit = radios.find(r => norm(labelOf(r)) === w)
                 || radios.find(r => norm(labelOf(r)).includes(w) && w.length > 1);
          if (!hit) return null;
          hit.setAttribute('data-jobapp-radio','1');
          return norm(labelOf(hit));
        }""",
        [group_name, value],
    )
    if not matched:
        raise RuntimeError(f"no radio option matching {value!r} in group {group_name}")
    loc = frame.locator('input[data-jobapp-radio="1"]').first
    if (loc.get_attribute("type", timeout=4_000) or "").lower() != "radio":
        raise RuntimeError("check_radio target is not a radio input")
    if (loc.get_attribute("name", timeout=4_000) or "") != group_name:
        # Belt-and-braces against the stale-marker class of bug above: never check a
        # radio belonging to a DIFFERENT group than the one we were asked to answer.
        raise RuntimeError(f"check_radio resolved to the wrong group (wanted {group_name!r})")
    loc.check(timeout=8_000)
    # Read the state back. `.check()` on an ALREADY-checked element succeeds silently,
    # so without this the tool can report a fill it never performed on this group.
    if not loc.is_checked(timeout=4_000):
        raise RuntimeError(f"radio {group_name}={value!r} did not commit")


def _human_fill(frame, loc, value: str) -> None:
    """Fill a text field the way a person would: scroll to it, hover, click to
    focus, clear, then type CHARACTER BY CHARACTER with randomised delays. This
    generates real focus/key/input events and behavioural entropy — which is what
    reCAPTCHA v3 (e.g. Ashby) scores on. A plain `.fill()` sets the value instantly
    with one event and reads as a bot, tanking the score → 'flagged as spam'."""
    try:
        loc.scroll_into_view_if_needed(timeout=5_000)
    except Exception:
        pass
    try:
        loc.hover(timeout=3_000)
        frame.wait_for_timeout(int(random.uniform(80, 220)))
    except Exception:
        pass
    loc.click(timeout=8_000)
    try:
        loc.fill("", timeout=3_000)          # clear any prior value
    except Exception:
        pass
    # per-character keystrokes with human-ish cadence + occasional longer pauses
    for ch in value:
        loc.press_sequentially(ch, delay=random.uniform(35, 120), timeout=8_000)
        if random.random() < 0.06:
            frame.wait_for_timeout(int(random.uniform(120, 350)))
    frame.wait_for_timeout(int(random.uniform(120, 300)))


def execute_live(frames: dict, plan: dict, adapter: dict | None, *, humanize: bool = True) -> dict:
    """Fill the live form per the plan, driving the live frame handles. Reuses the
    ALLOWED_ACTIONS executor semantics from form_fill_fields; combobox is
    adapter-aware. assert_safe() first — a disallowed action aborts the run.

    humanize=True (default) types text field-by-field with real keystrokes + mouse
    to avoid anti-spam / reCAPTCHA-v3 bot scoring; --fast sets it False (instant
    `.fill`, for forms with no bot protection)."""
    assert_safe(plan)
    combo_cfg = (adapter or {}).get("combobox", {}) or {}
    # Page handle for the navigation tripwire (same guard select_yesno applies to
    # Yes/No clicks) — a fill/select/check/combobox must never navigate or submit.
    _mf = frames.get("main") or next(iter(frames.values()), None)
    page = _mf.page if _mf is not None else None
    done, failed = 0, []
    for a in plan["actions"]:
        frame = frames.get(a.get("frame", "main"))
        if frame is None:
            failed.append({"selector": a["selector"], "error": f"frame {a.get('frame')} gone"})
            continue
        before_url = page.url if page is not None else None
        try:
            loc = frame.locator(a["selector"]).first
            action = a["action"]
            if action == "fill":
                _human_fill(frame, loc, a["value"]) if humanize else loc.fill(a["value"], timeout=8_000)
            elif action == "select_option":
                loc.select_option(label=a["value"], timeout=8_000)
            elif action == "check":
                loc.check(timeout=8_000)
            elif action == "set_input_files":
                loc.set_input_files(a["path"], timeout=8_000)
            elif action == "select_combobox":
                _select_combobox_live(frame, a["selector"], a["value"], combo_cfg)
            elif action == "check_radio":
                _select_radio_live(frame, a["group_name"], a["value"])
            if page is not None and before_url is not None:
                _guard_no_nav(page, before_url, action)   # submit/navigation tripwire
            done += 1
            print(f"  ✓ {action:16} {a.get('source', a['selector'])[:40]}", flush=True)
            polite_delay(0.3, 0.9)
        except NavigationError as e:
            failed.append({"selector": a.get("selector", ""), "error": str(e)})
            print(f"\n  ✗ ABORT — {e}\n  Stopping fill; the window is left as-is for you "
                  "to inspect. Nothing was auto-submitted by this tool.", flush=True)
            break
        except Exception as e:
            failed.append({"selector": a["selector"], "error": str(e).splitlines()[0]})
            print(f"  ✗ {a['action']:16} {a.get('label', a['selector'])[:40]} — "
                  f"{str(e).splitlines()[0]}", flush=True)
    return {"filled": done, "failed": failed}


def detect_next_step(page, adapter: dict | None) -> list[str]:
    """Return next-step button texts on the page (DETECTION ONLY — never clicked).
    The human advances the wizard and re-runs this tool on the new step."""
    hints = ((adapter or {}).get("wizard", {}) or {}).get("next_hints", []) or []
    if not hints:
        return []
    found: list[str] = []
    for frame in page.frames:
        try:
            btns = frame.locator("button, [role='button'], a")
            for i in range(min(btns.count(), 80)):
                el = btns.nth(i)
                try:
                    if not el.is_visible():
                        continue
                    txt = (el.inner_text(timeout=800) or "").strip().lower()
                except Exception:
                    continue
                if txt and len(txt) < 40 and any(h in txt for h in hints):
                    found.append(txt)
        except Exception:
            continue
    # de-dup preserve order
    seen, out = set(), []
    for t in found:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


# --------------------------------------------------------------------------- #
# Detection + reporting helpers
# --------------------------------------------------------------------------- #
def detect_site_adapter(page, adapters: dict) -> tuple[str | None, dict]:
    """Fingerprint the live page (combined frame text + frame URLs) against the
    adapter registry."""
    texts = []
    for frame in page.frames:
        try:
            texts.append(frame.content()[:20_000])
        except Exception:
            continue
    combined = " ".join(texts) + " " + " ".join(fr.url or "" for fr in page.frames)
    return detect_adapter(combined, page.url, adapters)


def _override_scaffold(unmatched: list[dict], adapter_key: str | None) -> str:
    """Turn each `unmatched[]` field into a ready-to-paste `field_overrides:` line so
    the self-improvement loop is a fill-in-the-key, not a hand-transcription. The
    human replaces <FILL_canonical_key> with the right key (see form_field_map.yaml).
    Emitting a scaffold — not applying it — keeps this WAT-legal (config, not code)."""
    if not unmatched:
        return ""
    tgt = adapter_key or "<your_adapter>"
    lines = [f"# Paste under adapters.{tgt}.field_overrides in config/site_adapters.yaml,",
             "# replacing <FILL_canonical_key> with the right key (see form_field_map.yaml):",
             "field_overrides:"]
    for u in unmatched:
        label = str(u.get("label", "")).strip()
        name = (u.get("attrs", {}) or {}).get("name", "")
        # A conservative substring hint from the label's first few words (lower-cased).
        hint = " ".join(re.sub(r"[^a-z0-9 ]", "", label.lower()).split()[:4]).strip()
        hint = hint or re.sub(r"[^a-z0-9]", "", str(name).lower())[:20]
        lines.append(f"  # {label[:60]} (role={u.get('role', '')}, name={str(name)[:24]})")
        lines.append(f"  # <FILL_canonical_key>: ['{hint}']")
    return "\n".join(lines)


def _print_plan(plan: dict, *, show_values: bool = False) -> None:
    print(f"\n  PLAN: {len(plan['actions'])} field(s) to fill, "
          f"{len(plan['skipped'])} skipped, {len(plan['unmatched'])} unmatched\n", flush=True)
    if not show_values:
        print("  (values masked — pass --show-values to reveal PII; --screenshot PNGs "
              "capture the full filled form incl. contact/EEO answers)\n", flush=True)
    for a in plan["actions"]:
        preview = a.get("value", a.get("path", ""))
        shown = str(preview)[:50] if show_values else _mask(preview)
        print(f"    {a['action']:16} {a.get('source', ''):22} {shown}", flush=True)
    if plan["skipped"]:
        print("\n  SKIPPED (fill manually if needed):", flush=True)
        for s in plan["skipped"]:
            print(f"    [{s['reason']:16}] {str(s['label'])[:60]}", flush=True)
    if plan["unmatched"]:
        print("\n  UNMATCHED (record a fix in config/site_adapters.yaml):", flush=True)
        for u in plan["unmatched"]:
            print(f"    [{u['reason']:16}] {str(u['label'])[:50]} "
                  f"(role={u['role']}, name={u['attrs']['name'][:24]})", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--portal", choices=sorted(APPLY_PORTALS),
                    help="portal preset (helps pick the right tab)")
    ap.add_argument("--cdp-port", type=int, default=_DEFAULT_CDP_PORT,
                    help=f"CDP port of the apply session (default {_DEFAULT_CDP_PORT})")
    ap.add_argument("--url-contains", default=None,
                    help="substring to pick the application tab (default: portal host / last tab)")
    ap.add_argument("--answers", type=Path, help="agent-authored answers JSON (free_text by label, overrides by key)")
    ap.add_argument("--app-answers", type=Path, default=_DEFAULT_APP_ANSWERS)
    ap.add_argument("--master", type=Path, default=_DEFAULT_MASTER)
    ap.add_argument("--cv", type=Path, help="CV PDF to upload")
    ap.add_argument("--cover-letter", type=Path, help="cover-letter PDF to upload")
    ap.add_argument("--map", type=Path, default=None, help="field-map YAML (default config/form_field_map.yaml)")
    ap.add_argument("--adapters", type=Path, default=None, help="site adapters YAML (default config/site_adapters.yaml)")
    ap.add_argument("--screenshot", type=Path, help="write a screenshot after filling")
    ap.add_argument("--report", type=Path, default=_REPO_ROOT / ".tmp" / "autofill_report.json",
                    help="write the filled/skipped/unmatched report here")
    ap.add_argument("--dry-run", action="store_true", help="print the plan + write the report, fill nothing")
    ap.add_argument("--show-values", action="store_true",
                    help="reveal field values in the printed plan (default: masked)")
    ap.add_argument("--fast", action="store_true",
                    help="instant .fill instead of human-like typing. Faster, but trips "
                         "anti-spam / reCAPTCHA-v3 (e.g. Ashby) — only for forms with no bot protection")
    args = ap.parse_args()

    field_patterns, ats_overrides = (load_field_patterns(args.map) if args.map
                                     else load_field_patterns())
    adapters = load_site_adapters(args.adapters) if args.adapters else load_site_adapters()

    answers = json.loads(args.answers.read_text(encoding="utf-8")) if args.answers and args.answers.exists() else {}
    app_answers = json.loads(args.app_answers.read_text(encoding="utf-8")) if args.app_answers.exists() else {}
    master = json.loads(args.master.read_text(encoding="utf-8")) if args.master.exists() else {}

    url_contains = args.url_contains
    if url_contains is None and args.portal:
        # crude host hint from the portal preset URL
        preset_url = APPLY_PORTALS.get(args.portal, {}).get("url", "")
        url_contains = re.sub(r"^https?://", "", preset_url).split("/")[0] or None

    with attach_apply_session(cdp_port=args.cdp_port, url_contains=url_contains) as page:
        settle(page)
        if dismiss_cookies(page):
            settle(page)
        ats, adapter = detect_site_adapter(page, adapters)
        # honour adapter settle waits (best-effort)
        for w in (adapter or {}).get("waits", []) or []:
            try:
                page.wait_for_selector(w, timeout=3_000)
            except Exception:
                continue
        print(f"  attached: {page.url}", flush=True)
        print(f"  adapter : {ats or 'generic'}", flush=True)

        frames, descriptors = scan_frames(page)
        print(f"  scanned : {len(descriptors)} field(s) across {len(frames)} frame(s)", flush=True)
        plan = build_plan(descriptors, answers, app_answers, master,
                          str(args.cv) if args.cv else None,
                          str(args.cover_letter) if args.cover_letter else None,
                          field_patterns, ats_overrides, ats, adapter)
        assert_safe(plan)
        _print_plan(plan, show_values=args.show_values)

        # --fast disables per-character typing. On a portal that SCORES behaviour
        # (Cloudflare Turnstile / reCAPTCHA v3) an instant .fill() is one event with no
        # keystrokes or timing entropy, which reads as a bot. Learned the hard way on
        # 2026-07-30: a --fast pass on Workable (Zero100) got the session flagged and
        # Vincent had to redo the application by hand. The safe default now WINS over
        # the flag — humanised typing is forced back on and the override is announced,
        # rather than trusting whoever passed --fast to remember which portals score.
        humanize = not args.fast
        if args.fast and (adapter or {}).get("bot_protection"):
            print(f"  ⚠ --fast IGNORED: adapter {ats!r} declares bot_protection "
                  f"(Turnstile/reCAPTCHA scores behaviour). Typing humanised instead; "
                  f"this is slower but the submission survives.", flush=True)
            humanize = True

        result = {"filled": 0, "failed": []}
        if not args.dry_run:
            result = execute_live(frames, plan, adapter, humanize=humanize)
            if args.screenshot:
                try:
                    page.screenshot(path=str(args.screenshot), full_page=True)
                except Exception:
                    pass

        next_hints = detect_next_step(page, adapter)

    scaffold = _override_scaffold(plan["unmatched"], args.portal)
    report = {
        "url": page.url,
        "ats": ats or "generic",
        "planned": len(plan["actions"]),
        "filled": result["filled"],
        "failed": result["failed"],
        "skipped": plan["skipped"],
        "unmatched": plan["unmatched"],
        "field_overrides_scaffold": scaffold,
        "next_step_hints": next_hints,
        "dry_run": bool(args.dry_run),
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\n  report → {args.report}", flush=True)
    if scaffold:
        print("\n  UNMATCHED fields — paste-ready adapter fix:\n", flush=True)
        print("\n".join("    " + ln for ln in scaffold.splitlines()), flush=True)

    if args.dry_run:
        print("  dry-run: nothing filled.", flush=True)
    else:
        print(f"  filled {result['filled']}/{len(plan['actions'])}; "
              f"{len(result['failed'])} failed. Review the window and SUBMIT yourself.", flush=True)
    if next_hints:
        print(f"\n  NEXT STEP detected (button(s): {next_hints}). Click it YOURSELF, "
              "then re-run this tool on the new step. This tool never advances or submits.",
              flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
