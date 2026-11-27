"""Capture a job's description into its package as JD.md, so it survives to interview.

WHY THIS EXISTS (2026-08-07). A tailored package held CV + CoverLetter and nothing
else. The JD they were written against lived only in ad-hoc `.tmp/` files
(`abound_jd.json`, `jd_wsp.json`, `jd_2ff82ef5-...json` — three naming conventions,
600+ files), which CLAUDE.md defines as disposable and regenerable. It is not
regenerable: listings close, and the boards worth re-fetching are Cloudflare-gated
(see the re-fetch warning in match_and_score.md). So by the time an interview was
booked, the employer's own asks — the thing to prepare against — were gone.

This tool also creates the package directory, which makes it the FIRST step of
tailor_application rather than an afterthought: the JD lands before the CV is
written, which is the order the work actually happens in.

JD.md is internal. It is never sent to an employer, and lint_application.py's
`_INTERNAL` deny-list already skips `jd`-named files, so the employer's own prose
is not gated for truth or AI-ness. It IS what the linter's JD-MATCH check reads by
default once it exists.

Refuses (exit 3) rather than writing a stub when the selected job carries no
`description`: an empty JD.md would satisfy the linter's presence gate while
holding nothing, which is worse than no file at all. A genuinely
description-less speculative application uses `lint_application.py
--allow-missing-jd` instead.

    python tools/generate/save_jd.py --input .tmp/shortlist_jd.json \
        --package output/1_pending/Company_Role --link https://example.com/job/1
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _cli import EXIT_OK, EXIT_REFUSED, die, run  # noqa: E402
from _jobio import load_jobs  # noqa: E402

JD_FILENAME = "JD.md"

# Header fields in render order. Company/position/link are always emitted (blank
# shows as "?" rather than vanishing, so a thin record looks thin); the rest are
# emitted only when the scrape actually captured them.
_OPTIONAL_FIELDS = [("source", "Source"), ("location", "Location"),
                    ("salary", "Salary"), ("posted", "Posted")]


def select_job(jobs: list[dict], link: str | None) -> dict:
    """Pick the one job to capture, refusing loudly on ambiguity.

    Silently taking jobs[0] from a multi-job file is how the wrong JD would end up
    filed under the right company, which is undetectable later.
    """
    if not jobs:
        die("--input holds no jobs", EXIT_REFUSED)
    if link:
        hits = [j for j in jobs if (j.get("link") or "").strip() == link.strip()]
        if not hits:
            die(f"no job in --input has link {link}", EXIT_REFUSED,
                fix="check the link against the tracker row, or drop --link if the "
                    "file holds exactly one job")
        if len(hits) > 1:
            die(f"{len(hits)} jobs in --input share link {link}", EXIT_REFUSED)
        return hits[0]
    if len(jobs) > 1:
        die(f"--input holds {len(jobs)} jobs; pass --link to say which one",
            EXIT_REFUSED,
            fix="python tools/generate/save_jd.py --input <file> --package <dir> "
                "--link <url>")
    return jobs[0]


def render_jd(job: dict, *, captured: str) -> str:
    """Metadata header + the description VERBATIM.

    Verbatim matters: the point of keeping it is to read what the employer actually
    asked for, so any cleanup here would be lying to a future interview prep.
    """
    position = (job.get("position") or job.get("title") or "?").strip()
    lines = [f"# {position}", ""]
    lines.append(f"**Company:** {(job.get('company') or '?').strip()}")
    lines.append(f"**Link:** {(job.get('link') or '?').strip()}")
    for key, label in _OPTIONAL_FIELDS:
        val = (job.get(key) or "").strip()
        if val:
            lines.append(f"**{label}:** {val}")
    lines.append(f"**Captured:** {captured}")
    lines += ["", "---", "", job["description"].strip(), ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--input", type=Path, required=True,
                    help="jobs JSON carrying the scraped `description`")
    ap.add_argument("--package", type=Path, required=True,
                    help="output/1_pending/<Company>_<Role>/ (created if absent)")
    ap.add_argument("--link", help="which job to capture, when --input holds several")
    args = ap.parse_args()

    jobs = load_jobs(args.input)
    job = select_job(jobs, args.link)

    if not (job.get("description") or "").strip():
        die(f"{(job.get('company') or '?')}: the selected job has no `description`, "
            f"so there is no JD to save", EXIT_REFUSED,
            fix="fetch it first: python tools/scraping/job_scrape_listing.py "
                "--input <stubs> --output <file>")

    args.package.mkdir(parents=True, exist_ok=True)
    out = args.package / JD_FILENAME
    out.write_text(render_jd(job, captured=date.today().isoformat()), encoding="utf-8")
    print(f"  wrote {out}  ({len(job['description'].strip())} chars of JD)")
    return EXIT_OK


if __name__ == "__main__":
    run(main)
