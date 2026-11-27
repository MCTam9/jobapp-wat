"""The prep-doc gate. Each check here exists because a real call lost ground.

Fixture docs are minimal on purpose: the gate is structural, so a test that also
has to be a good prep doc would be testing the fixture, not the check.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "quality"))

import lint_prep_doc as L  # noqa: E402

_LEDGER = ("| Claim | Which project | Evidence | What is NOT true |\n"
           "|---|---|---|---|\n"
           "| Ran unattended for a year | Northgate | in-repo | Not audited |\n")

_SALARY_BOTH = (
    "## Salary\n\n"
    "Ask first. If she answers first, name no number.\n"
    "Only if pushed twice: say the range.\n")

_ASK_WORK_FIRST = (
    "## Ask her\n\n"
    "1. Who does the tooling actually serve day to day?\n"
    "2. What are the stages after this?\n")


_OPENER = ('## The opener, ninety seconds\n\n'
           '> **designer by training / two years running the company**\n\n'
           '*"So I\'m a designer by training and an engineer by practice, and for '
           'two years I\'ve run my own company building the tools it runs on."*\n')


# The header the texture checks read. Without a declared round length the spoken
# budget cannot be measured, and a check that silently skips is how an ungated
# document reaches a real call.
_HEADER = ("**Round:** 30 minutes, video\n"
           "**Audience:** technical\n"
           "**Shape:** craft walkthrough\n")

# The section interview_prep.md calls the largest part of any non-behavioural
# prep doc, and which was missing from seven of eight real docs.
_THINKALOUD = (
    "## The five moves\n\n"
    "FRAME the goal / STAKES two ways to be wrong / SHAPE cheapest first /\n"
    "EDGES what breaks / DELIVER what you did not do.\n\n"
    "### Story: the internal tooling\n\n"
    "**Retell:** he built the thing the business runs on, and it still runs.\n\n"
    "> *\"So I built it because I kept doing the same job by hand, and really I\n"
    "> just didn't want to do it again.\"*\n")


def _prep(**kw) -> str:
    parts = [
        "# Acme / prep\n",
        kw.get("header", _HEADER),
        kw.get("opener", _OPENER),
        kw.get("thinkaloud", _THINKALOUD),
        kw.get("must_say", "## The one line that must be said, unprompted\n\n"
                           "> *\"I build the internal tools my business runs on.\"*\n"),
        kw.get("salary", _SALARY_BOTH),
        kw.get("ask", _ASK_WORK_FIRST),
        kw.get("ledger", "## Truth ledger\n\n" + _LEDGER),
    ]
    return "\n".join(parts)


def _pkg(tmp_path: Path, prep: str, card: str | None = None) -> Path:
    d = tmp_path / "Acme_Engineer"
    d.mkdir()
    (d / "CallPrep.md").write_text(prep, encoding="utf-8")
    if card is not None:
        (d / "CueCard.md").write_text(card, encoding="utf-8")
    return d


# --------------------------------------------------------------------------- #
# A complete doc passes. If this ever fails, every other test here is noise.
# --------------------------------------------------------------------------- #
def test_a_complete_prep_doc_passes(tmp_path):
    hard, soft, _ = L.lint(_pkg(tmp_path, _prep()))
    assert hard == [] and soft == []


# --------------------------------------------------------------------------- #
# Twelve minutes of a recruiter screen ran with no number and no named project
# spoken aloud, because the recruiter never asked for one and the doc waited for
# the question that never came.
# --------------------------------------------------------------------------- #
def test_a_doc_with_no_must_say_line_is_a_hard_failure(tmp_path):
    hard, _, _ = L.lint(_pkg(tmp_path, _prep(must_say="## The opener\n\nSay hello.\n")))
    assert any(i.startswith("MUST-SAY") for i in hard)


def test_the_cue_card_must_carry_the_must_say_line_too(tmp_path):
    """Advisory, not hard: the prep is read the night before, the card during."""
    pkg = _pkg(tmp_path, _prep(), card="# card\n\n## Salary\n\nAsk first.\n")
    _, soft, _ = L.lint(pkg)
    assert any(i.startswith("CARD") for i in soft)


# --------------------------------------------------------------------------- #
# The salary defect, and the reason it is two checks rather than one. The doc
# scripted only the push case. The deflection SUCCEEDED, they named their band
# first, and the prepped number came out anyway because nothing replaced it.
# --------------------------------------------------------------------------- #
def test_salary_with_only_the_push_branch_is_a_hard_failure(tmp_path):
    only_push = "## Salary\n\nIf pushed, say the sixties.\n"
    hard, _, _ = L.lint(_pkg(tmp_path, _prep(salary=only_push)))
    assert any(i.startswith("SALARY") and "name the band first" in i for i in hard)


def test_salary_with_only_the_success_branch_is_a_hard_failure(tmp_path):
    only_win = "## Salary\n\nIf she answers first, name no number.\n"
    hard, _, _ = L.lint(_pkg(tmp_path, _prep(salary=only_win)))
    assert any(i.startswith("SALARY") and "pushed" in i for i in hard)


def test_a_doc_that_never_mentions_salary_is_not_failed_for_it(tmp_path):
    """A round that is purely technical has no salary section, and that is correct."""
    hard, _, _ = L.lint(_pkg(tmp_path, _prep(salary="## Format\n\nOne hour, live.\n")))
    assert not any(i.startswith("SALARY") for i in hard)


# --------------------------------------------------------------------------- #
# An invitation offering to answer questions "about the position and company"
# has named the subject. Opening on stages reads as interest in getting the job
# rather than doing it.
# --------------------------------------------------------------------------- #
def test_a_first_question_about_process_is_a_hard_failure(tmp_path):
    process_first = ("## Ask her\n\n"
                     "1. What are the stages after this one?\n"
                     "2. Who does the tooling serve?\n")
    hard, _, _ = L.lint(_pkg(tmp_path, _prep(ask=process_first)))
    assert any(i.startswith("QUESTIONS") and "FIRST" in i for i in hard)


def test_a_first_question_about_the_hiring_bar_is_also_process(tmp_path):
    bar_first = ("## Ask her\n\n"
                 "1. What separated the ones who did well from the ones who didn't?\n"
                 "2. Who does the tooling serve?\n")
    hard, _, _ = L.lint(_pkg(tmp_path, _prep(ask=bar_first)))
    assert any(i.startswith("QUESTIONS") for i in hard)


def test_a_bolded_letter_list_counts_as_the_question_order(tmp_path):
    """Docs use both '1.' and '**A.**'; the gate must read the shape actually used."""
    lettered = ("## Ask her\n\n"
                "**A. The best one.** Who does the tooling serve day to day?\n\n"
                "**B.** What are the stages after this?\n")
    hard, _, _ = L.lint(_pkg(tmp_path, _prep(ask=lettered)))
    assert not any(i.startswith("QUESTIONS") for i in hard)


def test_a_bench_after_the_numbered_list_does_not_set_the_order(tmp_path):
    """A bench is explicitly not the asking order, so it must not be read as one."""
    with_bench = ("## Ask her\n\n"
                  "1. Who does the tooling serve?\n\n"
                  "**Bench:** What are the stages after this?\n")
    hard, _, _ = L.lint(_pkg(tmp_path, _prep(ask=with_bench)))
    assert not any(i.startswith("QUESTIONS") for i in hard)


@pytest.mark.parametrize("heading", [
    "## Ask her", "## Ask him", "## Ask them", "## Questions to ask her",
    "## What to ask it, and the one that cannot be skipped",
    "## 9. Ask it, in this order",
])
def test_the_questions_heading_is_found_however_the_round_addresses_them(tmp_path, heading):
    """A voice-agent round asks "it", not "her". The first version of this pattern
    matched only the human forms, so a prep doc WITH a questions section was failed
    for not having one."""
    ask = heading + "\n\n1. Who does the tooling serve day to day?\n"
    hard, _, _ = L.lint(_pkg(tmp_path, _prep(ask=ask)))
    assert not any(i.startswith("QUESTIONS") for i in hard)


def test_an_opener_that_is_described_but_not_written_is_a_hard_failure(tmp_path):
    """The defect this check was built for: a doc that says what the opener should
    COVER, in prose, with no words to actually say. Under pressure a description
    gets improvised from rather than delivered."""
    described = ("## The opener, ninety seconds\n\n"
                 "Ninety seconds. Designer by training, two years running the "
                 "company, then the must-say line. Then stop.\n")
    hard, _, _ = L.lint(_pkg(tmp_path, _prep(opener=described)))
    assert any(i.startswith("OPENER") and "not written" in i for i in hard)


def test_no_opener_section_at_all_is_a_hard_failure(tmp_path):
    hard, _, _ = L.lint(_pkg(tmp_path, _prep(opener="## Format\n\nThirty minutes.\n")))
    assert any(i.startswith("OPENER") for i in hard)


@pytest.mark.parametrize("heading", ["## The opener, ninety seconds",
                                     '## "Tell me about yourself"',
                                     "### Introduction"])
def test_the_opener_is_found_however_it_is_headed(tmp_path, heading):
    body = heading + '\n\n*"I am a designer by training and an engineer by practice."*\n'
    hard, _, _ = L.lint(_pkg(tmp_path, _prep(opener=body)))
    assert not any(i.startswith("OPENER") for i in hard)


def test_no_questions_section_at_all_is_a_hard_failure(tmp_path):
    hard, _, _ = L.lint(_pkg(tmp_path, _prep(ask="## Watch-outs\n\nBe concise.\n")))
    assert any(i.startswith("QUESTIONS") for i in hard)


# --------------------------------------------------------------------------- #
# Ledger and house style.
# --------------------------------------------------------------------------- #
def test_a_missing_truth_ledger_is_advisory_not_hard(tmp_path):
    """Some rounds legitimately carry their claims inline; this nags, never blocks."""
    hard, soft, _ = L.lint(_pkg(tmp_path, _prep(ledger="## Notes\n\nNothing.\n")))
    assert not any(i.startswith("LEDGER") for i in hard)
    assert any(i.startswith("LEDGER") for i in soft)


def test_an_em_dash_is_a_hard_failure(tmp_path):
    hard, _, _ = L.lint(_pkg(tmp_path, _prep() + "\nA line with an em dash — here.\n"))
    assert any(i.startswith("AI-NESS") for i in hard)


# --------------------------------------------------------------------------- #
# Discovery: the names these docs actually carry in the corpus.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("name", ["CallPrep.md", "VoicePrep.md", "VideoPrep.md",
                                  "TestPrep.md", "CallSheet.md",
                                  "Acme_CallPrep.md", "CallPrep_R2_Competency.md"])
def test_prep_docs_are_found_by_their_real_names(tmp_path, name):
    d = tmp_path / "Acme_Engineer"
    d.mkdir()
    (d / name).write_text(_prep(), encoding="utf-8")
    preps, _ = L.find_docs(d)
    assert [p.name for p in preps] == [name]


@pytest.mark.parametrize("name", ["CueCard.md", "VoiceCueCard.md",
                                  "CueCard_R2_Competency.md"])
def test_cue_cards_are_found_by_their_real_names(tmp_path, name):
    d = tmp_path / "Acme_Engineer"
    d.mkdir()
    (d / "CallPrep.md").write_text(_prep(), encoding="utf-8")
    (d / name).write_text("must say\n", encoding="utf-8")
    _, cards = L.find_docs(d)
    assert [c.name for c in cards] == [name]


def test_a_package_with_no_prep_doc_refuses(tmp_path):
    import _cli
    d = tmp_path / "Acme_Engineer"
    d.mkdir()
    (d / "CV.md").write_text("# cv\n", encoding="utf-8")
    with pytest.raises(_cli.CliError):
        L.lint(d)


# --------------------------------------------------------------------------- #
# CLI contract.
# --------------------------------------------------------------------------- #
def test_cli_help_works_with_no_credentials():
    out = subprocess.run([sys.executable, str(ROOT / "tools" / "quality" / "lint_prep_doc.py"),
                          "--help"], capture_output=True, text=True, timeout=60, cwd=ROOT)
    assert out.returncode == 0 and "--package" in out.stdout


def test_cli_json_reports_and_exits_no_on_a_hard_issue(tmp_path):
    pkg = _pkg(tmp_path, _prep(must_say="## Opener\n\nHello.\n"))
    out = subprocess.run([sys.executable, str(ROOT / "tools" / "quality" / "lint_prep_doc.py"),
                          "--package", str(pkg), "--json"],
                         capture_output=True, text=True, timeout=60, cwd=ROOT)
    assert out.returncode == 1
    report = json.loads(out.stdout)
    assert report["ok"] is False
    assert any(i.startswith("MUST-SAY") for i in report["hard"])


# --------------------------------------------------------------------------- #
# TEXTURE (2026-09-20). Everything above gates STRUCTURE, and a doc passed all
# of it while being unusable: the user read the prepped lines and said "this is
# not how I talk", and that prep keeps going technical when interviewers ask
# about thought process. That defect had been fixed FOUR times in workflow prose
# and reproduced every time. These are the checks that refuse instead.
# --------------------------------------------------------------------------- #
def test_the_style_constants_are_shared_objects_not_copies():
    """The bug that created the whole gap.

    lint_prep_doc COPIED the em-dash constant in 2026-09-10 instead of importing
    it. Two days later "rather than" was banned in lint_application and this gate
    never heard about it, because a copy does not receive the next rule.
    """
    import lint_application
    import _style
    assert L._EM_DASH is _style.BANNED_EM_DASH
    assert lint_application.BANNED_EM_DASH is _style.BANNED_EM_DASH
    assert lint_application.BANNED_CONTRAST is _style.BANNED_CONTRAST


def test_style_is_a_leaf_module_with_no_repo_imports():
    """It must never be able to join the lint_application <-> audit_skill_drift
    cycle, so it imports nothing from the repo. Checked as source text."""
    src = (Path(L.__file__).parent / "_style.py").read_text(encoding="utf-8")
    assert "import lint_" not in src and "from lint_" not in src


def test_a_multi_line_blockquote_is_one_utterance():
    blocks = L.spoken_blocks("> *\"So one line\n> and its continuation here now.\"*\n")
    assert len(blocks) == 1 and blocks[0].words == 8


def test_a_paragraph_break_inside_a_quote_starts_a_new_utterance():
    """Splitting a long answer into sayable sentences has to move the number,
    or SCRIPT cannot be satisfied and the gate teaches people to ignore it."""
    blocks = L.spoken_blocks('> *"So this is the first thing that I say here."*\n'
                             '>\n'
                             '> *"So this is the second thing that I say here."*\n')
    assert len(blocks) == 2


def test_the_italic_quote_inside_a_blockquote_is_not_counted_twice():
    """The double-count that produced a confident wrong finding: it inflated a
    real doc from 1,907 spoken words to 3,714 and reported 27 minutes of script
    for a call that was budgeted fine."""
    once = L.spoken_blocks('> *"So I built the thing because I kept doing it by hand."*\n')
    assert len(once) == 1


def test_a_quote_attributed_to_the_interviewer_is_not_style_checked():
    """THE REGRESSION THAT MATTERS MOST. The real doc quotes the CTO saying
    "it's a conversation rather than a test". Style-checking her speech would
    fail the doc for accurately recording what she said."""
    t = _prep(header=_HEADER + '**Shape:** craft walkthrough. Her words: '
                               '*"it is a conversation rather than a test, and I want '
                               'to hear how you have actually worked."*\n')
    hard, soft, _ = L.lint(_pkg(tmp_path_global(), t))
    assert not any("VOICE" in i and "rather than" in i for i in hard + soft)


def test_rather_than_in_a_line_you_say_is_caught():
    t = _prep(must_say="## The one line that must be said\n\n"
                       "> *\"So I own them in production rather than handing them over, "
                       "and really that is the whole point of it.\"*\n")
    _, soft, _ = L.lint(_pkg(tmp_path_global(), t))
    assert any(i.startswith("VOICE") and "rather than" in i for i in soft)


def test_a_fronted_subordinate_clause_is_caught():
    """The construction he actually rejected. Measured across 125 of his own
    recorded sentences he opens ZERO this way; banning the phrase alone would
    have missed it, because he uses "rather than" more often than the prep did."""
    t = _prep(must_say="## The one line that must be said\n\n"
                       "> *\"When the failure mode is silent, I write the constraint "
                       "as a test before I write the feature itself.\"*\n")
    _, soft, _ = L.lint(_pkg(tmp_path_global(), t))
    assert any(i.startswith("VOICE") and "fronted" in i for i in soft)


def test_a_toneless_spoken_block_is_caught():
    t = _prep(must_say="## The one line that must be said\n\n"
                       "> *\"I design pipelines over external feeds and choose the "
                       "schema to suit the problem at hand in each case, and I "
                       "maintain them in production once they are live and running "
                       "for the business that depends upon them daily.\"*\n")
    _, soft, _ = L.lint(_pkg(tmp_path_global(), t))
    assert any(i.startswith("VOICE") and "discourse marker" in i for i in soft)


def test_a_short_fragment_needs_no_discourse_marker():
    t = _prep(must_say="## The one line that must be said\n\n"
                       "> *\"I build the internal tools my whole business runs on.\"*\n")
    _, soft, _ = L.lint(_pkg(tmp_path_global(), t))
    assert not any("discourse marker" in i for i in soft)


def test_an_over_budget_doc_is_flagged_against_its_declared_round():
    long_answer = "> *\"So " + "and then I did the next part of the work again, " * 80 + "yes.\"*\n"
    t = _prep(header="**Round:** 10 minutes\n**Audience:** technical\n"
                     "**Shape:** craft walkthrough\n",
              must_say="## The one line that must be said\n\n" + long_answer)
    _, soft, _ = L.lint(_pkg(tmp_path_global(), t))
    assert any(i.startswith("SLOT") for i in soft)


def test_without_a_declared_round_the_budget_is_not_silently_skipped():
    t = _prep(header="**Audience:** technical\n")
    _, soft, _ = L.lint(_pkg(tmp_path_global(), t))
    assert any(i.startswith("HEADER") for i in soft)
    assert not any(i.startswith("SLOT") for i in soft)


def test_a_missing_think_aloud_section_is_flagged():
    t = _prep(thinkaloud="## Stories\n\n### Story: a thing\n\n**Retell:** he did it.\n")
    _, soft, _ = L.lint(_pkg(tmp_path_global(), t))
    assert any(i.startswith("THINKALOUD") for i in soft)


def test_a_behavioural_round_is_excused_the_think_aloud_section():
    t = _prep(header="**Round:** 30 minutes\n**Audience:** technical\n"
                     "**Shape:** behavioural\n",
              thinkaloud="## Stories\n\n### Story: a thing\n\n**Retell:** he did it.\n")
    _, soft, _ = L.lint(_pkg(tmp_path_global(), t))
    assert not any(i.startswith("THINKALOUD") for i in soft)


def test_a_story_without_a_retell_line_is_flagged():
    t = _prep(thinkaloud="## The five moves\n\nFRAME then STAKES then think-aloud.\n\n"
                         "### Story: the tooling\n\nIt worked well.\n")
    _, soft, _ = L.lint(_pkg(tmp_path_global(), t))
    assert any(i.startswith("RETELL") for i in soft)


def test_the_agent_as_the_subject_of_a_verb_is_flagged():
    t = _prep(must_say="## The one line that must be said\n\n"
                       "> *\"So I get the agent to retrieve the records, and really "
                       "that is kind of the whole workflow there.\"*\n")
    _, soft, _ = L.lint(_pkg(tmp_path_global(), t))
    assert any(i.startswith("AGENT") for i in soft)


def test_texture_findings_are_advisory_until_strict_texture():
    """Hard-failing a doc two days before a real interview is how a gate gets
    bypassed permanently, so these land advisory and are promoted deliberately."""
    t = _prep(must_say="## The one line that must be said\n\n"
                       "> *\"So I own them in production rather than handing them "
                       "over, and that is really the whole point of it.\"*\n")
    pkg = _pkg(tmp_path_global(), t)
    hard, soft, _ = L.lint(pkg)
    assert not hard and any(i.startswith("VOICE") for i in soft)
    hard2, _, _ = L.lint(pkg, strict_texture=True)
    assert any(i.startswith("VOICE") for i in hard2)


_TMP_SEQ = [0]


def tmp_path_global():
    import tempfile
    _TMP_SEQ[0] += 1
    return Path(tempfile.mkdtemp(prefix=f"prep{_TMP_SEQ[0]}_"))
