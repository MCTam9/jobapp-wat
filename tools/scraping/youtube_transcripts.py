#!/usr/bin/env python3
"""Pull YouTube captions for job-search advice videos into .tmp/ as evidence.

Captions, not transcription: YouTube already holds the text, so this costs
seconds per video where speech-to-text costs roughly real time.

The point of the tool is the SELF-IMPROVEMENT LOOP, not the download. Advice
videos are the main source of "you should change your CV like this" claims that
reach this system, and every one of them mixes three very different things in a
single confident voice: peer-reviewed experiments, vendor surveys, and the
presenter's own taste. A transcript on disk is what makes the claims auditable,
so a claim can be checked against `calibrate_fit.py` and this repo's own 400+
application outcomes before anything is implemented.

    python tools/scraping/youtube_transcripts.py --playlist <url>
    python tools/scraping/youtube_transcripts.py --video <url-or-id> --video <id>
    python tools/scraping/youtube_transcripts.py --playlist <url> --list

Re-running is safe and incremental: a video whose id already appears in a file
in --out-dir is skipped, so topping up after new uploads costs one command.

Adapted from ~/Code/torq-brain/scripts/ingest-youtube.sh. The non-obvious part
carried over verbatim is the rolling-caption collapse in `parse_vtt`: YouTube
auto-captions are a DISPLAY format where each cue repeats the previous line plus
a word or two, so a naive conversion triples the text and every later keyword
count over it is wrong by a factor of three.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _cli import EXIT_ENV, EXIT_NO, EXIT_OK, die, run  # noqa: E402

TAG = re.compile(r"<[^>]+>")                      # <00:00:04.320> and <c> </c>
CUE = re.compile(r"^(\d\d:\d\d:\d\d)\.\d+\s+-->")
STAMP_EVERY = 30                                  # seconds between markers
DEFAULT_OUT = Path(".tmp/youtube")


# --------------------------------------------------------------- pure parsing
def parse_vtt(text: str) -> list[tuple[int, str]]:
    """Return [(seconds, line)] with the rolling repetition collapsed.

    Auto-captions emit the same sentence many times, growing by a word each
    cue. Three cases, in the order they actually occur: an exact repeat, a
    cue that EXTENDS the previous one (keep the longer), and a cue that is a
    PREFIX of what we already have (drop it).
    """
    out: list[tuple[int, str]] = []
    start: int | None = None
    for raw in text.splitlines():
        line = raw.rstrip("\n")
        m = CUE.match(line)
        if m:
            h, mi, s = (int(x) for x in m.group(1).split(":"))
            start = h * 3600 + mi * 60 + s
            continue
        if not line.strip() or line.startswith(("WEBVTT", "Kind:", "Language:", "NOTE")):
            continue
        cleaned = " ".join(TAG.sub("", line).split())
        if not cleaned or start is None:
            continue
        if out:
            prev = out[-1][1]
            if cleaned == prev:
                continue
            if cleaned.startswith(prev):
                out[-1] = (out[-1][0], cleaned)
                continue
            if prev.startswith(cleaned):
                continue
        out.append((start, cleaned))
    return out


def to_prose(cues: list[tuple[int, str]]) -> str:
    """Group cues into timestamped paragraphs of roughly STAMP_EVERY seconds.

    Timestamps stay in the output so a claim can be cited back to the video at
    the second it was made. That is the difference between "the video says 87%"
    and "the video says 87% at 02:14", and only the second one is checkable.
    """
    if not cues:
        return ""
    blocks: list[tuple[int, str]] = []
    buf: list[str] = []
    mark = cues[0][0]
    for sec, text in cues:
        if sec - mark >= STAMP_EVERY and buf:
            blocks.append((mark, " ".join(buf)))
            buf, mark = [], sec
        if buf and (text.startswith(buf[-1]) or buf[-1].endswith(text)):
            buf[-1] = text if text.startswith(buf[-1]) else buf[-1]
            continue
        buf.append(text)
    if buf:
        blocks.append((mark, " ".join(buf)))
    return "\n\n".join(
        f"[{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}] {t}" for s, t in blocks
    )


def slugify(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return re.sub(r"-+", "-", s)[:60].strip("-") or "untitled"


def build_document(info: dict, prose: str) -> str:
    """Frontmatter plus prose. `distilled: false` mirrors the torq-brain
    convention: the file is evidence until a session has actually read it."""
    vid = info.get("id", "")
    front = "\n".join([
        "---",
        f"youtube_id: {vid}",
        f"title: {json.dumps(info.get('title', ''))}",
        f"channel: {json.dumps(info.get('uploader', ''))}",
        f"duration_s: {info.get('duration') or 0}",
        f"upload_date: {info.get('upload_date', '')}",
        f"url: https://www.youtube.com/watch?v={vid}",
        f"fetched: {date.today().isoformat()}",
        "distilled: false",
        "---",
    ])
    return f"{front}\n\n# {info.get('title', vid)}\n\n{prose}\n"


# ------------------------------------------------------------------ yt-dlp io
def require_ytdlp() -> None:
    if not shutil.which("yt-dlp"):
        die("yt-dlp not found", EXIT_ENV, fix="install once per machine: brew install yt-dlp")


def enumerate_source(url: str) -> list[dict]:
    """Flat-list a playlist or channel: [{index, id, title, duration}]."""
    cmd = ["yt-dlp", "--flat-playlist", "--print",
           "%(playlist_index)s\t%(id)s\t%(duration)s\t%(title)s", url]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        die(f"could not enumerate {url}: {proc.stderr.strip().splitlines()[-1:] or ''}",
            EXIT_NO)
    rows = []
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 4 or not parts[1]:
            continue
        idx, vid, dur, title = parts[0], parts[1], parts[2], "\t".join(parts[3:])
        rows.append({"index": int(idx) if idx.isdigit() else len(rows) + 1,
                     "id": vid,
                     "duration": int(dur) if dur.isdigit() else 0,
                     "title": title})
    return rows


def already_have(out_dir: Path, vid: str) -> Path | None:
    """A video is ingested if its id sits in the frontmatter of any file here.

    Keyed on the id rather than the filename so a retitled video is not
    re-fetched, and so renaming a file by hand does not cause a duplicate.
    """
    for p in sorted(out_dir.glob("*.md")):
        head = p.read_text(encoding="utf-8", errors="replace")[:400]
        if f"youtube_id: {vid}" in head:
            return p
    return None


# Priority order for the caption track. `en.*` looks harmless and is not: a
# single video advertises en-US, en, en-orig, en-en-US, en-zh-Hans and
# en-zh-Hant, yt-dlp fetches them ONE AT A TIME, and YouTube returns HTTP 429
# on the second. Measured 2026-09-16: 15 of 21 videos "had no captions" purely
# because of this, while the en-US file was already sitting on disk.
SUB_LANGS = "en-orig,en-US,en"
_LANG_RANK = ("en-orig", "en-US", "en")


def best_vtt(paths: list[Path], vid: str) -> Path | None:
    """The most faithful English track available.

    A translated track (en-zh-Hans and friends) is English run through machine
    translation and back; it changes the words, which is fatal when the whole
    point is to quote what the presenter claimed.
    """
    by_lang = {p.name[len(vid) + 1:-len(".vtt")]: p for p in paths}
    for lang in _LANG_RANK:
        if lang in by_lang:
            return by_lang[lang]
    plain = [p for lang, p in by_lang.items() if "-" not in lang.replace("en-", "", 1)]
    return (plain or list(by_lang.values()) or [None])[0]


def fetch_one(vid: str, tmp: Path, fallback: dict | None = None) -> tuple[dict, str] | None:
    """Download captions + metadata for one id. None when captions are absent.

    Deliberately does NOT trust yt-dlp's exit code. It returns non-zero when
    ANY requested subtitle fails, including a rate-limited extra language we
    did not need, so a returncode check throws away a perfectly good transcript
    that already landed. What counts as success is a file on disk.
    """
    cmd = ["yt-dlp", "--skip-download",
           "--write-subs", "--write-auto-subs", "--sub-langs", SUB_LANGS,
           "--sub-format", "vtt", "--write-info-json",
           "--sleep-requests", "1", "--sleep-subtitles", "1",
           "--retries", "3", "--retry-sleep", "5",
           "-o", str(tmp / "%(id)s.%(ext)s"),
           f"https://www.youtube.com/watch?v={vid}"]
    subprocess.run(cmd, capture_output=True, text=True)

    vtt = best_vtt(sorted(tmp.glob(f"{vid}.*.vtt")), vid)
    if vtt is None:
        return None
    info_path = tmp / f"{vid}.info.json"
    if info_path.exists():
        info = json.loads(info_path.read_text(encoding="utf-8", errors="replace"))
    else:
        # Captions arrived but the metadata request was the one that got
        # throttled. The playlist listing already told us the title.
        info = {"id": vid, **(fallback or {})}
    info.setdefault("id", vid)
    return info, vtt.read_text(encoding="utf-8", errors="replace")


# ----------------------------------------------------------------------- main
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--playlist", help="playlist or channel URL to enumerate")
    p.add_argument("--video", action="append", default=[],
                   help="a single video URL or id (repeatable)")
    p.add_argument("--out-dir", type=Path, default=DEFAULT_OUT,
                   help=f"where transcripts land (default: {DEFAULT_OUT})")
    p.add_argument("--limit", type=int, default=0, help="stop after N new videos")
    p.add_argument("--list", action="store_true",
                   help="enumerate and print, fetch nothing")
    p.add_argument("--json", action="store_true", help="print a manifest as JSON")
    p.add_argument("--output", type=Path, help="write the manifest here")
    return p


def main() -> int:
    args = build_parser().parse_args()
    if not args.playlist and not args.video:
        die("give --playlist or at least one --video")
    require_ytdlp()

    items: list[dict] = []
    if args.playlist:
        items += enumerate_source(args.playlist)
    for v in args.video:
        vid = v.strip().split("v=")[-1].split("&")[0].split("/")[-1]
        items.append({"index": len(items) + 1, "id": vid, "duration": 0, "title": vid})

    print(f"  {len(items)} video(s) on the source")
    if args.list:
        for it in items:
            print(f"  {it['index']:>2}  {it['id']}  {it['duration']:>5}s  {it['title']}")
        return EXIT_OK

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest: list[dict] = []
    todo = [it for it in items if not already_have(out_dir, it["id"])]
    print(f"  {len(todo)} new, {len(items) - len(todo)} already ingested")
    if args.limit:
        todo = todo[:args.limit]

    failed: list[str] = []
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for n, it in enumerate(todo, 1):
            vid = it["id"]
            print(f"  [{n}/{len(todo)}] {vid}  {it['title'][:60]}")
            got = fetch_one(vid, tmp, fallback={"title": it.get("title", ""),
                                                "duration": it.get("duration", 0)})
            if got is None:
                # Loud, never silent: a missing transcript that is quietly
                # skipped becomes a claim nobody checked.
                print(f"      no captions available for {vid}", file=sys.stderr)
                failed.append(vid)
                continue
            info, vtt = got
            prose = to_prose(parse_vtt(vtt))
            if not prose.strip():
                print(f"      captions parsed to nothing for {vid}", file=sys.stderr)
                failed.append(vid)
                continue
            name = f"{it['index']:02d}-{slugify(info.get('title') or vid)}.md"
            path = out_dir / name
            path.write_text(build_document(info, prose), encoding="utf-8")
            words = len(prose.split())
            print(f"      {path}  ({words} words)")
            manifest.append({"id": vid, "index": it["index"],
                             "title": info.get("title", ""), "path": str(path),
                             "words": words, "duration": info.get("duration") or 0})
            for leftover in tmp.glob(f"{vid}.*"):
                leftover.unlink(missing_ok=True)

    payload = {"fetched": len(manifest), "failed": failed, "items": manifest}
    if args.output:
        args.output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"  manifest: {args.output}")
    if args.json:
        print(json.dumps(payload, indent=2))

    print(f"  done: {len(manifest)} transcript(s) in {out_dir}")
    if failed:
        print(f"  {len(failed)} without captions: {', '.join(failed)}", file=sys.stderr)
        return EXIT_NO
    return EXIT_OK


if __name__ == "__main__":
    run(main)
