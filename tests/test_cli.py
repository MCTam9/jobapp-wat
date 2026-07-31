"""Unit tests for tools/_cli.py, the shared CLI plumbing.

These guard two things that bit repeatedly: predictable failures arriving as
tracebacks (so an agent can't tell a typo'd path from a real bug), and
`load_dotenv()` resolving .env against the current directory instead of the repo.
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import _cli as C  # noqa: E402


# --------------------------------------------------------------------------- #
# Exit codes are a contract
# --------------------------------------------------------------------------- #
def test_run_turns_clierror_into_one_line_and_its_code(capsys):
    def main():
        C.die("no row matched.", C.EXIT_REFUSED)

    with pytest.raises(SystemExit) as e:
        C.run(main)
    assert e.value.code == C.EXIT_REFUSED
    err = capsys.readouterr().err
    assert "no row matched." in err
    assert "Traceback" not in err, "a predictable failure must never print a traceback"
    assert len(err.strip().splitlines()) == 1


def test_run_prints_the_fix_hint_when_given(capsys):
    def main():
        C.die("no tracker spreadsheet id", C.EXIT_ENV, fix="set JOB_TRACKER_SHEET_ID in .env")

    with pytest.raises(SystemExit) as e:
        C.run(main)
    assert e.value.code == C.EXIT_ENV
    assert "fix: set JOB_TRACKER_SHEET_ID in .env" in capsys.readouterr().err


def test_run_passes_through_a_plain_return_code():
    with pytest.raises(SystemExit) as e:
        C.run(lambda: C.EXIT_NO)
    assert e.value.code == C.EXIT_NO


def test_run_lets_real_bugs_raise():
    """A genuine bug must still surface as a traceback; swallowing it would make
    the exit-code contract a lie in the one case where it matters."""
    def main():
        raise ZeroDivisionError("this is a bug, not a usage error")

    with pytest.raises(ZeroDivisionError):
        C.run(main)


def test_keyboard_interrupt_is_130(capsys):
    def main():
        raise KeyboardInterrupt

    with pytest.raises(SystemExit) as e:
        C.run(main)
    assert e.value.code == 130


# --------------------------------------------------------------------------- #
# Input reading
# --------------------------------------------------------------------------- #
def test_read_json_missing_file_is_usage_error(tmp_path):
    with pytest.raises(C.CliError) as e:
        C.read_json(tmp_path / "nope.json")
    assert e.value.code == C.EXIT_USAGE
    assert "not found" in str(e.value)


def test_read_json_bad_json_names_the_position(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text('{"jobs": [ {"a": 1,, } ]}', encoding="utf-8")
    with pytest.raises(C.CliError) as e:
        C.read_json(p)
    assert e.value.code == C.EXIT_USAGE
    assert "line" in str(e.value) and "column" in str(e.value)


def test_read_json_roundtrip(tmp_path):
    p = tmp_path / "ok.json"
    p.write_text(json.dumps({"jobs": [{"company": "Acme"}]}), encoding="utf-8")
    assert C.read_json(p)["jobs"][0]["company"] == "Acme"


# --------------------------------------------------------------------------- #
# .env resolution — the regression that broke every stdin-piped invocation
# --------------------------------------------------------------------------- #
def test_load_env_reads_the_repo_root_not_the_cwd(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(C, "load_dotenv", lambda p: seen.append(Path(p)))
    monkeypatch.setattr(C, "_env_loaded", False)
    monkeypatch.chdir(tmp_path)          # a foreign cwd, as `python - <<EOF` produces
    C.load_env()
    assert seen == [C.REPO_ROOT / ".env"], (
        "load_env must resolve .env against the repo root; a bare load_dotenv() "
        "falls back to os.getcwd() and silently finds nothing"
    )


def test_repo_root_is_the_repo():
    assert (C.REPO_ROOT / "tools").is_dir()
    assert (C.REPO_ROOT / "workflows").is_dir()


def test_load_env_is_idempotent(monkeypatch):
    calls = []
    monkeypatch.setattr(C, "load_dotenv", lambda p: calls.append(p))
    monkeypatch.setattr(C, "_env_loaded", False)
    C.load_env()
    C.load_env()
    assert len(calls) == 1


# --------------------------------------------------------------------------- #
# resolve_sheet_id — one lookup, one guard. Twelve tools used to spell this
# themselves, guarded three different ways, and delete_row.py not at all (which
# sent spreadsheetId=None to the API and produced a googleapiclient traceback).
# --------------------------------------------------------------------------- #
def _sheets():
    import _sheets as S
    return S


def test_resolve_sheet_id_prefers_the_explicit_argument(monkeypatch):
    monkeypatch.setenv("JOB_TRACKER_SHEET_ID", "from-env")
    assert _sheets().resolve_sheet_id("from-flag") == "from-flag"


def test_resolve_sheet_id_falls_back_to_the_environment(monkeypatch):
    monkeypatch.setenv("JOB_TRACKER_SHEET_ID", "from-env")
    assert _sheets().resolve_sheet_id(None) == "from-env"


def test_resolve_sheet_id_missing_is_an_environment_error(monkeypatch):
    monkeypatch.delenv("JOB_TRACKER_SHEET_ID", raising=False)
    with pytest.raises(C.CliError) as e:
        _sheets().resolve_sheet_id(None)
    assert e.value.code == C.EXIT_ENV
    assert "JOB_TRACKER_SHEET_ID" in e.value.fix


def test_resolve_sheet_id_treats_whitespace_as_missing(monkeypatch):
    monkeypatch.setenv("JOB_TRACKER_SHEET_ID", "   ")
    with pytest.raises(C.CliError):
        _sheets().resolve_sheet_id(None)


def test_add_sheet_args_does_not_bake_the_live_id_into_help(monkeypatch):
    """argparse defaults are printed by --help, and the sheet id is not for
    publishing (README invariant #4)."""
    import argparse
    monkeypatch.setenv("JOB_TRACKER_SHEET_ID", "SECRET-SHEET-ID")
    ap = argparse.ArgumentParser()
    _sheets().add_sheet_args(ap)
    assert "SECRET-SHEET-ID" not in ap.format_help()
    assert ap.parse_args([]).sheet_id is None
