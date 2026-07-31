"""Pass 1 of auto-apply: an application page URL → a structured "form map" JSON.

Walks every fillable field (input / textarea / select / radio group) and records
a stable selector, its label/name/id/placeholder, type, options, required flag,
and a best-effort canonical key from config/form_field_map.yaml. Free-text
textareas with no confident mapping are flagged `needs_answer` with their question
text — those are what the AGENT writes answers for (Pass 2 fills them).

This tool only READS the page (DOM extraction). It fills nothing and never
submits. Pure extractor (`extract_form_map`) is offline-testable via --html-file.

Usage:
    python tools/apply/form_extract_fields.py --url "<application-url>" \
        --output .tmp/form_map.json
    python tools/apply/form_extract_fields.py --html-file fixture.html

Env: ADSPOWER_JOBAPP_PROFILE_ID (+ ADSPOWER_API_KEY) for the live visible window.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
from pathlib import Path

import yaml
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _browser import (_ADD_SECTION_RE, _SUBMIT_LIKE_RE, click_add_section,  # noqa: E402
                      dismiss_cookies, open_apply_browser, settle, use_apply_driver)

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_DEFAULT_MAP = _REPO_ROOT / "config" / "form_field_map.yaml"
_DEFAULT_ADAPTERS = _REPO_ROOT / "config" / "site_adapters.yaml"

# input @type values we never fill (no value to enter / would advance/submit).
_SKIP_INPUT_TYPES = {"hidden", "submit", "button", "reset", "image"}
# Attribute-scoped pattern prefixes understood by _match_token.
_ATTR_PREFIXES = {"autocomplete", "id", "name", "type", "label", "placeholder", "aria"}


def _parse_add_sections(specs: list[str]) -> list[tuple[str, int]]:
    """Parse repeated `HINT=N` (or bare `HINT`, N=1) into (hint, times) pairs.
    e.g. ['education=1', 'work=3'] -> [('education', 1), ('work', 3)]."""
    out: list[tuple[str, int]] = []
    for spec in specs:
        hint, _, n = spec.partition("=")
        hint = hint.strip()
        try:
            times = int(n) if n.strip() else 1
        except ValueError:
            raise SystemExit(f"  bad --add-section {spec!r}: N must be an integer")
        if hint and times > 0:
            out.append((hint, times))
    return out


# --------------------------------------------------------------------------- #
# Config
# --------------------------------------------------------------------------- #
def load_field_patterns(path: Path = _DEFAULT_MAP) -> tuple[dict, dict]:
    """Return (field_patterns, ats_overrides) from the YAML map."""
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data.get("field_patterns", {}), data.get("ats_overrides", {})


def load_site_adapters(path: Path = _DEFAULT_ADAPTERS) -> dict:
    """Return the per-site adapter registry (keyed by ATS/host) from the YAML.

    Each adapter captures per-portal quirks the generic field map can't express:
    match markers (html_markers / host_patterns), settle `waits`, custom
    `combobox` selectors (open/input/option + types_to_filter), `field_overrides`
    (canonical_key -> [label/name regex] checked FIRST in map_canonical_key), and
    `wizard` next-button hints (DETECTION ONLY — never clicked). Missing file →
    empty registry (the live tool then falls back to generic behaviour)."""
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data.get("adapters", {})


def detect_adapter(text: str, url: str, adapters: dict) -> tuple[str | None, dict]:
    """Pick the site adapter whose `match` fingerprints the given page text/URL.
    Returns (ats_name, adapter) or (None, {}). Checks html_markers against the
    combined page text and host_patterns (fnmatch globs) against the URL."""
    low = (text or "").lower()
    url_low = (url or "").lower()
    for name, adapter in (adapters or {}).items():
        match = adapter.get("match", {}) or {}
        markers = [m.lower() for m in match.get("html_markers", []) or []]
        if any(m in low for m in markers):
            return name, adapter
        for pat in match.get("host_patterns", []) or []:
            if fnmatch.fnmatch(url_low, pat.lower()) or fnmatch.fnmatch(url_low, f"*{pat.lower()}*"):
                return name, adapter
    return None, {}


# --------------------------------------------------------------------------- #
# Pure helpers (offline-testable)
# --------------------------------------------------------------------------- #
def detect_ats(html: str) -> str:
    low = html.lower()
    if "greenhouse" in low or "grnhse" in low:
        return "greenhouse"
    if "lever.co" in low or "jobs.lever" in low or 'data-qa="application-form"' in low:
        return "lever"
    if "myworkdayjobs" in low or "data-automation-id" in low:
        return "workday"
    if "smartrecruiters" in low:
        return "smartrecruiters"
    # SAP SuccessFactors (EY, Dentons, and many enterprise careers portals). Its
    # markup uses generated ids + web-component widgets, so the generic path fails;
    # the live tool (form_autofill_live.py) handles it via config/site_adapters.yaml.
    if any(m in low for m in ("successfactors", "careersection", "sfcareer",
                              "bizx", "jobapply")):
        return "successfactors"
    return "generic"


# Leading "required" decoration an ATS puts in front of a label. It MUST be stripped
# before matching, because it defeats every ^-ANCHORED pattern: Workable renders
# "*First name", so the haystack began "*first name|firstname" and `^first.?name`
# could not match at position 0 — and the anchor also blocks the later "firstname".
# Live result: first name, last name AND address all came back unmapped on a Workable
# form (2026-07-30). Generic, not Workable-specific; many ATSs mark required this way.
_LABEL_LEAD_NOISE = re.compile(r"^[\s*•·:;,\-]+")


def _haystack(sig: dict) -> str:
    parts = [sig.get(k, "") for k in ("label", "name", "id", "placeholder", "aria", "autocomplete")]
    cleaned = [_LABEL_LEAD_NOISE.sub("", p) for p in parts if p]
    return "|".join(p for p in cleaned if p).lower()


def _match_token(token: str, sig: dict, haystack: str) -> bool:
    """A pattern token matches either a specific attribute (``attr:regex``) or the
    whole haystack (bare regex)."""
    attr, sep, pat = token.partition(":")
    if sep and attr in _ATTR_PREFIXES:
        target = (sig.get(attr, "") or "").lower()
        return bool(re.search(pat, target, re.I))
    return bool(re.search(token, haystack, re.I))


def map_canonical_key(sig: dict, field_patterns: dict,
                      ats_overrides: dict | None = None,
                      ats: str | None = None,
                      field_overrides: dict | None = None) -> tuple[str | None, float]:
    """Best-effort canonical key for a field signature. Per-site `field_overrides`
    (from a site adapter) win first (0.97) — this is where the self-improvement
    loop records portal-specific label→key fixes — then ATS overrides (0.95), then
    generic patterns (0.85); unmatched returns (None, 0.0)."""
    haystack = _haystack(sig)
    if field_overrides:
        for key, patterns in field_overrides.items():
            if any(_match_token(t, sig, haystack) for t in (patterns or [])):
                return key, 0.97
    if ats and ats_overrides and ats in ats_overrides:
        for key, patterns in ats_overrides[ats].items():
            if any(_match_token(t, sig, haystack) for t in patterns):
                return key, 0.95
    for key, patterns in field_patterns.items():
        if any(_match_token(t, sig, haystack) for t in patterns):
            return key, 0.85
    return None, 0.0


def _css_id_selector(el_id: str) -> str:
    """A safe id selector: `#id` for simple ids, `[id="..."]` otherwise."""
    if re.fullmatch(r"[A-Za-z_][\w-]*", el_id):
        return f"#{el_id}"
    return f'[id="{el_id}"]'


def _stable_selector(el) -> str:
    """Prefer #id, then [name="..."]; empty string if neither (unfillable → reported)."""
    if el.get("id"):
        return _css_id_selector(el["id"])
    if el.get("name"):
        return f'{el.name}[name="{el["name"]}"]'
    return ""


def _label_text(el, soup) -> str:
    """Find a field's visible label: <label for=id>, wrapping <label>, then aria-label."""
    el_id = el.get("id")
    if el_id:
        lab = soup.find("label", attrs={"for": el_id})
        if lab:
            return lab.get_text(" ", strip=True)
    parent_label = el.find_parent("label")
    if parent_label:
        # text of the label minus the control's own text
        return parent_label.get_text(" ", strip=True)
    return el.get("aria-label", "") or ""


def _signature(el, soup) -> dict:
    return {
        "label": _label_text(el, soup),
        "name": el.get("name", "") or "",
        "id": el.get("id", "") or "",
        "placeholder": el.get("placeholder", "") or "",
        "aria": el.get("aria-label", "") or "",
        "autocomplete": el.get("autocomplete", "") or "",
    }


def _is_required(el) -> bool:
    return el.has_attr("required") or el.get("aria-required") == "true"


def _input_type(el) -> str:
    t = (el.get("type") or "text").lower()
    return t


def _is_combobox(el) -> bool:
    """True for a custom dropdown rendered as an <input> backed by a listbox
    (e.g. react-select on Greenhouse): role=combobox, or an aria listbox popup
    with list autocomplete. These look like text inputs but need option-clicking."""
    role = (el.get("role") or "").lower()
    if role == "combobox":
        return True
    haspopup = (el.get("aria-haspopup") or "").lower()
    autocomp = (el.get("aria-autocomplete") or "").lower()
    return haspopup in ("listbox", "true") and autocomp == "list"


def extract_form_map(html: str, *, field_patterns: dict,
                     ats_overrides: dict | None = None,
                     ats: str | None = None, frame: str = "main",
                     url: str = "") -> dict:
    """Parse an application page's HTML into a form map. Pure: no network."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    if ats is None:
        ats = detect_ats(html)

    fields: list[dict] = []
    seen_radio_groups: set[str] = set()

    for el in soup.find_all(["input", "textarea", "select"]):
        tag = el.name
        if tag == "input":
            itype = _input_type(el)
            if itype in _SKIP_INPUT_TYPES:
                continue
            if _is_combobox(el):
                # Custom (react-select style) dropdown: a text input backed by a
                # JS listbox, not a native <select>. Options are rendered only when
                # opened, so the static parse leaves them empty; fetch_form_map
                # enriches them live. Filled via the select_combobox action.
                ftype, opts = "combobox", []
            elif itype == "radio":
                group = el.get("name", "")
                if group in seen_radio_groups:
                    continue
                seen_radio_groups.add(group)
                ftype = "radio"
                opts = [r.get("value", "") or _label_text(r, soup)
                        for r in soup.find_all("input", attrs={"type": "radio", "name": group})]
            elif itype == "checkbox":
                ftype, opts = "checkbox", []
            elif itype == "file":
                ftype, opts = "file", []
            elif itype in ("email", "tel"):
                ftype, opts = itype, []
            else:
                ftype, opts = "text", []
        elif tag == "textarea":
            ftype, opts = "textarea", []
        else:  # select
            ftype = "select"
            opts = [o.get_text(" ", strip=True) for o in el.find_all("option")
                    if o.get_text(strip=True)]

        sig = _signature(el, soup)
        key, conf = map_canonical_key(sig, field_patterns, ats_overrides, ats)
        needs_answer = ftype == "textarea" and key is None
        field = {
            "selector": _stable_selector(el),
            "frame": frame,
            "type": ftype,
            "label": sig["label"],
            "name": sig["name"],
            "id": sig["id"],
            "placeholder": sig["placeholder"],
            "autocomplete": sig["autocomplete"],
            "required": _is_required(el),
            "options": opts,
            "canonical_key": key,
            "confidence": conf,
            "needs_answer": needs_answer,
            # Custom (react-select) comboboxes support type-to-filter: their listbox
            # may be empty or only partially rendered on open (async/remote results,
            # or a virtualised slice), so a value past the visible window can't be
            # matched against `options`. The fill tool types the value to populate the
            # list, then clicks the match. Native <select> never needs this.
            "async_combobox": ftype == "combobox",
        }
        if needs_answer:
            field["question"] = sig["label"] or sig["placeholder"] or sig["name"]
        fields.append(field)

    needs = [{"selector": f["selector"], "question": f.get("question", "")}
             for f in fields if f["needs_answer"]]
    return {
        "url": url,
        "ats": ats,
        "fields": fields,
        "unmapped_count": sum(1 for f in fields if f["canonical_key"] is None),
        "needs_answer_questions": needs,
    }


def _merge_maps(maps: list[dict], url: str) -> dict:
    """Combine per-frame form maps into one (live multi-frame pages, e.g. Greenhouse embeds)."""
    fields, needs = [], []
    for m in maps:
        fields.extend(m["fields"])
        needs.extend(m["needs_answer_questions"])
    ats = next((m["ats"] for m in maps if m["ats"] != "generic"), "generic")
    return {
        "url": url, "ats": ats, "fields": fields,
        "unmapped_count": sum(1 for f in fields if f["canonical_key"] is None),
        "needs_answer_questions": needs,
    }


# --------------------------------------------------------------------------- #
# Live fetch (deterministic, AdsPower visible window)
# --------------------------------------------------------------------------- #
def _capture_combobox_options(frame, selector: str) -> list[str]:
    """Open a custom dropdown and read its rendered option labels, then close it.
    Best-effort: returns [] if the menu never renders. Only ever opens (clicks the
    combobox input) and presses Escape — it selects nothing and cannot submit."""
    try:
        combo = frame.locator(selector).first
        if (combo.get_attribute("role") or "").lower() != "combobox":
            return []  # only drive genuine comboboxes
        combo.click(timeout=4_000)
        frame.wait_for_timeout(400)
        labels = frame.eval_on_selector_all(
            '[role="option"]',
            "ns => ns.filter(n => n.offsetParent !== null)"
            ".map(n => n.textContent.trim()).filter(Boolean)",
        )
        combo.press("Escape")
        # de-dup, preserve order
        seen, out = set(), []
        for t in labels:
            if t not in seen:
                seen.add(t)
                out.append(t)
        return out
    except Exception:
        return []


def fetch_form_map(url: str, field_patterns: dict, ats_overrides: dict,
                   *, profile_id: str | None = None,
                   add_sections: list[tuple[str, int]] | None = None) -> dict:
    """Open the application page in the visible browser and extract its form map,
    walking every frame so Greenhouse/Lever iframes are covered. Custom dropdowns
    are opened once to capture their option labels.

    `add_sections` is a list of (hint, times): before extracting, click each
    repeatable-section "Add another <hint>" control `times` times so the revealed
    fields (e.g. a 2nd Education / Work Experience entry) are captured into the map.
    The click is guarded (never a submit/next control, asserts no navigation)."""
    maps = []
    with open_apply_browser(profile_id=profile_id) as page:
        page.goto(url, wait_until="load", timeout=60_000)
        settle(page)
        if dismiss_cookies(page):     # some ATS render the form only post-consent
            settle(page)
        for hint, times in (add_sections or []):
            made = click_add_section(page, hint, times=times)
            print(f"  add-section {hint!r}: clicked {made}/{times}", flush=True)
        if add_sections:
            page.wait_for_timeout(500)
        frames_by_label = {}
        for frame in page.frames:
            try:
                html = frame.content()
            except Exception:
                continue
            label = "main" if frame is page.main_frame else (frame.url or frame.name or "frame")
            fm = extract_form_map(html, field_patterns=field_patterns,
                                  ats_overrides=ats_overrides, frame=label, url=url)
            if fm["fields"]:
                frames_by_label[label] = frame
                maps.append(fm)
        # Enrich custom dropdowns with their live option labels.
        for fm in maps:
            for f in fm["fields"]:
                if f["type"] == "combobox" and f["selector"]:
                    frame = frames_by_label.get(f["frame"], page.main_frame)
                    f["options"] = _capture_combobox_options(frame, f["selector"])
    if not maps:
        return {"url": url, "ats": "generic", "fields": [],
                "unmapped_count": 0, "needs_answer_questions": []}
    return _merge_maps(maps, url)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", help="application page URL")
    ap.add_argument("--html-file", type=Path, help="parse cached HTML instead of fetching")
    ap.add_argument("--map", type=Path, default=_DEFAULT_MAP, help="field-map YAML")
    ap.add_argument("--profile-id", default=None, help="AdsPower profile id override")
    ap.add_argument("--output", type=Path, help="write the form map JSON here")
    ap.add_argument("--add-section", action="append", default=[], metavar="HINT=N",
                    help="before extracting, click the 'Add another <HINT>' control N "
                         "times to reveal repeated entries (e.g. education=1 work=3). "
                         "Repeatable.")
    ap.add_argument("--list-add-buttons", action="store_true",
                    help="diagnostic: open the page, print every 'Add another …' "
                         "candidate button text, and exit (use to pick --add-section hints)")
    args = ap.parse_args()

    # Apply on the OWN driver (real Chrome, home IP, no proxy) by default, independent
    # of scraping's JOBAPP_BROWSER_DRIVER. Harmless on the offline --html-file path.
    use_apply_driver(args.profile_id)

    if args.list_add_buttons:
        if not args.url:
            print("  error: --url is required for --list-add-buttons", file=sys.stderr)
            return 2
        with open_apply_browser(profile_id=args.profile_id) as page:
            page.goto(args.url, wait_until="load", timeout=60_000)
            settle(page)
            cands = page.locator("button, [role='button'], a")
            found = []
            for i in range(min(cands.count(), 300)):
                el = cands.nth(i)
                try:
                    if not el.is_visible():
                        continue
                    txt = (el.inner_text(timeout=1_000) or "").strip()
                except Exception:
                    continue
                if _ADD_SECTION_RE.search(txt.lower()) and not _SUBMIT_LIKE_RE.search(txt.lower()):
                    found.append(txt)
        print(f"  add-section candidate buttons ({len(found)}):", flush=True)
        for t in found:
            print(f"    - {t!r}", flush=True)
        return 0

    add_sections = _parse_add_sections(args.add_section)
    field_patterns, ats_overrides = load_field_patterns(args.map)

    if args.html_file:
        result = extract_form_map(args.html_file.read_text(encoding="utf-8"),
                                  field_patterns=field_patterns,
                                  ats_overrides=ats_overrides,
                                  url=str(args.html_file))
    elif args.url:
        result = fetch_form_map(args.url, field_patterns, ats_overrides,
                                profile_id=args.profile_id, add_sections=add_sections)
    else:
        print("  error: --url or --html-file is required", file=sys.stderr)
        return 2

    n = len(result["fields"])
    mapped = sum(1 for f in result["fields"] if f["canonical_key"])
    print(f"  {result['ats']} form — {n} field(s), {mapped} mapped, "
          f"{len(result['needs_answer_questions'])} need an answer", flush=True)
    for q in result["needs_answer_questions"]:
        print(f"    ? {q['question'][:90]}", flush=True)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    else:
        print(json.dumps(result, indent=2)[:2000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
