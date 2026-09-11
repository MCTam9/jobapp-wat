"""Unit tests for the writing-quality gate (tools/quality/lint_application.py).

The pure checks are tested against synthetic documents, so a regression in the gate
fails HERE rather than by letting another fabrication reach a submitted application.
Fit measurement is excluded: it shells out to Chrome and is covered by live use.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "quality"))

import lint_application as L  # noqa: E402


# --------------------------------------------------------------------------- #
# TRUTH — the check that would have caught Cursor, the AWS certification and OpenAI
# --------------------------------------------------------------------------- #
def test_truth_flags_tech_absent_from_canon():
    docs = {"CV.md": "I use Cursor daily and deploy on AWS."}
    canon = "python react next.js claude code gemini vercel"
    issues = L.check_truth(docs, canon)
    joined = " ".join(issues)
    assert "Cursor" in joined and "AWS" in joined
    assert all(i.startswith("TRUTH:") for i in issues)


def test_truth_passes_when_evidenced():
    docs = {"CV.md": "I build with React, Next.js and Claude Code."}
    canon = "react next.js claude code python"
    assert L.check_truth(docs, canon) == []


def test_truth_is_word_bounded_not_substring():
    # 'React' must not be satisfied by, nor flagged from, an unrelated longer word
    docs = {"CV.md": "The reaction was positive."}
    assert L.check_truth(docs, "python") == []


def test_truth_catches_openai_specifically():
    # The real 31/07/2026 case: OpenAI claimed across 20 files, never used.
    docs = {"CV.md": "LLM applications against the OpenAI and Anthropic APIs."}
    canon = "anthropic claude gemini python"
    assert any("OpenAI" in i for i in L.check_truth(docs, canon))


# --------------------------------------------------------------------------- #
# AI-NESS
# --------------------------------------------------------------------------- #
def test_em_dash_is_flagged():
    issues = L.check_ai_ness("A sentence — with an em-dash.")
    assert any("em-dash" in i for i in issues)


def test_en_dash_numeric_range_is_allowed():
    issues = L.check_ai_ness("It cut a 2–3 day process to 20 minutes.")
    assert not any("em-dash" in i for i in issues)


def test_aphoristic_closer_flagged():
    issues = L.check_ai_ness("The broader lesson I took from it is that shipping is the start.")
    assert any("aphoristic closer" in i for i in issues)


def test_mirror_jd_opener_flagged():
    issues = L.check_ai_ness("You are looking for someone hands-on. That is exactly the work I do.")
    assert any("mirror-the-JD" in i for i in issues)


def test_clean_letter_has_no_ai_ness_issues():
    assert L.check_ai_ness("I built the pipeline in Python. It runs in production.") == []


# --------------------------------------------------------------------------- #
# CONFIDENCE
# --------------------------------------------------------------------------- #
def test_gap_confession_flagged():
    issues = L.check_confidence("I am keen to work under the guidance of senior engineers.")
    assert any("gap confession" in i for i in issues)


def test_currently_extending_flagged_in_letter():
    # The invented "Currently extending: AWS certification" class of claim.
    issues = L.check_confidence("Currently extending into cloud certification.")
    assert any("gap confession" in i for i in issues)


def test_expanded_do_not_yet_is_flagged():
    """The Studio Jayga letter confessed the JD's ESSENTIAL tool and passed the gate:
    the pattern matched only the contracted "I don't yet"."""
    issues = L.check_confidence("I do not yet work in Vectorworks.")
    assert any("gap confession" in i for i in issues)


def test_will_be_straight_about_is_flagged():
    for text in ("so I will be straight about that",
                 "I'll be honest about the gap",
                 "I am going to be upfront about it"):
        assert any("gap confession" in i for i in L.check_confidence(text)), text


def test_hedge_flagged():
    issues = L.check_confidence("I would welcome the chance to discuss the role.")
    assert any("hedge" in i for i in issues)


def test_confident_letter_passes():
    assert L.check_confidence("I built it and I keep it running. I'd like to walk you through it.") == []


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def test_strip_markdown_drops_headings_and_bold_leadins():
    out = L.strip_markdown("# NAME\n\n---\n\n**Lead-in:** body text here")
    assert "NAME" not in out and "Lead-in" not in out and "body text here" in out


def test_jd_match_reports_covered_and_missing():
    docs = {"CV.md": "Python SQL retrieval augmented generation agent workflows"}
    jd = ("Strong Python and SQL across data pipelines and retrieval workflows\n"
          "Experience deploying Kubernetes clusters at scale in production\n")
    covered, missing = L.check_jd_match(docs, jd)
    assert any("Python" in c for c in covered)
    assert any("Kubernetes" in m for m in missing)


# --------------------------------------------------------------------------- #
# Multi-letter packages — a package may hold one letter per employer
# (CoverLetter_BailyGarner.md, CoverLetter_POD.md). Matching only the exact name
# "CoverLetter.md" skipped them entirely, and a hedge shipped in one unchecked.
# --------------------------------------------------------------------------- #
def _pkg(tmp_path, files):
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    return tmp_path


def test_every_letter_in_the_package_is_checked(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(L, "measure_fit", lambda p: (1, 1.0))
    monkeypatch.setattr(L, "canonical_corpus", lambda: "python rhino grasshopper")
    _pkg(tmp_path, {
        "CV.md": "Rhino and Grasshopper work.",
        "CoverLetter_Clean.md": "I built the thing in Rhino.",
        "CoverLetter_Hedged.md": "I would welcome the chance to discuss the role.",
    })
    monkeypatch.setattr(sys, "argv", ["lint", "--package", str(tmp_path)])
    rc = L.main()
    out = capsys.readouterr().out
    assert rc == 1, "a hedge in a per-employer letter must still fail the gate"
    assert "CoverLetter_Hedged.md" in out, "the failing letter must be named"


def test_letter_filename_is_appended_not_prepended(tmp_path, monkeypatch, capsys):
    """The hard-fail test keys off the CATEGORY prefix, so prefixing the filename
    would silently downgrade a CONFIDENCE failure to advisory."""
    monkeypatch.setattr(L, "measure_fit", lambda p: (1, 1.0))
    monkeypatch.setattr(L, "canonical_corpus", lambda: "python")
    _pkg(tmp_path, {
        "CV.md": "Python work.",
        "CoverLetter_A.md": "Straightforward Python delivery.",
        "CoverLetter_B.md": "I would welcome the chance to discuss this.",
    })
    monkeypatch.setattr(sys, "argv", ["lint", "--package", str(tmp_path)])
    L.main()
    line = next(l for l in capsys.readouterr().out.splitlines() if "hedge" in l)
    assert line.strip().startswith("! CONFIDENCE:")


def test_single_letter_message_is_unchanged(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(L, "measure_fit", lambda p: (1, 1.0))
    monkeypatch.setattr(L, "canonical_corpus", lambda: "python")
    _pkg(tmp_path, {"CV.md": "Python.", "CoverLetter.md": "I would welcome the chance."})
    monkeypatch.setattr(sys, "argv", ["lint", "--package", str(tmp_path)])
    L.main()
    assert "[CoverLetter.md]" not in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# Document classes. Beacon Systems's ScreenerAnswers.md was SENT to an employer and
# never passed the gate at all, because the glob matched only CV*/CoverLetter*.
# --------------------------------------------------------------------------- #
def test_unknown_filenames_are_gated_not_skipped():
    assert not L.is_internal("ScreenerAnswers.md")
    assert not L.is_internal("Portfolio.md")
    assert L.doc_class("ScreenerAnswers.md") == "prose"


def test_internal_notes_are_not_gated():
    for name in ("Notes.md", "InterviewPrep.md", "JD.md", "research-log.md", "README.md"):
        assert L.is_internal(name), name


def test_rehearsal_artifacts_are_internal_even_with_a_company_or_round_prefix():
    """Prep docs, cue cards and transcripts are never sent, and they routinely carry
    a prefix, so a startswith match misses every one of them. The consequence was
    real: a package hard-failed on an em-dash inside a document only the user reads,
    and a verbatim transcript would have been gated as if the interviewer's words
    were the candidate's own prose."""
    for name in ("CallPrep.md", "CueCard.md", "Acme_CallPrep.md",
                 "CueCard_R2_Competency.md", "CallSheet.md", "VoicePrep.md",
                 "VoiceCueCard.md", "VideoPrep.md", "TestPrep.md",
                 "CallTranscript_2026-09-09_screen.md", "Transcript.md",
                 "CallReview_2026-09-03.md", "ModelAnswers_2026-09-03.md",
                 "RevisionPack.md", "ThinkAloud_Practice.md", "Debrief.md"):
        assert L.is_internal(name), name


def test_documents_the_user_actually_sends_stay_gated():
    """The other half of the pair, and the one that matters. Widening the deny list
    is how a screener answer sheet reaches an employer without passing the truth
    gate, so every artifact that leaves the machine must still be linted."""
    for name in ("CV.md", "CoverLetter.md", "ScreenerAnswers.md",
                 "ApplicationAnswers.md", "FormFill_MyExperience.md",
                 "FollowUpLetter.md", "FollowUp_2026-08-21_Acme.md",
                 "Reply_2026-09-05_rejection.md", "Withdrawal_2026-08-28.md",
                 "InterviewPresentation.md", "Portfolio.md"):
        assert not L.is_internal(name), name


def test_doc_class_splits_cv_letter_prose():
    assert L.doc_class("CV.md") == "cv"
    assert L.doc_class("CoverLetter_POD.md") == "letter"
    assert L.doc_class("ApplicationAnswers.md") == "prose"


# --------------------------------------------------------------------------- #
# Negation. Widening the gate flagged a scrupulously honest screener answer 14
# times; the only way to pass would have been to delete the honest negative.
# --------------------------------------------------------------------------- #
def test_disclaimed_tech_is_not_a_truth_failure():
    docs = {"CV.md": "I haven't used LangGraph. My RAG work uses direct API calls."}
    assert L.check_truth(docs, "python react") == []


def test_a_confirmed_no_block_scopes_its_bullets():
    docs = {"CV.md": "CONFIRMED NO (searched every project; no library, no usage)\n"
                     "- LangGraph, Pinecone, MLflow\n"
                     "  Spark, Databricks\n"}
    assert L.check_truth(docs, "python") == []


def test_a_plain_positive_claim_is_still_caught():
    """Every fabrication that actually shipped was a positive claim with no
    negation anywhere, so the negation carve-out cannot hide one."""
    for text in ("I use Cursor daily.",
                 "Currently extending: Cloud platform certification (AWS).",
                 "Built with the OpenAI and Claude APIs."):
        assert L.check_truth({"CV.md": text}, "python claude code gemini"), text


# --------------------------------------------------------------------------- #
# Declared to-dos. A learnable JD skill BELONGS on the CV as "Currently building:
# X" (cv-jd-learnable-skills). Gating that as a fabrication failed the honest
# framing while the flat claim passed, which is backwards.
# --------------------------------------------------------------------------- #
def test_currently_building_passes_when_declared_in_the_profile():
    docs = {"CV.md": "**Currently building:** PyTorch and NumPy for model training."}
    assert L.check_truth(docs, "python", {"pytorch", "numpy"}) == []


def test_currently_building_fails_when_not_declared():
    docs = {"CV.md": "**Currently building:** PyTorch and NumPy for model training."}
    issues = L.check_truth(docs, "python", set())
    assert any("currently_learning" in i for i in issues)
    assert all(i.startswith("TRUTH:") for i in issues)


def test_a_declared_learning_term_is_still_not_experience():
    """The whole point: 'Currently building: PyTorch' is fine, 'I built it in
    PyTorch' is not, even with PyTorch on the learning list."""
    docs = {"CV.md": "Built and deployed production models in PyTorch."}
    issues = L.check_truth(docs, "python", {"pytorch"})
    assert any("NOT in any canonical source" in i for i in issues)


def test_the_learning_list_is_not_part_of_the_canonical_corpus(monkeypatch):
    """If it were, declaring PyTorch as a to-do would silently evidence it as
    experience everywhere."""
    monkeypatch.setattr(L, "_profile", lambda: {"skills": ["Python"],
                                                L.LEARNING_KEY: ["PyTorch"]})
    assert "pytorch" not in L.canonical_corpus()


def test_negation_does_not_swallow_a_following_paragraph():
    docs = {"CV.md": "I have not used Docker.\n\nI use Cursor daily.\n"}
    assert any("Cursor" in i for i in L.check_truth(docs, "python"))


# --------------------------------------------------------------------------- #
# JD capture (2026-08-07). The JD lived only in disposable .tmp/ files, so it was
# gone by interview time. A package must now carry it, and the gate is HARD
# because prose guidance is what produced 118 packages with no JD in any of them.
# --------------------------------------------------------------------------- #
def _linted(tmp_path, monkeypatch, capsys, files, argv_extra=()):
    monkeypatch.setattr(L, "measure_fit", lambda p: (1, 1.0))
    monkeypatch.setattr(L, "canonical_corpus", lambda: "python rhino grasshopper")
    _pkg(tmp_path, files)
    monkeypatch.setattr(sys, "argv",
                        ["lint", "--package", str(tmp_path), *argv_extra])
    rc = L.main()
    return rc, capsys.readouterr().out


_CLEAN = {"CV.md": "Python and Rhino work.", "CoverLetter.md": "I built it in Rhino."}


def test_missing_jd_fails_the_gate(tmp_path, monkeypatch, capsys):
    rc, out = _linted(tmp_path, monkeypatch, capsys, dict(_CLEAN))
    assert rc == 1, "a package with no JD.md must not pass"
    assert "JD: no JD.md" in out
    assert "save_jd.py" in out, "the failure must name the tool that fixes it"


def test_allow_missing_jd_escapes_the_gate(tmp_path, monkeypatch, capsys):
    rc, out = _linted(tmp_path, monkeypatch, capsys, dict(_CLEAN),
                      argv_extra=["--allow-missing-jd"])
    assert rc == 0, out


def test_package_jd_is_used_for_the_match_report(tmp_path, monkeypatch, capsys):
    files = dict(_CLEAN)
    files["JD.md"] = ("# Role\n\n---\n\n"
                      "Strong Python and Rhino scripting across live projects\n"
                      "Experience deploying Kubernetes clusters at scale in production\n")
    rc, out = _linted(tmp_path, monkeypatch, capsys, files)
    assert rc == 0, out
    assert "JD match (JD.md)" in out, "the package's own JD must drive the report"
    assert "SKIPPED" not in out
    assert "Kubernetes" in out, "an unevidenced JD line should be reported"


def test_jd_content_is_never_gated_for_truth(tmp_path, monkeypatch, capsys):
    """The JD is the EMPLOYER's prose. Gating it would fail every package whose
    advert names a tool they does not have, and the only way to pass would be to
    edit the employer's words."""
    files = dict(_CLEAN)
    files["JD.md"] = "We use Kubernetes, Terraform and Databricks daily."
    rc, out = _linted(tmp_path, monkeypatch, capsys, files)
    assert rc == 0, out
    assert "TRUTH" not in out
    assert "internal, not gated: JD.md" in out


def test_jd_body_strips_the_save_jd_header():
    """The header is provenance, not requirements; scoring it reports 'Link:**' and
    'Location: London' as unevidenced asks."""
    text = ("# AI Engineer\n\n**Company:** X\n**Link:** https://x.test/1\n"
            "**Captured:** 2026-08-07\n\n---\n\nYou will build agents in Python.\n")
    body = L.jd_body(text)
    assert "You will build agents" in body
    assert "**Link:**" not in body and "**Captured:**" not in body


def test_jd_body_leaves_a_plain_text_jd_alone():
    """A hand-made .txt passed with --jd has no header to strip, and a JD that
    merely contains a --- rule must not be truncated."""
    for text in ("Requirements\n\n---\n\n3 years Python\n", "Plain JD text\n"):
        assert L.jd_body(text) == text


def test_the_jd_filename_agrees_across_the_two_tools():
    """save_jd.py writes it and the linter demands it; a silent divergence would
    make the gate unfailable."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "generate"))
    import save_jd

    assert save_jd.JD_FILENAME == L.JD_FILENAME


# --------------------------------------------------------------------------- #
# FORMAT — the A Levels line must carry the school name
# --------------------------------------------------------------------------- #
def test_a_levels_line_must_carry_clifton_college():
    """A stale workflow instruction ('**A Levels** / A*A*A*A') dropped the school
    name from 66 submitted CVs across June-August 2026. The canonical entry is
    '**Clifton College** / A Levels A*A*A*A'; any other A Levels form hard-fails."""
    bad = {"CV.md": "## EDUCATION\n\n**A Levels** / A*A*A*A\n"}
    issues = L.check_a_levels_line(bad)
    assert issues and issues[0].startswith("FORMAT")
    good = {"CV.md": "## EDUCATION\n\n**Clifton College** / A Levels A*A*A*A\n"}
    assert L.check_a_levels_line(good) == []
    # A CV with no A Levels line at all is not the linter's business here.
    assert L.check_a_levels_line({"CV.md": "## EDUCATION\n\n**RCA** / MA\n"}) == []
    # Only CVs are gated: a letter mentioning A Levels in prose is fine.
    assert L.check_a_levels_line({"CoverLetter.md": "my A Levels were..."}) == []


# ------------------------------------------------------- unfinished documents
def _codes(issues):
    return {i.split(":", 1)[0] for i in issues}


def test_bracketed_placeholder_is_caught():
    """The failure this check exists for: a links field sent with the links missing."""
    docs = {"ApplicationAnswers.md": "> **fairhaven.example** (public): [URL]"}
    assert "PLACEHOLDER" in _codes(L.check_placeholders(docs))


def test_a_handoff_marker_is_an_advisory_not_a_hard_failure():
    """"NEEDS YOUR INPUT" REPLACES an answer rather than sitting inside one: it is
    addressed to the user and never pasted anywhere. One worksheet was flagged as
    the same defect as a real placeholder and it was not: it had correctly handed
    back a holiday date, which is a fact only the user holds. Making this hard
    would fail every worksheet that does the right thing, which teaches the author
    to bypass the gate."""
    docs = {"ApplicationAnswers.md": "**NEEDS YOUR INPUT.** I do not have your calendar."}
    assert L.check_placeholders(docs) == []
    assert "HANDOFF" in _codes(L.check_handoffs(docs))


def test_a_placeholder_embedded_in_an_answer_is_still_hard():
    """The real defect: a stand-in sitting INSIDE text meant to be pasted verbatim."""
    docs = {"ApplicationAnswers.md": "> **fairhaven.example** (public, design): [URL]"}
    assert "PLACEHOLDER" in _codes(L.check_placeholders(docs))


def test_todo_markers_are_caught():
    for marker in ("TODO", "TBD", "FIXME"):
        docs = {"CoverLetter.md": f"I led the project. {marker} add the number here."}
        assert "PLACEHOLDER" in _codes(L.check_placeholders(docs)), marker


def test_a_real_markdown_link_is_not_a_placeholder():
    """"[URL](https://...)" is a finished link, not an unfilled one, and a two-letter
    bracket like a country code is not a marker either."""
    docs = {"CV.md": "[URL](https://example.com) and London [UK] and A*A*A*A"}
    assert L.check_placeholders(docs) == []


def test_a_finished_document_passes():
    docs = {"CoverLetter.md": "I built the pipeline and it cut the work to twenty minutes."}
    assert L.check_placeholders(docs) == []


def test_placeholder_is_a_hard_failure_not_an_advisory():
    """A soft warning is what the old behaviour effectively was: the marker was
    visible in the file and the package still shipped."""
    src = (Path(__file__).resolve().parents[2] / "tools" / "quality"
           / "lint_application.py").read_text()
    hard = [ln for ln in src.splitlines() if 'i.startswith(("TRUTH"' in ln]
    assert hard and "PLACEHOLDER" in hard[0]


# ---------------------------------------------------- SPECIFICITY (advisory)
# "Reads like a template" is the complaint every letter generator collects, and
# the gate had no measure of it. These fixtures are the shape of a real letter:
# header, salutation, subject, opener (exempt, it sets the frame), body, closer.
def _letter(*paragraphs: str) -> str:
    head = ("# A CANDIDATE\nLondon, UK\n\n---\n\nAcme\nLondon\n\nDear Acme Team,\n\n"
            "**Re: Product Engineer**\n\nYou build tools for repairers, which is the "
            "kind of user I have spent two years designing for.\n\n")
    return head + "\n\n".join(paragraphs) + "\n\nYours sincerely,\n\nA Candidate\n"


_TEMPLATE = ("**What draws me to you:** I am drawn to the way your team combines rigour "
             "with pace, and to the care you take over the details of the craft. That "
             "is the environment where I do my best work and where I would grow fastest.")


def test_three_contrast_frames_are_flagged_as_ai_ness():
    """The tic a reader named on 2026-09-10: "X rather than Y" repeated until it is
    the document's default sentence shape. Threshold set from the corpus, where 143
    of 166 sent letters carry two or fewer."""
    txt = ("I own them in production rather than handing them over. The work is "
           "computational rather than stylistic. I build rather than buy.")
    assert any("contrast frames" in i for i in L.check_ai_ness(txt))


def test_one_contrast_frame_is_not_flagged():
    """One is often the clearest way to say the thing, and the check must not push
    the writing into contortions to avoid it."""
    txt = "Most of the hard parts are legal, not technical. I build rather than buy."
    assert not any("contrast frames" in i for i in L.check_ai_ness(txt))


def test_not_just_only_counts_when_it_is_actually_a_contrast():
    """"not just" needs its second half. "It was not just luck." on its own is a
    plain sentence and must not be counted."""
    framed = ("I wrote it not just to ship but to last. It is not a framework, it "
              "is a harness. Built rather than bought.")
    assert any("contrast frames" in i for i in L.check_ai_ness(framed))
    plain = "It was not just luck. The gate caught it. Nothing else did."
    assert not any("contrast frames" in i for i in L.check_ai_ness(plain))


def test_a_template_paragraph_names_nothing_and_is_flagged():
    issues = L.check_specificity(_letter(_TEMPLATE), projects=set(), jd_tech=set())
    assert issues and issues[0].startswith("SPECIFICITY:")
    # Reported by its first eight words, so the author can find it without a line
    # number. The bold lead-in label counts as words: it is what the eye lands on.
    assert "What draws me to you: I am drawn" in issues[0]


def test_a_paragraph_carrying_a_number_passes():
    para = ("**What I built:** I am drawn to the way your team works, so I built the "
            "same way. The design system underneath it carries 117 semantic tokens.")
    assert L.check_specificity(_letter(para), set(), set()) == []


def test_a_named_project_passes():
    para = ("**What I built:** I am drawn to the way your team works, so I built the "
            "same way. For arch-ive I built the design system underneath the app.")
    assert L.check_specificity(_letter(para), {"arch-ive", "cinque"}, set()) == []


def test_a_technology_the_jd_named_passes():
    para = ("**How I work:** I am drawn to the way your team works, so I work the same "
            "way. Everything I ship goes out through Playwright before it ships.")
    assert L.check_specificity(_letter(para), set(), {"playwright"}) == []
    # ... and the same paragraph fails for a JD that never asked for it: the point is
    # that the EMPLOYER named the tool, not that the sentence contains a proper noun.
    assert L.check_specificity(_letter(para), set(), {"kubernetes"})


def test_a_year_on_its_own_is_not_a_number():
    """"Since 2023" is a date stamp, not a measurement, and every vague paragraph can
    acquire one for free. If a bare year counted, the check would be trivially passable."""
    para = ("**What draws me to you:** I have followed your work since 2023 and I am "
            "drawn to the way your team combines rigour with pace. That is where I work "
            "best.")
    issues = L.check_specificity(_letter(para), set(), set())
    assert issues and "SPECIFICITY" in issues[0]


def test_the_signoff_and_salutation_are_exempt():
    """A letter whose every body paragraph is concrete must lint clean, however
    template-shaped its fixtures are: 'Dear Northgate Team,' and 'Yours sincerely,'
    name nothing by design."""
    para = ("**What I built:** I built the pipeline end to end. It cut a 3 day process "
            "to 20 minutes.")
    letter = _letter(para).replace("Acme", "Northgate")
    assert L.check_specificity(letter, set(), set()) == []
    paras = L.letter_paragraphs(letter)
    joined = " ".join(paras)
    assert "Dear Northgate" not in joined and "Yours sincerely" not in joined
    assert "Re: Product Engineer" not in joined


def test_the_opening_paragraph_is_exempt():
    """The opener frames the application; the argument is what follows it."""
    assert L.check_specificity(_letter() + "", set(), set()) == []


_CLOSER = ("I would like to show you the permission model, and talk about what a "
           "junior engineer on your team would own. My CV is attached.")


def test_the_closing_paragraph_is_exempt_once_there_is_a_body():
    """The first live run flagged the same two-sentence closer on four of five
    letters and nothing else. A hinge is not an argument; the body between the
    opener and the closer is what has to name something."""
    para = "**What I built:** The design system underneath it carries 117 semantic tokens."
    assert L.check_specificity(_letter(para, _CLOSER), set(), set()) == []
    # ...and exempting the closer does not let a template body through.
    issues = L.check_specificity(_letter(_TEMPLATE, _CLOSER), set(), set())
    assert len(issues) == 1 and "What draws me to you" in issues[0]


def test_a_two_paragraph_letter_still_gates_its_second_paragraph():
    """With no body between them, the second paragraph is the argument, not a hinge."""
    assert L.check_specificity(_letter(_TEMPLATE), set(), set())


def test_specificity_is_advisory_not_a_hard_failure():
    """It graduates to hard after ten packages, the way check_handoffs is intended to.
    Until then it must not be in the hard-fail tuple: a check that fails a package on
    its first day trains the author to pad a paragraph with a number to get past it,
    which is the failure mode it exists to catch, wearing a digit."""
    src = (Path(__file__).resolve().parents[2] / "tools" / "quality"
           / "lint_application.py").read_text()
    hard = [ln for ln in src.splitlines() if 'i.startswith(("TRUTH"' in ln]
    assert hard and "SPECIFICITY" not in hard[0]


def test_project_tokens_keeps_the_name_and_drops_the_gloss():
    """A profile project reads '<name>, dash, <gloss>'. The gloss is prose: if it were
    tokenised, 'agent harness for an applied-AI pipeline' would make any paragraph
    about agents read as specific."""
    prof = {"projects": [{"name": "Beacon — agent harness for a pipeline"},
                         {"name": "arch-ive — a queryable knowledge base"},
                         {"name": "Casting Calculator (client work)"}]}
    toks = L.project_tokens(prof)
    assert "beacon" in toks and "arch-ive" in toks and "casting" in toks
    assert "harness" not in toks and "queryable" not in toks
    assert "calculator" not in toks  # generic half of a title


def test_jd_technologies_narrows_to_names():
    jd = ("We are looking for an engineer with strong experience of TypeScript and "
          "Playwright in production, who can collaborate closely with designers.\n"
          "Experience of building and shipping a design system is a plus.\n")
    tech = L.jd_technologies(jd)
    assert "typescript" in tech and "playwright" in tech
    assert "collaborate" not in tech and "experience" not in tech
