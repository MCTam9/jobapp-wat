"""Find the right inbox for each outreach target, from the firm's own website.

Deterministic and polite: plain HTTP with a normal user agent, a short list of
the pages that actually carry contact details, and a pause between requests. No
browser, no proxy, no anti-detect anything. This reads a public contact page the
way a person would; the scraping stack in tools/scraping/ exists for job boards
that fight back, and pointing it at a ten-person studio's website would be both
overkill and rude.

    python tools/outreach/find_contacts.py --input .tmp/outreach_targets.json --output .tmp/outreach_enriched.json
    python tools/outreach/find_contacts.py --company "Fairhaven Studio" --website https://fairhaven.example.com
    python tools/outreach/find_contacts.py --company X --website https://x.com --html-file page.html

WHICH ADDRESS WINS, and why it is not the obvious order. A named person beats
everything. But after that, `studio@` / `hello@` / `info@` outranks `careers@`
and `recruitment@`, which inverts what you would expect. At a ten-person
practice the generic inbox is read by a director, while the careers inbox is a
CV dump nobody opens between hires, and this channel exists precisely to reach
the person who can decide to create a role rather than the process that handles
advertised ones. For a big firm the ranking would be backwards, which is part of
why big firms are not on the target list.

A FETCH THAT FAILED IS NOT A FIRM WITH NO EMAIL. They are reported as separate
outcomes and counted separately. Conflating them is the Indeed lesson: a blocked
board that reports "0 results" looks exactly like a quiet one, and you act on the
wrong conclusion for a week.

`email:` in config/outreach.yaml always wins and skips the fetch entirely.

Exit 0 even with misses (a partial answer is still an answer); --require-all
promotes any miss to exit 1.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _cli import EXIT_NO, EXIT_OK, EXIT_USAGE, die, run  # noqa: E402
from _outreach import load_config, load_targets  # noqa: E402

# Addresses that are never a person to write to.
_JUNK_LOCAL = {"noreply", "no-reply", "donotreply", "do-not-reply", "postmaster",
               "abuse", "webmaster", "hostmaster", "mailer-daemon", "bounce",
               "unsubscribe", "privacy", "dpo", "gdpr", "legal", "accounts",
               "invoices", "invoice", "billing", "finance", "sales", "press",
               "media", "marketing", "newsletter", "subscribe", "support",
               "example", "your", "name", "email", "user", "test", "sentry"}
_JUNK_DOMAIN_BITS = ("example.com", "example.org", "domain.com", "yourdomain",
                     "sentry.io", "wixpress.com", "squarespace.com", "godaddy",
                     "schema.org", "w3.org", "sentry-next", "wordpress.com")

# The generic-but-read-by-a-human inboxes, best first within the tier.
_STUDIO_LOCAL = ("studio", "hello", "info", "mail", "enquiries", "enquiry",
                 "office", "contact", "admin", "practice", "team")
_CAREERS_LOCAL = ("careers", "career", "recruitment", "recruit", "jobs", "job",
                  "hr", "people", "work", "opportunities", "cv", "portfolio")

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

# "name [at] studio [dot] com" and friends. Small studios obfuscate constantly,
# and a scraper that only reads mailto: links misses most of them.
#
# The TLD group is multi-part on purpose: a bare ([A-Za-z]{2,}) captured "co" out
# of "fairhaven dot co.uk" and produced studio@fairhaven.co, a real-looking address at
# a domain that does not exist. Nearly every UK practice on this target list is
# .co.uk, so the truncated form would have been the COMMON case, and the failure
# is invisible until the bounce.
_OBFUSCATED = re.compile(
    r"([A-Za-z0-9._%+-]+)\s*(?:\[at\]|\(at\)|\{at\}|\s+at\s+)\s*"
    r"([A-Za-z0-9.-]+?)\s*(?:\[dot\]|\(dot\)|\{dot\}|\s+dot\s+)\s*"
    r"([A-Za-z]{2,}(?:\.[A-Za-z]{2,})*)",
    re.I)


def deobfuscate(text: str) -> list[str]:
    return [f"{a}@{b}.{c}" for a, b, c in _OBFUSCATED.findall(text or "")]


def is_junk(addr: str) -> bool:
    addr = addr.lower().strip()
    local, _, domain = addr.partition("@")
    if not domain or "." not in domain:
        return True
    if any(bit in domain for bit in _JUNK_DOMAIN_BITS):
        return True
    if local in _JUNK_LOCAL:
        return True
    # An image filename that happens to parse as an address, e.g.
    # "logo@2x.png" — common on retina assets, and a real nuisance.
    return domain.rsplit(".", 1)[-1].lower() in {
        "png", "jpg", "jpeg", "gif", "svg", "webp", "css", "js", "ico"}


def extract_emails(html: str) -> list[str]:
    """Every plausible address on a page: mailto: links, plain text, obfuscated.

    Order-preserving and de-duplicated, because position on a contact page is a
    weak but real signal, and re-sorting throws it away.
    """
    found: list[str] = []
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html or "", "html.parser")
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if href.lower().startswith("mailto:"):
                addr = href[7:].split("?")[0].strip()
                if addr:
                    found.append(addr)
        text = soup.get_text(" ")
    except Exception:                       # noqa: BLE001 — parser absent or bad HTML
        text = html or ""
        found += [m[7:].split("?")[0] for m in re.findall(r"mailto:[^\"'>\s]+", text)]

    found += _EMAIL_RE.findall(text)
    found += deobfuscate(text)

    seen, out = set(), []
    for addr in found:
        a = addr.strip().strip(".,;:").lower()
        if a and a not in seen and not is_junk(a):
            seen.add(a)
            out.append(a)
    return out


def _tier(addr: str, site_domain: str) -> tuple[int, int]:
    """(tier, position within tier). Lower sorts first."""
    local, _, domain = addr.partition("@")
    off_domain = bool(site_domain) and site_domain not in domain
    base = 100 if off_domain else 0     # an address on another domain is a last resort
    if local in _CAREERS_LOCAL:
        return (base + 3, _CAREERS_LOCAL.index(local))
    if local in _STUDIO_LOCAL:
        return (base + 2, _STUDIO_LOCAL.index(local))
    # Anything else is presumed to be a person: first.last@, initials, a name.
    return (base + 1, 0)


def rank_emails(emails: list[str], website: str = "") -> list[str]:
    """Best address first. Stable, so equal-tier addresses keep page order."""
    host = urlparse(website or "").hostname or ""
    site_domain = ".".join(host.lower().split(".")[-2:]) if host else ""
    return [a for _, a in sorted(
        ((_tier(a, site_domain), a) for a in emails),
        key=lambda pair: (pair[0][0], pair[0][1], emails.index(pair[1])))]


def contact_name(html: str, addr: str) -> str:
    """A person's name for a first.last@ address, when the page shows one.

    Deliberately shallow: it reads the address, not the page. Guessing a name off
    surrounding markup produced wrong ones, and a cold email that opens with the
    wrong name is worse than one that opens with none.
    """
    local = addr.partition("@")[0]
    if not re.fullmatch(r"[a-z]+[._][a-z]+", local):
        return ""
    parts = [p.capitalize() for p in re.split(r"[._]", local)]
    full = " ".join(parts)
    return full if full.lower() in (html or "").lower() else ""


# -------------------------------------------------------------------- I/O
def fetch(url: str, *, timeout: int, user_agent: str) -> tuple[str, str]:
    """(html, error). Exactly one is non-empty."""
    import requests
    try:
        r = requests.get(url, timeout=timeout, allow_redirects=True,
                         headers={"User-Agent": user_agent,
                                  "Accept": "text/html,application/xhtml+xml"})
    except Exception as e:                                        # noqa: BLE001
        return "", f"{type(e).__name__}: {str(e)[:120]}"
    if r.status_code >= 400:
        return "", f"HTTP {r.status_code}"
    if "html" not in r.headers.get("Content-Type", "").lower():
        return "", f"not HTML ({r.headers.get('Content-Type', '?')})"
    return r.text, ""


def enrich(target: dict, *, config: dict, html_file: Path | None = None) -> dict:
    """Return the target with `email`, `contact` and a `_contact` report attached."""
    out = dict(target)
    if str(target.get("email") or "").strip():
        out["_contact"] = {"outcome": "given", "candidates": [target["email"]]}
        return out

    scraper = config.get("scraper") or {}
    paths = scraper.get("contact_paths") or ["/", "/contact"]
    timeout = int(scraper.get("timeout", 15))
    delay = float(scraper.get("delay_seconds", 1.0))
    ua = scraper.get("user_agent") or "Mozilla/5.0"

    website = str(target.get("website") or "").strip()
    if html_file is not None:
        pages = [(str(html_file), html_file.read_text(encoding="utf-8", errors="ignore"), "")]
    elif not website:
        out["_contact"] = {"outcome": "no-website", "candidates": []}
        return out
    else:
        pages = []
        for i, path in enumerate(paths):
            url = urljoin(website if website.endswith("/") else website + "/",
                          path.lstrip("/"))
            if i:
                time.sleep(delay)
            html, err = fetch(url, timeout=timeout, user_agent=ua)
            pages.append((url, html, err))
            # Stop early once a page has yielded something usable: there is no
            # reason to pull eight pages off a small studio's server to confirm
            # an address already found on the first.
            if html and extract_emails(html):
                break

    candidates: list[str] = []
    html_all, errors = [], []
    for url, html, err in pages:
        if err:
            errors.append(f"{url}: {err}")
            continue
        html_all.append(html)
        for addr in extract_emails(html):
            if addr not in candidates:
                candidates.append(addr)

    if not candidates:
        # The distinction that matters: nothing found, versus nothing READ.
        reachable = any(not err for _, _, err in pages)
        out["_contact"] = {"outcome": "none-found" if reachable else "fetch-failed",
                           "candidates": [], "errors": errors}
        return out

    ranked = rank_emails(candidates, website)
    out["email"] = ranked[0]
    joined = "\n".join(html_all)
    name = contact_name(joined, ranked[0])
    if name and not str(out.get("contact") or "").strip():
        out["contact"] = name
    out["_contact"] = {"outcome": "found", "candidates": ranked, "errors": errors}
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--input", help="targets JSON from build_targets.py")
    ap.add_argument("--company", help="enrich a single target instead of --input")
    ap.add_argument("--website")
    ap.add_argument("--html-file", type=Path,
                    help="read this saved HTML instead of fetching (offline/tests)")
    ap.add_argument("--output", type=Path)
    ap.add_argument("--limit", type=int, help="stop after this many targets")
    ap.add_argument("--config", type=Path, help="default: config/outreach.yaml")
    ap.add_argument("--require-all", action="store_true",
                    help="exit 1 if any target ends without an address")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if bool(args.input) == bool(args.company):
        die("pass either --input <file> or --company <name>", EXIT_USAGE)

    config = load_config(args.config)
    if args.input:
        targets = load_targets(args.input)
    else:
        targets = [{"company": args.company, "website": args.website or ""}]
    if args.limit:
        targets = targets[:args.limit]

    # config/outreach.yaml's `email:` override wins over anything on the web.
    overrides = {}
    for firm in (config.get("firms") or []):
        if isinstance(firm, dict) and firm.get("email"):
            overrides[str(firm["name"]).strip().lower()] = firm["email"]

    results = []
    for t in targets:
        override = overrides.get(str(t.get("company") or "").strip().lower())
        if override:
            t = {**t, "email": override}
        results.append(enrich(t, config=config, html_file=args.html_file))

    tally: dict[str, int] = {}
    for r in results:
        outcome = (r.get("_contact") or {}).get("outcome", "?")
        tally[outcome] = tally.get(outcome, 0) + 1

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(results, indent=2), encoding="utf-8")
        print(f"  wrote {len(results)} target(s) -> {args.output}")
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for r in results:
            rep = r.get("_contact") or {}
            print(f"    {r.get('company'):<34} {r.get('email') or '-':<34} "
                  f"{rep.get('outcome')}")
        print("\n  " + ", ".join(f"{k}: {v}" for k, v in sorted(tally.items())))
        if tally.get("fetch-failed"):
            print(f"  note: {tally['fetch-failed']} site(s) could not be READ. That is "
                  f"not the same as having no address; check those by hand.")

    missing = [r for r in results if not str(r.get("email") or "").strip()]
    if missing and args.require_all:
        print(f"  FAIL: {len(missing)} target(s) with no address.")
        return EXIT_NO
    return EXIT_OK


if __name__ == "__main__":
    run(main)
