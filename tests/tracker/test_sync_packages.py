"""sync_packages.plan_moves is the 2026-11-25 migration from pending/ + sent/ to
pending/ + active/ + closed/, and the steady-state sync after it. There is no
separate migration script, so these tests are what stands between a re-run and a
stranded tracker pointer. Company names are the roster (CLAUDE.md)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from tracker.sync_packages import plan_moves, read_artifact, scan_packages  # noqa: E402


def _row(n, status, package, state):
    path = f"output/{state}/{package}/CV.pdf"
    return {"_row": n, "status": status, "cv_version": path, "cover_letter": ""}


def test_the_retired_sent_folder_is_still_readable_for_migration():
    assert read_artifact("output/sent/Acme_Engineer/CV.pdf") == ("sent", "Acme_Engineer")
    assert read_artifact("output/2_active/Acme_Engineer/CV.pdf") == ("2_active", "Acme_Engineer")


def test_sent_splits_into_active_and_closed_and_the_cells_follow():
    rows = [_row(2, "Interview", "Acme_Engineer", "sent"),
            _row(3, "Rejected", "Northgate_Analyst", "sent"),
            _row(4, "Ghosted", "Beacon_Designer", "sent")]
    pkgs = [("sent", "Acme_Engineer"), ("sent", "Northgate_Analyst"),
            ("sent", "Beacon_Designer")]
    plan = plan_moves(rows, pkgs)
    assert not plan["blockers"]
    assert {(m["package"], m["from"], m["to"]) for m in plan["moves"]} == {
        ("Acme_Engineer", "sent", "2_active"),
        ("Northgate_Analyst", "sent", "3_closed"),
        ("Beacon_Designer", "sent", "3_closed")}
    assert {c["new"] for c in plan["cells"]} == {
        "output/2_active/Acme_Engineer/CV.pdf",
        "output/3_closed/Northgate_Analyst/CV.pdf",
        "output/3_closed/Beacon_Designer/CV.pdf"}


def test_a_role_withdrawn_before_sending_leaves_the_worklist():
    """Under the old layout this stayed in pending/, because sent/ meant 'an
    employer received it'. pending/ is the worklist, so a finished role leaves."""
    plan = plan_moves([_row(2, "Withdrawn", "Calder_Engineer", "1_pending")],
                      [("1_pending", "Calder_Engineer")])
    assert plan["moves"] == [{"package": "Calder_Engineer", "from": "1_pending",
                              "to": "3_closed"}]


def test_a_second_run_after_migration_is_a_no_op():
    rows = [_row(2, "Applied", "Acme_Engineer", "2_active"),
            _row(3, "Closed", "Marchmont_Role", "3_closed"),
            _row(4, "New", "Fairhaven_Role", "1_pending")]
    pkgs = [("2_active", "Acme_Engineer"), ("3_closed", "Marchmont_Role"),
            ("1_pending", "Fairhaven_Role")]
    plan = plan_moves(rows, pkgs)
    assert plan == {"moves": [], "cells": [], "blockers": []}


def test_the_scan_sees_packages_still_under_the_retired_folder(tmp_path):
    (tmp_path / "sent" / "Acme_Engineer").mkdir(parents=True)
    (tmp_path / "3_closed" / "Halliwell_Role").mkdir(parents=True)
    assert set(scan_packages(tmp_path)) == {("sent", "Acme_Engineer"),
                                           ("3_closed", "Halliwell_Role")}


def test_master_material_at_the_output_root_is_not_a_package(tmp_path):
    """output/LinkedIn/ (profile copy) blocked the whole migration as 'unlinked'."""
    (tmp_path / "LinkedIn").mkdir()
    (tmp_path / "LinkedIn" / "Projects.md").write_text("x")
    (tmp_path / "Beacon_Role").mkdir()
    (tmp_path / "Beacon_Role" / "CV.pdf").write_bytes(b"x")
    assert scan_packages(tmp_path) == [(None, "Beacon_Role")]


def test_the_unnumbered_folders_migrate_to_the_numbered_ones():
    """2026-11-25, second pass: pending/active/closed sorted as active, closed,
    pending in a file browser, so they gained number prefixes."""
    rows = [_row(2, "New", "Acme_Engineer", "pending"),
            _row(3, "Interview", "Beacon_Role", "active"),
            _row(4, "Rejected", "Calder_Role", "closed")]
    pkgs = [("pending", "Acme_Engineer"), ("active", "Beacon_Role"),
            ("closed", "Calder_Role")]
    plan = plan_moves(rows, pkgs)
    assert not plan["blockers"]
    assert sorted((m["from"], m["to"]) for m in plan["moves"]) == [
        ("active", "2_active"), ("closed", "3_closed"), ("pending", "1_pending")]
    assert "output/1_pending/Acme_Engineer/CV.pdf" in {c["new"] for c in plan["cells"]}
