"""The destructive tracker ops must refuse without a data-derived --confirm.

workflows/README.md has claimed since the beginning that "destructive sheet ops
are gated by --confirm + dry-run, and the agent NEVER auto-passes --confirm".
No tool had a --confirm flag. The invariant was fiction; these tests make it real.

The value is deliberately the row's Company / the column's header rather than a
bare boolean: a yes/no flag is one an agent can pass as reflexively as --dry-run,
whereas naming the target requires having looked at it first.
"""
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "tracker"))

import _cli  # noqa: E402
import delete_row  # noqa: E402
import delete_column  # noqa: E402

ROW = {"_row": 12, "company": "Acme Ltd", "position": "Engineer", "link": "https://x/1"}


@pytest.fixture
def svc(monkeypatch):
    service = MagicMock()
    monkeypatch.setattr(delete_row, "get_sheets_service", lambda: service)
    monkeypatch.setattr(delete_row, "read_existing_rows", lambda *a, **k: [ROW])
    monkeypatch.setattr(delete_row, "resolve_sheet_id", lambda a: "sid")
    monkeypatch.setattr(delete_row, "_sheet_gid", lambda *a, **k: 0)
    return service


def _run(monkeypatch, mod, argv):
    monkeypatch.setattr(sys, "argv", [mod.__name__] + argv)
    return mod.main()


def test_delete_row_refuses_without_confirm_and_calls_nothing(svc, monkeypatch):
    with pytest.raises(_cli.CliError) as e:
        _run(monkeypatch, delete_row, ["--row", "12"])
    assert e.value.code == _cli.EXIT_REFUSED
    assert not svc.spreadsheets().batchUpdate.called, "it must not touch the API"


def test_delete_row_refuses_a_wrong_confirm_value(svc, monkeypatch):
    with pytest.raises(_cli.CliError) as e:
        _run(monkeypatch, delete_row, ["--row", "12", "--confirm", "Acme"])
    assert e.value.code == _cli.EXIT_REFUSED
    assert not svc.spreadsheets().batchUpdate.called


def test_delete_row_proceeds_on_the_exact_company(svc, monkeypatch):
    # --expect-company guards WHICH row (numbers shift on insert); --confirm guards
    # the deletion itself. Two gates, two questions.
    assert _run(monkeypatch, delete_row,
                ["--row", "12", "--expect-company", "Acme Ltd",
                 "--confirm", "Acme Ltd"]) == 0
    assert svc.spreadsheets().batchUpdate.called


def test_dry_run_prints_the_confirm_value_to_use(svc, monkeypatch, capsys):
    assert _run(monkeypatch, delete_row,
                ["--row", "12", "--expect-company", "Acme Ltd", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "would DELETE" in out and "Acme Ltd" in out
    assert not svc.spreadsheets().batchUpdate.called


def test_delete_column_refuses_without_confirm(monkeypatch):
    service = MagicMock()
    service.spreadsheets().values().get().execute.return_value = {
        "values": [["Company", "Position", "Sector"]]}
    monkeypatch.setattr(delete_column, "get_sheets_service", lambda: service)
    monkeypatch.setattr(delete_column, "resolve_sheet_id", lambda a: "sid")
    with pytest.raises(_cli.CliError) as e:
        _run(monkeypatch, delete_column, ["--header", "Sector"])
    assert e.value.code == _cli.EXIT_REFUSED
    assert not service.spreadsheets().batchUpdate.called
