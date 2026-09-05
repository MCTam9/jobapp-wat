"""doctor — whole-pipeline readiness check for a new (or returning) user.

Where preflight_check.py gates a *live scrape* (browser egress on the active
driver), this validates that the WHOLE setup described in SETUP.md is actually
done, so a new user finds a missing step now instead of three phases downstream.
It is the deterministic counterpart to SETUP.md's prose: every onboarding step
gets a machine check with the exact fix printed on failure.

Checks (✅ pass / ❌ required-fail / ⚠️ warn-only):
  1. Python deps importable           (requirements.txt installed)
  2. .env present                     (copied from .env.example)
  3. Google service-account key       (GOOGLE_APPLICATION_CREDENTIALS valid JSON;
                                        prints client_email to share the sheet with)
  4. Tracker sheet id set             (JOB_TRACKER_SHEET_ID non-empty)
  5. Tracker sheet reachable + shared (reads the header; 403 ⇒ not shared)  [network]
  6. Profile is yours, not the sample (profile/master_profile.json present, real,
                                        and has the schema's required fields)
  7. data/profile/ populated          (warn — input to build_master_profile)
  8. config/search.yaml valid         (warn — copied from the sample and edited?)
  9. Browser driver configured        (warn — driver-aware: proxy needs JOBAPP_PROXY,
                                        adspower needs its creds; run preflight --live)
 10. application_answers.json is yours (warn — only the auto-apply form-fill leg
                                        needs it; ships as a redacted sample)
 12. Leak gate armed                 (warn — denylist + git hooks, so the repo
                                      can be published; see tools/leakcheck.py)
 11. Gmail drafting authorised       (warn — Phase 7 outreach only. A SECOND
                                        Google sign-in, as you: the tracker's
                                        service account has no mailbox)

Exit code: 0 if all REQUIRED checks pass, 1 otherwise — CI/agents can gate on it.
Secrets are never printed; client_email is an address, not a secret.

    python tools/doctor.py            # human-readable scorecard
    python tools/doctor.py --json     # machine-readable
    python tools/doctor.py --no-net   # skip the sheet round-trip (offline)
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

_REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO_ROOT / "tools"))
load_dotenv(_REPO_ROOT / ".env")

# Profile required fields, mirrored from tools/_schemas/profile.json so we don't
# pull in a jsonschema dependency just for a presence check.
_PROFILE_REQUIRED = ["name", "tracks", "summary", "skills", "experience", "keywords"]
# Markers that a master_profile.json is still the shipped placeholder.
_SAMPLE_MARKERS = ("_comment", )
_SAMPLE_NAMES = ("Sample Candidate", )


def _check(name, ok, required, detail, fix=""):
    return {"name": name, "ok": ok, "required": required, "detail": detail, "fix": fix}


def check_deps() -> dict:
    """Every third-party module the pipeline imports (from requirements.txt)."""
    mods = {
        "dotenv": "python-dotenv", "yaml": "pyyaml", "playwright": "playwright",
        "patchright": "patchright", "bs4": "beautifulsoup4", "requests": "requests",
        "pdfplumber": "pdfplumber", "docx": "python-docx", "yake": "yake",
        "googleapiclient": "google-api-python-client", "google.auth": "google-auth",
    }
    missing = []
    for mod, pkg in mods.items():
        try:
            __import__(mod)
        except Exception:
            missing.append(pkg)
    ok = not missing
    return _check(
        "Python deps importable", ok, True,
        "all requirements present" if ok else f"missing: {', '.join(sorted(missing))}",
        "" if ok else "run: pip install -r requirements.txt && "
                      "playwright install chromium && patchright install chromium",
    )


def check_env_file() -> dict:
    p = _REPO_ROOT / ".env"
    ok = p.exists()
    return _check(
        ".env present", ok, True,
        "found" if ok else ".env not found (only .env.example is committed)",
        "" if ok else "run: cp .env.example .env  then fill in the blanks",
    )


def check_google_key() -> dict:
    name = "Google service-account key"
    raw = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
    if not raw:
        return _check(name, False, True, "GOOGLE_APPLICATION_CREDENTIALS empty in .env",
                      "set it to the service-account JSON path (default: credentials.json)")
    p = Path(raw)
    if not p.is_absolute():
        p = _REPO_ROOT / p
    if not p.exists():
        return _check(name, False, True, f"key file not found at {p}",
                      "create a service-account JSON key (SETUP.md §3) and save it there")
    try:
        data = json.loads(p.read_text())
    except Exception as e:
        return _check(name, False, True, f"key file is not valid JSON: {e}",
                      "re-download the service-account key from Google Cloud")
    if data.get("type") != "service_account" or "client_email" not in data:
        return _check(name, False, True, "JSON is not a service-account key (no client_email)",
                      "download a SERVICE ACCOUNT key, not an OAuth client secret")
    return _check(name, True, True,
                  f"valid — share the tracker sheet (Editor) with: {data['client_email']}")


def check_sheet_id() -> dict:
    sid = os.environ.get("JOB_TRACKER_SHEET_ID", "").strip()
    ok = bool(sid)
    return _check(
        "Tracker sheet id set", ok, True,
        "JOB_TRACKER_SHEET_ID present" if ok else "JOB_TRACKER_SHEET_ID empty in .env",
        "" if ok else "create a Google Sheet; put the id from its URL (/d/<ID>/edit) in .env",
    )


def check_sheet_reachable(no_net: bool) -> dict:
    name = "Tracker sheet reachable + shared"
    if no_net:
        return _check(name, True, False, "skipped (--no-net)")
    sid = os.environ.get("JOB_TRACKER_SHEET_ID", "").strip()
    if not sid:
        return _check(name, False, False, "skipped — no sheet id (fix the check above first)")
    try:
        import _sheets  # lazy: needs google libs + a valid key
        svc = _sheets.get_sheets_service()
        tab = _sheets.DEFAULT_TAB
        resp = (svc.spreadsheets().values()
                .get(spreadsheetId=sid, range=f"{tab}!1:1").execute())
        header = resp.get("values", [[]])
        header = header[0] if header else []
        expected = _sheets.build_header()
        if header == expected:
            return _check(name, True, True, f"reachable; '{tab}' header matches the schema")
        if not header:
            return _check(name, False, True, f"reachable but '{tab}' has no header row",
                          "seed the header: see SETUP.md §2 (build_header / ensure_header)")
        return _check(name, False, True,
                      f"reachable but '{tab}' header differs from the schema",
                      "re-seed the header or fix the tab to match tools/_sheets.py COLUMNS")
    except Exception as e:  # noqa: BLE001 — turn any API failure into a clean line
        msg = str(e)
        if "403" in msg or "permission" in msg.lower() or "PERMISSION_DENIED" in msg:
            return _check(name, False, True, "403 — sheet not shared with the service account",
                          "share the sheet (Editor) with the key's client_email (see check above)")
        if "404" in msg:
            return _check(name, False, True, "404 — sheet id not found",
                          "check JOB_TRACKER_SHEET_ID is the id from the sheet URL")
        return _check(name, False, True, f"could not reach the sheet: {msg[:140]}",
                      "verify the key, sheet id, and that the Sheets API is enabled")


def check_profile(no_net: bool) -> dict:
    name = "Profile is yours (not the sample)"
    real = _REPO_ROOT / "profile" / "master_profile.json"
    if not real.exists():
        return _check(name, False, True, "profile/master_profile.json does not exist",
                      "run the build_master_profile workflow (drop CVs in data/profile/ first)")
    try:
        data = json.loads(real.read_text())
    except Exception as e:
        return _check(name, False, True, f"master_profile.json is not valid JSON: {e}",
                      "re-run build_master_profile or fix the JSON by hand")
    if any(m in data for m in _SAMPLE_MARKERS) or data.get("name") in _SAMPLE_NAMES:
        return _check(name, False, True, "still the redacted placeholder (Sample Candidate)",
                      "run build_master_profile to synthesise YOUR profile from data/profile/")
    missing = [f for f in _PROFILE_REQUIRED if not data.get(f)]
    if missing:
        return _check(name, False, True, f"missing required fields: {', '.join(missing)}",
                      "re-run build_master_profile; required: " + ", ".join(_PROFILE_REQUIRED))
    n_exp = len(data.get("experience", []))
    n_kw = len(data.get("keywords", []))
    return _check(name, True, True, f"real profile present ({n_exp} roles, {n_kw} keywords)")


def check_profile_inputs() -> dict:
    name = "data/profile/ populated"
    d = _REPO_ROOT / "data" / "profile"
    files = [p for p in d.glob("*") if p.is_file() and p.suffix.lower() in (".pdf", ".docx")] if d.exists() else []
    ok = bool(files)
    return _check(
        name, ok, False,
        f"{len(files)} CV/doc(s) present" if ok else "no .pdf/.docx in data/profile/",
        "" if ok else "drop your real CVs here so build_master_profile has source text",
    )


def check_search_yaml() -> dict:
    name = "config/search.yaml valid"
    p = _REPO_ROOT / "config" / "search.yaml"
    if not p.exists():
        return _check(name, False, False, "config/search.yaml missing",
                      "cp config/search.sample.yaml config/search.yaml — the real "
                      "file is gitignored because your targets are your data")
    try:
        import yaml
        cfg = yaml.safe_load(p.read_text()) or {}
    except Exception as e:
        return _check(name, False, False, f"does not parse: {e}", "fix the YAML syntax")
    missing = [k for k in ("searches", "boards", "filters") if k not in cfg]
    if missing:
        return _check(name, False, False, f"missing keys: {', '.join(missing)}",
                      "see config/search.sample.yaml for the expected shape")
    n = len(cfg.get("searches") or [])
    # The sample ships three illustrative queries. Saying "you may still be on the
    # sample" beats the old wording, which claimed the file held someone else's
    # targets — it no longer can, because the real one is never committed.
    hint = " (still the 3 sample queries?)" if n <= 3 else ""
    return _check(name, True, False,
                  f"{n} searches configured{hint}",
                  "edit searches/instagram_accounts/filters to your own roles & locations")


def check_browser_driver() -> dict:
    """Driver-aware browser readiness (warn-only — only the scrape/apply legs need
    a browser). Mirrors _browser._select_driver: proxy (default) | adspower | direct.
    Kept in sync with tools/_browser.py and tools/scraping/preflight_check.py."""
    name = "Browser for scraping/applying"
    live = "live check: python tools/scraping/preflight_check.py --live"
    driver = (os.environ.get("JOBAPP_BROWSER_DRIVER") or "").strip().lower()
    if driver not in ("proxy", "adspower", "direct", "own"):
        driver = "adspower" if os.environ.get("ADSPOWER_JOBAPP_PROFILE_ID") else "direct"

    if driver == "own":
        return _check(name, True, False,
                      "own driver — real Chrome on your home IP, no proxy (the apply path; "
                      "removes reCAPTCHA/Turnstile's VPN/proxy flag at submit)")

    if driver == "proxy":
        proxy = (os.environ.get("JOBAPP_PROXY") or "").strip()
        host = (os.environ.get("JOBAPP_PROXY_HOST") or "").strip()
        if proxy or host:
            return _check(name, True, False, f"proxy driver — proxy configured. {live}")
        return _check(name, False, False,
                      "proxy driver selected but JOBAPP_PROXY is empty",
                      "add a residential proxy to .env: JOBAPP_PROXY='host:port:user:pass'")

    if driver == "adspower":
        key = os.environ.get("ADSPOWER_API_KEY", "").strip()
        pid = os.environ.get("ADSPOWER_JOBAPP_PROFILE_ID", "").strip()
        missing = [n for n, v in (("ADSPOWER_API_KEY", key),
                                  ("ADSPOWER_JOBAPP_PROFILE_ID", pid)) if not v]
        if missing:
            return _check(name, False, False,
                          f"adspower driver but missing: {', '.join(missing)} (needs a PAID AdsPower plan)",
                          "fill them in .env — or switch to JOBAPP_BROWSER_DRIVER=proxy (recommended)")
        return _check(name, True, False, f"adspower driver — creds present. {live}")

    return _check(name, False, False,
                  "no browser configured (direct/offline) — live scrape & apply will be blocked",
                  "set JOBAPP_BROWSER_DRIVER=proxy and JOBAPP_PROXY='host:port:user:pass' in .env")


def check_application_answers() -> dict:
    """The recurring form answers (address, links, salary, sponsorship, EEO) the
    auto-apply form-fill leg types into application forms. Warn-only: only Phase 6
    (fill_application) needs it. Ships as a redacted sample."""
    name = "application_answers is yours"
    real = _REPO_ROOT / "profile" / "application_answers.json"
    if not real.exists():
        return _check(name, False, False, "profile/application_answers.json not found",
                      "cp profile/application_answers.sample.json profile/application_answers.json "
                      "and fill in your real address/links/salary (needed for fill_application)")
    try:
        data = json.loads(real.read_text())
    except Exception as e:
        return _check(name, False, False, f"application_answers.json is not valid JSON: {e}",
                      "fix the JSON, or re-copy from application_answers.sample.json")
    ident = data.get("identity", {}) or {}
    contact = data.get("contact", {}) or {}
    if ident.get("first_name") == "First" or contact.get("email") == "you@example.com":
        return _check(name, False, False, "still the redacted sample placeholder",
                      "edit profile/application_answers.json with your real values")
    return _check(name, True, False, "real form answers present")


def check_gmail_outreach() -> dict:
    """Gmail drafting for Phase 7. Warn-only: everything except the outreach
    workflow works without it.

    Worth its own line because the failure is confusing rather than obvious. The
    tracker already authenticates to Google, so "Google works" is true and
    misleading: Sheets uses a service-account key, and a service account has no
    mailbox, so drafting needs a SECOND sign-in as the user themselves. Without this
    check the first symptom is create_draft.py failing at the end of a batch of
    written emails, which is the worst possible moment to discover it.
    """
    name = "Gmail drafting (outreach)"
    client = _REPO_ROOT / (os.environ.get("GMAIL_OAUTH_CLIENT_FILE") or "oauth_client.json")
    token = _REPO_ROOT / (os.environ.get("GMAIL_TOKEN_FILE") or "token.json")
    fix = ("enable the Gmail API in the same Google Cloud project, create an "
           "OAuth client ID of type 'Desktop app', save it as oauth_client.json, "
           "then run: python tools/outreach/gmail_auth.py --consent")
    try:
        import google_auth_oauthlib  # noqa: F401
    except ImportError:
        return _check(name, False, False, "google-auth-oauthlib not installed",
                      "pip install -r requirements.txt")
    if not client.exists():
        return _check(name, False, False, f"no OAuth client file at {client.name}", fix)
    if not token.exists():
        return _check(name, False, False, "not consented yet (no token)",
                      "python tools/outreach/gmail_auth.py --consent")
    return _check(name, True, False, "consented; drafts only (no tool can send)")


def check_leak_gate() -> dict:
    """Is the publish gate actually armed? Warn-only: a contributor's clone has no
    denylist and must still pass, but the OWNER must never be silently unprotected,
    which is why 'unconfigured' is reported rather than treated as clean."""
    name = "Leak gate armed (publishing)"
    fix = ("write terms to ~/.config/jobapp/denylist.txt — outside the repo, one "
           "per line; then: git config core.hooksPath .githooks")
    try:
        sys.path.insert(0, str(_REPO_ROOT / "tools"))
        from leakcheck import denylist_path
    except Exception as e:  # pragma: no cover - import guard
        return _check(name, False, False, f"leakcheck unavailable: {e}", fix)
    dl = denylist_path()
    if dl is None:
        return _check(name, False, False,
                      "no denylist configured — identifier scan is SKIPPED, not passing",
                      fix)
    hooks = subprocess.run(["git", "config", "--get", "core.hooksPath"],
                           cwd=_REPO_ROOT, capture_output=True, text=True).stdout.strip()
    if hooks != ".githooks":
        return _check(name, False, False,
                      "denylist present, but git hooks are not installed",
                      "git config core.hooksPath .githooks")
    return _check(name, True, False, "denylist resolved and git hooks installed",
                  "verify with: python tools/leakcheck.py --tree --require-denylist")


def run_checks(*, no_net: bool) -> list[dict]:
    return [
        check_deps(),
        check_env_file(),
        check_google_key(),
        check_sheet_id(),
        check_sheet_reachable(no_net),
        check_profile(no_net),
        check_profile_inputs(),
        check_search_yaml(),
        check_browser_driver(),
        check_application_answers(),
        check_gmail_outreach(),
        check_leak_gate(),
    ]


def main() -> int:
    ap = argparse.ArgumentParser(description="Whole-pipeline readiness check (SETUP.md).")
    ap.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    ap.add_argument("--no-net", action="store_true", help="skip the sheet round-trip (offline)")
    args = ap.parse_args()

    results = run_checks(no_net=args.no_net)
    required_fail = [r for r in results if r["required"] and not r["ok"]]
    warns = [r for r in results if not r["required"] and not r["ok"]]
    gate_ok = not required_fail
    n_ok = sum(1 for r in results if r["ok"])

    if args.json:
        print(json.dumps({"ok": gate_ok, "passed": n_ok, "total": len(results),
                          "checks": results}, indent=2))
        return 0 if gate_ok else 1

    print("doctor — JobApp setup readiness\n" + "=" * 44)
    for r in results:
        mark = "✅" if r["ok"] else ("❌" if r["required"] else "⚠️ ")
        tag = "" if r["required"] else "  (warn-only)"
        print(f"{mark} {r['name']}{tag}\n     {r['detail']}")
        if not r["ok"] and r["fix"]:
            print(f"     ↳ fix: {r['fix']}")
    print("=" * 44)
    print(f"{n_ok}/{len(results)} checks passing.")
    if gate_ok:
        msg = "READY — required checks passed. Run the pipeline (see SETUP.md / workflows/README.md)."
        if warns:
            msg += f" {len(warns)} warning(s) above are optional but worth clearing."
        print(msg)
    else:
        print(f"NOT READY — {len(required_fail)} required check(s) failed. Fix the ❌ lines above.")
    return 0 if gate_ok else 1


if __name__ == "__main__":
    sys.exit(main())
