"""Show what JobApp work is running right now, and how far along it is.

Claude Code's VS Code extension has NO background-task UI (verified 2026-08-08
against the docs: "visibility for background tasks is limited compared to the
CLI"), and `/tasks` is CLI-only. So when the agent backgrounds a long scrape the
user has no supported way to see whether it is progressing, stuck, or dead.

This closes that gap from the repo side rather than the editor side: it reads the
two things that are always true regardless of which UI is in use — the OS process
table, and the log files the tools write.

    python tools/bg_status.py            # one snapshot
    python tools/bg_status.py --watch    # refresh every 5s until Ctrl-C
    python tools/bg_status.py --watch --interval 15

A log counts as STALLED if it has not been written to for `--stall-after` seconds
(default 180) while its process is still alive: that is the signature of a fetch
hanging on a challenge page, which otherwise looks identical to "still working".
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_TMP = _REPO_ROOT / ".tmp"

# A JobApp tool process = python running something under tools/. The `ps` output
# also contains the shell wrapper Claude Code uses, which quotes the same string,
# so match the python invocation specifically.
_PROC_RE = re.compile(r"(?:python[\d.]*|Python)\s+(tools/[\w/]+\.py)(.*)$")
# "[12/112] Some Role @ Some Co — 2027 chars" → progress we can render as a bar.
_PROGRESS_RE = re.compile(r"\[(\d+)\s*/\s*(\d+)\]")
# Tail lines that mean the run ENDED (cleanly or not), so it must not be reported
# as stalled. Kept literal: these are the closing lines the tools actually print.
_DONE_RE = re.compile(r"-COMPLETE\b|\bbatch:\s*\d+/\d+|^\s*wrote\b|^\s*→|\bPASS\b|\bFAIL\b"
                      r"|unique job\(s\)|rows? updated|moved \d+ package", re.I)


def _ps_lines() -> list[str]:
    try:
        out = subprocess.run(["ps", "-eo", "pid,etime,command"],
                             capture_output=True, text=True, timeout=10)
        return out.stdout.splitlines()
    except Exception:
        return []


def running_tools() -> list[dict]:
    """Every live `python tools/*.py` process, with elapsed time and a short arg
    summary. Excludes this status tool itself so it never reports on itself."""
    found = []
    for line in _ps_lines():
        m = _PROC_RE.search(line)
        if not m:
            continue
        script = m.group(1)
        if script.endswith("bg_status.py"):
            continue
        parts = line.split(None, 2)
        if len(parts) < 3:
            continue
        pid, etime = parts[0], parts[1]
        args = m.group(2).strip()
        # Keep the informative flags, drop the noise.
        keep = re.findall(r"--(?:query|company|row|status|input|output|url|platform)"
                          r"(?:[= ]\S+)?", args)
        found.append({"pid": pid, "etime": etime, "script": script,
                      "args": " ".join(keep)[:70]})
    return found


def recent_logs(limit: int = 8, max_age_h: float = 12.0) -> list[dict]:
    """The most recently touched .tmp/*.log files, with their tail line and
    progress if the tool emits an [n/N] counter."""
    if not _TMP.is_dir():
        return []
    now = time.time()
    logs = []
    for p in _TMP.glob("*.log"):
        try:
            st = p.stat()
        except OSError:
            continue
        age = now - st.st_mtime
        if age > max_age_h * 3600:
            continue
        try:
            lines = [ln.rstrip() for ln in
                     p.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
        except OSError:
            continue
        tail = lines[-1] if lines else "(empty)"
        done = total = None
        for ln in reversed(lines[-40:]):
            m = _PROGRESS_RE.search(ln)
            if m:
                done, total = int(m.group(1)), int(m.group(2))
                break
        # Only an EXPLICIT completion marker means done. A full progress bar does
        # not: job_scrape_listing prints [63/63] at the end of pass 1 and then runs
        # a whole second pass retrying challenged listings, so "63/63" was reported
        # as finished while ~an hour of work remained. Reaching the last item is not
        # the same as having no work left.
        finished = bool(_DONE_RE.search(tail))
        logs.append({"path": p, "age": age, "tail": tail, "finished": finished,
                     "done": done, "total": total, "size": st.st_size})
    logs.sort(key=lambda d: d["age"])
    return logs[:limit]


def _fmt_age(sec: float) -> str:
    if sec < 60:
        return f"{int(sec)}s ago"
    if sec < 3600:
        return f"{int(sec // 60)}m ago"
    return f"{sec / 3600:.1f}h ago"


def _bar(done: int, total: int, width: int = 24) -> str:
    filled = int(width * done / total) if total else 0
    pct = 100 * done / total if total else 0
    return f"[{'#' * filled}{'.' * (width - filled)}] {done}/{total} ({pct:.0f}%)"


def render(stall_after: float) -> str:
    procs, logs = running_tools(), recent_logs()
    out = [f"JobApp background status  ·  {time.strftime('%H:%M:%S')}",
           "=" * 66, ""]

    out.append(f"RUNNING TOOLS ({len(procs)})")
    if not procs:
        out.append("  (nothing running)")
    for p in procs:
        out.append(f"  pid {p['pid']:>6}  {p['etime']:>9}  {p['script']}")
        if p["args"]:
            out.append(f"  {'':>6}  {'':>9}  {p['args']}")
    out.append("")

    out.append(f"RECENT LOGS ({len(logs)})")
    if not logs:
        out.append("  (none in the last 12h)")
    for lg in logs:
        # A FINISHED run is not a stalled one. Without this, every completed log
        # older than the threshold screamed STALLED for the rest of the session —
        # a false alarm is worse than no alarm, because it trains you to ignore it.
        stalled = (not lg["finished"]) and lg["age"] > stall_after and procs
        flag = "  <-- STALLED?" if stalled else ("  done" if lg["finished"] else "")
        out.append(f"  {lg['path'].name}  ({_fmt_age(lg['age'])}){flag}")
        if lg["done"] is not None:
            out.append(f"      {_bar(lg['done'], lg['total'])}")
        out.append(f"      {lg['tail'][:88]}")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--watch", action="store_true", help="refresh until Ctrl-C")
    ap.add_argument("--interval", type=float, default=5.0, help="seconds between refreshes")
    ap.add_argument("--stall-after", type=float, default=180.0,
                    help="flag a log untouched for this many seconds while a tool runs")
    args = ap.parse_args()

    if not args.watch:
        print(render(args.stall_after))
        return 0
    try:
        while True:
            os.system("clear")
            print(render(args.stall_after))
            print("\n(Ctrl-C to stop)")
            time.sleep(max(1.0, args.interval))
    except KeyboardInterrupt:
        print("\nstopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
