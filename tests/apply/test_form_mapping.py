"""Pure-function tests for the auto-apply form tools (no network, no browser)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))

from apply import form_extract_fields as fe  # noqa: E402
from apply import form_fill_fields as ff      # noqa: E402
from persona import PERSONA_ANSWERS, PERSONA_MASTER, EMAIL, FIRST_NAME  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
PATTERNS, OVERRIDES = fe.load_field_patterns(ROOT / "config" / "form_field_map.yaml")

MASTER = PERSONA_MASTER
APP_ANSWERS = PERSONA_ANSWERS


def _greenhouse_map():
    return fe.extract_form_map((FIX / "greenhouse_form.html").read_text(),
                               field_patterns=PATTERNS, ats_overrides=OVERRIDES)


# ---- map_canonical_key -------------------------------------------------------
def test_map_basic_identity():
    assert fe.map_canonical_key({"label": "First Name", "autocomplete": "given-name"}, PATTERNS)[0] == "first_name"
    assert fe.map_canonical_key({"label": "Email"}, PATTERNS)[0] == "email"
    assert fe.map_canonical_key({"label": "Will you require visa sponsorship?"}, PATTERNS)[0] == "requires_sponsorship"


def test_map_unmatched_returns_none():
    key, conf = fe.map_canonical_key({"label": "Describe your favourite building"}, PATTERNS)
    assert key is None and conf == 0.0


# ---- extract_form_map (Greenhouse) ------------------------------------------
def test_greenhouse_detects_ats():
    assert _greenhouse_map()["ats"] == "greenhouse"


def test_greenhouse_excludes_hidden_and_buttons():
    fields = _greenhouse_map()["fields"]
    # no hidden authenticity_token, no submit <button> (we never scan buttons)
    assert all("authenticity_token" not in (f["name"] or "") for f in fields)
    assert all(f["type"] != "submit" for f in fields)


def test_greenhouse_maps_core_fields():
    by_key = {f["canonical_key"]: f for f in _greenhouse_map()["fields"] if f["canonical_key"]}
    assert by_key["first_name"]["selector"] == "#first_name"
    assert by_key["email"]["type"] == "email"
    assert by_key["cv_upload"]["type"] == "file"
    assert by_key["cover_letter_upload"]["type"] == "file"
    assert by_key["requires_sponsorship"]["type"] == "select"
    assert "Prefer not to say" in by_key["gender"]["options"]


def test_greenhouse_flags_free_text_questions():
    fm = _greenhouse_map()
    questions = " ".join(q["question"] for q in fm["needs_answer_questions"])
    assert "Why do you want to work at Acme?" in questions
    assert "computational design project" in questions
    # mapped fields (salary text input) are NOT flagged as needs_answer
    assert not any(q["selector"] == "#question_salary" for q in fm["needs_answer_questions"])


# ---- extract_form_map (Lever) -----------------------------------------------
def test_lever_overrides_and_fulltext():
    fm = fe.extract_form_map((FIX / "lever_form.html").read_text(),
                             field_patterns=PATTERNS, ats_overrides=OVERRIDES)
    assert fm["ats"] == "lever"
    by_key = {f["canonical_key"]: f for f in fm["fields"] if f["canonical_key"]}
    assert by_key["cv_upload"]["confidence"] == 0.95   # via ats override
    assert "full_name" in by_key
    assert any("interested in this studio" in q["question"] for q in fm["needs_answer_questions"])


# ---- generic: unfillable field reported, not guessed ------------------------
def test_generic_unfillable_field_has_empty_selector():
    fm = fe.extract_form_map((FIX / "generic_form.html").read_text(),
                             field_patterns=PATTERNS, ats_overrides=OVERRIDES)
    mystery = [f for f in fm["fields"] if f["placeholder"] == "mystery field"]
    assert mystery and mystery[0]["selector"] == ""


# ---- resolve_fills -----------------------------------------------------------
def _plan(tmp_path, answers):
    cv = tmp_path / "CV.pdf"
    cv.write_bytes(b"%PDF-1.4 fake")
    return ff.resolve_fills(_greenhouse_map(), answers, APP_ANSWERS, MASTER, str(cv), None)


def test_resolve_fills_actions(tmp_path):
    answers = {"url": "x", "free_text": {"#question_why": "Because parametric.",
                                         "#question_project": "My RCA thesis."},
               "overrides": {}}
    plan = _plan(tmp_path, answers)
    by_source = {a["source"]: a for a in plan["actions"]}
    assert by_source["first_name"]["value"] == FIRST_NAME
    assert by_source["email"]["value"] == EMAIL
    assert by_source["cv_upload"]["action"] == "set_input_files"
    assert by_source["requires_sponsorship"]["action"] == "select_option"
    assert by_source["requires_sponsorship"]["value"] == "No"
    assert by_source["gender"]["action"] == "check"
    assert by_source["gender"]["selector"] == 'input[name="eeo[gender]"][value="Prefer not to say"]'
    # free-text answers placed by selector
    ft = {a["selector"]: a for a in plan["actions"] if a["source"] == "answers.free_text"}
    assert ft["#question_why"]["value"] == "Because parametric."


def test_resolve_fills_never_emits_disallowed_action(tmp_path):
    plan = _plan(tmp_path, {"free_text": {}, "overrides": {}})
    assert all(a["action"] in ff.ALLOWED_ACTIONS for a in plan["actions"])
    ff.assert_safe(plan)  # must not raise


def test_blank_value_is_skipped_not_fabricated(tmp_path):
    # cover_letter not provided (None) -> skipped no_file, never invented
    plan = _plan(tmp_path, {"free_text": {}, "overrides": {}})
    reasons = {s["reason"] for s in plan["skipped"]}
    assert "no_file" in reasons  # cover_letter_upload had no path
    # consent checkbox left to the user
    assert any("privacy policy" in s["label"] for s in plan["skipped"])


def test_unanswered_free_text_is_skipped(tmp_path):
    plan = _plan(tmp_path, {"free_text": {}, "overrides": {}})
    assert any(s["reason"] == "no_answer" for s in plan["skipped"])


def test_override_beats_store(tmp_path):
    answers = {"free_text": {"#question_why": "x", "#question_project": "y"},
               "overrides": {"salary_expectation": "£50,000"}}
    plan = _plan(tmp_path, answers)
    salary = next(a for a in plan["actions"] if a["source"] == "salary_expectation")
    assert salary["value"] == "£50,000"


def test_lever_blank_portfolio_skipped(tmp_path):
    fm = fe.extract_form_map((FIX / "lever_form.html").read_text(),
                             field_patterns=PATTERNS, ats_overrides=OVERRIDES)
    plan = ff.resolve_fills(fm, {"free_text": {}, "overrides": {}}, APP_ANSWERS, MASTER, None, None)
    # portfolio_url is blank in the store -> skipped no_value, not fabricated
    assert any(s["reason"] == "no_value" for s in plan["skipped"])


# ---- custom dropdowns (react-select comboboxes) ------------------------------
COMBO_HTML = """
<form>
  <label for="rtw">Do you currently have the right to work in the United Kingdom?</label>
  <input id="rtw" role="combobox" aria-haspopup="true" aria-autocomplete="list" type="text" required>
</form>
"""


def test_combobox_input_detected_as_combobox_not_text():
    fm = fe.extract_form_map(COMBO_HTML, field_patterns=PATTERNS, ats_overrides=OVERRIDES)
    f = next(f for f in fm["fields"] if f["selector"] == "#rtw")
    assert f["type"] == "combobox"           # not "text"
    assert f["canonical_key"] == "work_authorisation"


US_SPELLING_HTML = """
<form>
  <label for="auth">Are you legally authorized to work in United Kingdom?</label>
  <input id="auth" role="combobox" aria-haspopup="true" aria-autocomplete="list" type="text" required>
</form>
"""


def test_us_spelling_authorized_maps_to_work_authorisation():
    """Greenhouse boards spell it 'authorized'. The pattern only knew 'authorised',
    so the required right-to-work question went unmapped and had to be done by hand."""
    fm = fe.extract_form_map(US_SPELLING_HTML, field_patterns=PATTERNS, ats_overrides=OVERRIDES)
    f = next(f for f in fm["fields"] if f["selector"] == "#auth")
    assert f["canonical_key"] == "work_authorisation"


def _combo_map(options, key="work_authorisation", sel="#rtw"):
    return {"fields": [{"selector": sel, "frame": "main", "type": "combobox",
                        "label": "dropdown", "canonical_key": key,
                        "options": options, "needs_answer": False}]}


def test_resolve_combobox_emits_select_combobox_and_is_safe():
    plan = ff.resolve_fills(_combo_map(["Yes", "No"]),
                            {"free_text": {}, "overrides": {"work_authorisation": "Yes"}},
                            APP_ANSWERS, MASTER, None, None)
    a = next(a for a in plan["actions"] if a["source"] == "work_authorisation")
    assert a["action"] == "select_combobox" and a["value"] == "Yes"
    assert "select_combobox" in ff.ALLOWED_ACTIONS
    ff.assert_safe(plan)  # must not raise — the new action is allowlisted


def test_resolve_combobox_no_matching_option_is_skipped():
    plan = ff.resolve_fills(_combo_map(["LinkedIn", "Referral"], key="how_did_you_hear", sel="#hear"),
                            {"free_text": {}, "overrides": {"how_did_you_hear": "Jack and Jill AI"}},
                            APP_ANSWERS, MASTER, None, None)
    assert any(s["reason"] == "no_option_match" and s["selector"] == "#hear"
               for s in plan["skipped"])
    assert not plan["actions"]  # nothing guessed


# ---- type-to-filter (async) comboboxes: City / School ------------------------
def test_extract_flags_custom_combobox_as_async():
    fm = fe.extract_form_map(COMBO_HTML, field_patterns=PATTERNS, ats_overrides=OVERRIDES)
    f = next(f for f in fm["fields"] if f["selector"] == "#rtw")
    assert f["async_combobox"] is True


def test_extract_does_not_flag_text_or_select_as_async():
    html = """<form>
      <label for="n">Name</label><input id="n" type="text">
      <label for="d">Degree</label><select id="d"><option>BSc</option></select>
    </form>"""
    fm = fe.extract_form_map(html, field_patterns=PATTERNS, ats_overrides=OVERRIDES)
    for sel in ("#n", "#d"):
        f = next(f for f in fm["fields"] if f["selector"] == sel)
        assert f["async_combobox"] is False


def _async_combo_map(options, *, sel="#school", value):
    """An async combobox answered via free_text by selector (no canonical key) —
    mirrors School/City: the captured `options` are a partial on-open slice."""
    return {"fields": [{"selector": sel, "frame": "main", "type": "combobox",
                        "label": "School", "canonical_key": None,
                        "options": options, "needs_answer": False,
                        "async_combobox": True}]}, \
           {"free_text": {sel: value}, "overrides": {}}


def test_async_combobox_passes_value_through_when_not_in_partial_options():
    # "Royal College of Art" is past the captured alphabetical slice (A...).
    fm, answers = _async_combo_map(["Aalborg University", "Aalto University"],
                                   sel="#school", value="Royal College of Art")
    plan = ff.resolve_fills(fm, answers, APP_ANSWERS, MASTER, None, None)
    a = next(a for a in plan["actions"] if a["selector"] == "#school")
    assert a["action"] == "select_combobox" and a["value"] == "Royal College of Art"
    assert not plan["skipped"]            # deferred to the executor, not skipped
    ff.assert_safe(plan)


def test_async_combobox_empty_options_passes_value_through():
    # City field renders nothing on open -> options == [].
    fm, answers = _async_combo_map([], sel="#candidate-location", value="London")
    plan = ff.resolve_fills(fm, answers, APP_ANSWERS, MASTER, None, None)
    a = next(a for a in plan["actions"] if a["selector"] == "#candidate-location")
    assert a["action"] == "select_combobox" and a["value"] == "London"


def test_async_combobox_still_prefers_an_exact_option_match():
    # When the value IS in the rendered list, use the canonical option label
    # (no needless type-to-filter), exactly as before.
    fm, answers = _async_combo_map(["Master's Degree", "Bachelor's Degree"],
                                   sel="#deg", value="master's degree")
    plan = ff.resolve_fills(fm, answers, APP_ANSWERS, MASTER, None, None)
    a = next(a for a in plan["actions"] if a["selector"] == "#deg")
    assert a["value"] == "Master's Degree"   # match_option normalised the case


# ---- repeatable sections (Add another Education / Work Experience) ------------
def test_parse_add_sections_pairs_and_defaults():
    assert fe._parse_add_sections(["education=1", "work=3"]) == [("education", 1), ("work", 3)]
    assert fe._parse_add_sections(["education"]) == [("education", 1)]   # bare -> 1


def test_parse_add_sections_drops_zero_and_empty():
    assert fe._parse_add_sections(["education=0", "=2", ""]) == []


def test_parse_add_sections_rejects_non_integer():
    import pytest
    with pytest.raises(SystemExit):
        fe._parse_add_sections(["education=two"])


def test_gravity_forms_sublabels_and_wording_map():
    """A WordPress Gravity Forms careers page (2026-10-24) labels its name inputs
    with bare sub-labels "First" / "Last", asks "Current Location" and "Where did
    you hear about this role?", and takes the cover letter as "Supporting
    documents". All five went unmapped and would have been left blank."""
    def key(label):
        return fe.map_canonical_key({"label": label}, PATTERNS)[0]
    # the real signatures: the label is bare, and name/id/placeholder join the
    # haystack, so a whole-haystack anchor can never match
    assert fe.map_canonical_key({"label": "First", "name": "input_1.3", "id": "input_3_1_3",
                                 "placeholder": "First name*"}, PATTERNS)[0] == "first_name"
    assert fe.map_canonical_key({"label": "Last", "name": "input_1.6", "id": "input_3_1_6",
                                 "placeholder": "Last name*"}, PATTERNS)[0] == "last_name"
    assert key("Current Location (Required)") == "city"
    assert key("Where did you hear about this role?") == "how_did_you_hear"
    assert key("Supporting documents") == "cover_letter_upload"
    # the bare anchors must not swallow longer labels
    assert key("Last employer") != "last_name"
    assert key("First language") != "first_name"


def test_prefer_not_to_say_matches_each_ats_wording():
    """The stored EEO default is 'Prefer not to say'. Greenhouse words it two other
    ways, so gender and veteran status were left blank on a real form."""
    assert ff.match_option("Prefer not to say",
                           ["Male", "Female", "Decline To Self Identify"]) == "Decline To Self Identify"
    assert ff.match_option("Prefer not to say",
                           ["I am not a protected veteran", "I don't wish to answer"]) == "I don't wish to answer"
    assert ff.match_option("Prefer not to say", ["Yes", "No"]) is None
