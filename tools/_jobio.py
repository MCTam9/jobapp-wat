"""Shared job-record I/O for the pipeline stages (scrape -> combine -> cross-ref ->
score -> tracker).

Two problems this fixes, both real bugs the pipeline hit:
  1. Six copy-pasted loaders each did `data.get("jobs", []) if isinstance(data, dict)
     else data`, so a SINGLE bare job dict (what `job_scrape_listing --url` used to
     emit) has no "jobs" key -> returned [] and the job vanished with NO error.
  2. Search stubs use `position`; single-URL JD fetch used `title`; the scorer emits
     `score` but the tracker column key is `match_score`. Each seam needed manual
     re-mapping.

`load_jobs` raises loudly on a genuinely unrecognised shape (never silently []),
accepts a bare job dict, and `normalize_job` mirrors the cross-stage aliases so every
consumer sees consistent keys.
"""
from __future__ import annotations

import json
from pathlib import Path

# Keys that mark a plain dict as a single job record (so we wrap it, not drop it).
_JOB_HINT_KEYS = {"position", "title", "company", "link", "description", "source"}


def normalize_job(job: dict) -> dict:
    """Mirror cross-stage field aliases so downstream stages see consistent keys:
    title<->position and score<->match_score are filled in when only one side is set.
    Non-destructive: an existing value is never overwritten."""
    if not isinstance(job, dict):
        return job
    j = dict(job)
    if j.get("title") and not j.get("position"):
        j["position"] = j["title"]
    if j.get("position") and not j.get("title"):
        j["title"] = j["position"]
    if j.get("score") is not None and j.get("match_score") in (None, ""):
        j["match_score"] = j["score"]
    if j.get("match_score") not in (None, "") and j.get("score") is None:
        j["score"] = j["match_score"]
    return j


def as_job_list(data, *, source: str = "<input>") -> list[dict]:
    """Coerce loaded JSON into a normalised list of job dicts, LOUDLY. Accepts a list,
    a `{'jobs': [...]}` envelope, or a single bare job dict (wrapped). Raises
    ValueError on anything else — it never silently returns [] (which is what hid the
    single-URL drop bug)."""
    if isinstance(data, list):
        jobs = data
    elif isinstance(data, dict):
        if isinstance(data.get("jobs"), list):
            jobs = data["jobs"]
        elif _JOB_HINT_KEYS & set(data.keys()):
            jobs = [data]                      # a single bare job record
        else:
            raise ValueError(
                f"{source}: dict is neither a {{'jobs': [...]}} envelope nor a job "
                f"record (keys={list(data)[:8]})")
    else:
        raise ValueError(f"{source}: expected a list or dict, got {type(data).__name__}")
    return [normalize_job(j) for j in jobs if isinstance(j, dict)]


def load_jobs(path) -> list[dict]:
    """Load a jobs JSON file into a normalised list, raising loudly on a bad shape."""
    p = Path(path)
    return as_job_list(json.loads(p.read_text(encoding="utf-8")), source=str(p))


def dump_jobs(path, jobs, *, envelope: bool = False) -> None:
    """Write jobs to `path`. Default is a bare list (the pipeline's common on-disk
    shape); `envelope=True` wraps as `{'jobs': [...]}`."""
    payload = {"jobs": list(jobs)} if envelope else list(jobs)
    Path(path).write_text(json.dumps(payload, indent=2), encoding="utf-8")
