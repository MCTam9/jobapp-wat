"""Adaptability tests: config-driven answer resolution (declarative _ANSWER_PATHS +
`answer_paths:` YAML extension), free-text answers keyed by selector OR label on the
two-pass path, and the field_overrides scaffold generator.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from apply import form_fill_fields as ff  # noqa: E402
from apply import form_autofill_live as live  # noqa: E402


def test_dig_resolves_and_misses():
    root = {"a": {"b": {"c": "hit"}}}
    assert ff._dig(root, "a.b.c") == "hit"
    assert ff._dig(root, "a.b.x") == ""
    assert ff._dig(root, "a.missing.c") == ""


def test_flatten_answers_declarative_precedence():
    # app value overrides master fallback (order = precedence in the table).
    master = {"name": "Master Name", "contact": {"email": "m@x.com"}}
    app = {"contact": {"email": "app@x.com"}}
    v = ff.flatten_answers(app, master)
    assert v["email"] == "app@x.com"        # app overrides master
    assert v["full_name"] == "Master Name"  # falls back to master


def test_flatten_answers_config_extension(tmp_path):
    # A brand-new canonical key wired PURELY in config (no Python edit) resolves.
    ymap = tmp_path / "map.yaml"
    ymap.write_text("answer_paths:\n  - key: pronouns\n    path: app.identity.pronouns\n")
    app = {"identity": {"pronouns": "they/them"}}
    v = ff.flatten_answers(app, {}, map_path=ymap)
    assert v["pronouns"] == "they/them"


def test_two_pass_free_text_by_label():
    # An answers file authored for the LIVE path (label-keyed) now resolves on the
    # two-pass path too (previously it silently no-op'd).
    form_map = {"fields": [{"selector": "#q1", "type": "textarea",
                            "label": "Why do you want this role?",
                            "canonical_key": None, "required": False}]}
    answers = {"free_text": {"Why do you want this role?": "Because I build things."}}
    plan = ff.resolve_fills(form_map, answers, {}, {}, None, None)
    vals = [a.get("value") for a in plan["actions"]]
    assert "Because I build things." in vals


def test_override_scaffold_is_paste_ready():
    unmatched = [{"label": "How did you hear about us?", "role": "textbox",
                  "attrs": {"name": "referral_source"}, "reason": "no_key"}]
    out = live._override_scaffold(unmatched, "workday")
    assert "field_overrides:" in out
    assert "adapters.workday.field_overrides" in out
    assert "<FILL_canonical_key>" in out
    assert "how did you hear" in out          # hint derived from the label


def test_override_scaffold_empty_when_nothing_unmatched():
    assert live._override_scaffold([], "workday") == ""
