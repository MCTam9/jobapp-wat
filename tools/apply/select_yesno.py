#!/usr/bin/env python3
"""select_yesno.py — answer custom-rendered Yes/No questions on a live apply form.

The native fillers (form_fill_fields / form_autofill_live) map <select>, radios,
and comboboxes, but many ATSs (Ashby and others) render a Yes/No question as a
segmented pair of buttons or role=checkbox/radio elements whose accessible label
is just "Yes"/"No". The question text ("Are you authorized to work…") never
attaches to the control, so the value can't be matched and the field is left in
`unmatched`. This tool attaches to the running apply session over CDP, finds each
Yes/No GROUP together with its question text, and clicks the requested option.

SAFETY (never submits, never navigates):
  - only clicks an element whose trimmed text is exactly the requested Yes/No,
  - never an element whose text is submit/next/apply-like (_SUBMIT_LIKE_RE),
  - re-reads the element's text immediately before clicking,
  - asserts the page URL is unchanged after each click (raises if it navigated).
  No Enter key, no form submission, no wizard advance.

Usage:
    # dry-run: list every detected Yes/No question + its options (clicks nothing)
    python tools/apply/select_yesno.py --cdp-port 9222 --dry-run

    # answer them — answers JSON maps a QUESTION SUBSTRING (lowercased) -> Yes|No,
    # either flat {"authorized to work": "Yes", ...} or under a "yes_no" key.
    python tools/apply/select_yesno.py --cdp-port 9222 --answers .tmp/yesno.json
"""
import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _browser import (_DEFAULT_CDP_PORT, _SUBMIT_LIKE_RE,  # noqa: E402
                      attach_apply_session)

# Find Yes/No groups. For each clickable element whose text is exactly Yes/No,
# climb to the smallest ancestor that holds exactly one Yes and one No option
# (the question's control group), tag both options with data-jobapp-yn, and
# return the group's full text so the caller can substring-match the question.
_YN_SCAN_JS = r"""
() => {
  const YN = /^(yes|no)$/i;
  const clean = s => (s || '').replace(/\s+/g,' ').trim();
  // Collect every element, PIERCING open shadow roots (Ashby renders the form in
  // shadow DOM, which document.querySelectorAll cannot see).
  const acc = [];
  (function deep(root){
    let els; try { els = root.querySelectorAll('*'); } catch(e){ return; }
    for (const el of els){ acc.push(el); if (el.shadowRoot) deep(el.shadowRoot); }
  })(document);
  // Shadow-aware ancestry (parentElement stops at a shadow boundary; step to host).
  const up = n => n.parentElement || (n.getRootNode() instanceof ShadowRoot ? n.getRootNode().host : null);
  const within = (c, el) => { let n = el; while (n){ if (n === c) return true; n = up(n); } return false; };
  // ACCESSIBLE NAME of a control: Ashby Yes/No inputs carry no innerText — the
  // visible "Yes"/"No" comes from an aria-label, associated/wrapping label, value,
  // or a preceding sibling text node.
  function accName(el){
    const it = clean(el.innerText || el.textContent);
    if (YN.test(it)) return it.toLowerCase();
    const al = el.getAttribute('aria-label'); if (al && YN.test(clean(al))) return clean(al).toLowerCase();
    try { if (el.labels && el.labels.length){
      const lt = clean(Array.from(el.labels).map(l=>l.textContent).join(' '));
      if (YN.test(lt)) return lt.toLowerCase();
    }} catch(e){}
    const wl = el.closest && el.closest('label');
    if (wl){ const lt = clean(wl.textContent); if (YN.test(lt)) return lt.toLowerCase(); }
    const v = el.getAttribute('value'); if (v && YN.test(clean(v))) return clean(v).toLowerCase();
    const ttl = el.getAttribute('title'); if (ttl && YN.test(clean(ttl))) return clean(ttl).toLowerCase();
    let p = el.previousElementSibling;
    while (p){ const t = clean(p.textContent); if (t){ return YN.test(t) ? t.toLowerCase() : ''; } p = p.previousElementSibling; }
    return '';
  }
  const isCtrl = el => {
    const tag = el.tagName.toLowerCase();
    const role = (el.getAttribute('role')||'').toLowerCase();
    const type = (el.getAttribute('type')||'').toLowerCase();
    return (tag==='input' && (type==='checkbox'||type==='radio')) ||
           role==='checkbox' || role==='radio' || role==='button' ||
           tag==='button' || tag==='label' || tag==='a';
  };
  let cand = acc.filter(isCtrl).map(el => ({el, name: accName(el)})).filter(c => c.name);
  // keep the INNERMOST control per option (a <label>Yes<input></label> resolves
  // both label and input to "yes"; count once).
  cand = cand.filter(c => !cand.some(o => o.el !== c.el && within(c.el, o.el)));
  const used = new Set();
  const groups = [];
  let gid = 0;
  for (const c of cand) {
    if (used.has(c.el)) continue;
    let node = c.el, container = null, yesC = null, noC = null;
    for (let i = 0; i < 8 && node; i++) {
      const opts = cand.filter(o => within(node, o.el));
      const yes = opts.filter(o => o.name === 'yes');
      const no  = opts.filter(o => o.name === 'no');
      if (yes.length === 1 && no.length === 1) { container = node; yesC = yes[0]; noC = no[0]; break; }
      node = up(node);
    }
    if (!container || used.has(yesC.el) || used.has(noC.el)) continue;
    used.add(yesC.el); used.add(noC.el);
    gid++;
    yesC.el.setAttribute('data-jobapp-yn', gid + ':yes');
    noC.el.setAttribute('data-jobapp-yn', gid + ':no');
    groups.push({ gid, question: clean(container.innerText || container.textContent).slice(0, 400) });
  }
  return groups;
}
"""


def scan_groups(page) -> list[dict]:
    """Scan EVERY frame (the Ashby application form is embedded in an iframe, not
    the top document), tagging Yes/No controls per frame. Returns groups carrying
    their live frame handle so the click drives the right frame."""
    groups = []
    for fr in page.frames:
        try:
            found = fr.evaluate(_YN_SCAN_JS) or []
        except Exception:
            continue
        for g in found:
            groups.append({"frame": fr, "gid": g["gid"], "question": g["question"]})
    return groups


def _load_answers(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and "yes_no" in data and isinstance(data["yes_no"], dict):
        data = data["yes_no"]
    out = {}
    for q, v in data.items():
        v = str(v).strip().lower()
        if v in ("yes", "no"):
            out[q.strip().lower()] = v
    return out


def _click_option(frame, gid: int, value: str) -> None:
    """Click the tagged Yes/No option in its frame. The scan only tagged controls
    whose accessible name is exactly Yes/No, so the tag is trusted; we still refuse
    a submit-typed input and assert the page URL is unchanged after the click."""
    page = frame.page
    loc = frame.locator(f'[data-jobapp-yn="{gid}:{value}"]').first
    itype = (loc.get_attribute("type", timeout=4_000) or "").lower()
    if itype in ("submit", "image", "reset"):        # never a submit control
        raise RuntimeError(f"refusing to click a {itype!r}-typed control")
    label = (loc.get_attribute("aria-label", timeout=2_000)
             or (loc.inner_text(timeout=2_000) or "")).strip().lower()
    if label and _SUBMIT_LIKE_RE.search(label):
        raise RuntimeError(f"refusing to click submit-like element {label!r}")
    before = page.url
    try:
        loc.scroll_into_view_if_needed(timeout=4_000)
        loc.hover(timeout=3_000)
        page.wait_for_timeout(int(random.uniform(80, 200)))
    except Exception:
        pass
    loc.click(timeout=8_000)                          # never presses Enter
    page.wait_for_timeout(int(random.uniform(120, 300)))
    if page.url != before:
        raise RuntimeError("URL changed after click — aborting (must not navigate/submit)")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cdp-port", type=int, default=_DEFAULT_CDP_PORT,
                    help="CDP port of the running apply session (apply_session.py)")
    ap.add_argument("--url-contains", default=None,
                    help="attach to the page whose URL contains this substring")
    ap.add_argument("--answers", type=Path,
                    help="JSON: question-substring -> Yes|No (flat or under 'yes_no')")
    ap.add_argument("--dry-run", action="store_true",
                    help="list detected Yes/No questions + options, click nothing")
    args = ap.parse_args()

    answers = _load_answers(args.answers) if args.answers else {}

    with attach_apply_session(cdp_port=args.cdp_port, url_contains=args.url_contains) as page:
        print(f"  attached: {page.url}", flush=True)
        groups = scan_groups(page)
        print(f"  detected {len(groups)} Yes/No question group(s)\n", flush=True)
        for g in groups:
            print(f"    [{g['gid']}] Yes / No — {g['question'][:90]}", flush=True)

        if args.dry_run or not answers:
            if not answers and not args.dry_run:
                print("\n  no --answers given; nothing to click.", flush=True)
            else:
                print("\n  dry-run: clicked nothing.", flush=True)
            return 0

        print("", flush=True)
        done, unmatched = 0, []
        used_gids = set()
        for sub, val in answers.items():
            match = next((g for g in groups
                          if (id(g["frame"]), g["gid"]) not in used_gids
                          and sub in g["question"].lower()), None)
            if not match:
                unmatched.append(sub)
                print(f"  ? no group matched {sub!r}", flush=True)
                continue
            try:
                _click_option(match["frame"], match["gid"], val)
                used_gids.add((id(match["frame"]), match["gid"]))
                done += 1
                print(f"  ✓ {val.upper():3} — {match['question'][:70]}", flush=True)
            except Exception as e:
                unmatched.append(sub)
                print(f"  ✗ {sub!r}: {str(e).splitlines()[0]}", flush=True)
        print(f"\n  answered {done}/{len(answers)} Yes/No question(s); "
              f"{len(unmatched)} unresolved. Review the window and submit yourself.",
              flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
