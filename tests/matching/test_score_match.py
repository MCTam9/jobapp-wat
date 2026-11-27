"""Regression tests for the score_match matcher fix (2026-07-29).

Locks the two defects that made a strong fit (Orbital) score 4:
  - short tokens matched inside unrelated words ('ai' in 'detail'/'email');
  - punctuation/spacing variants and high-value synonyms were missed.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "matching"))
from score_match import (build_matchers, score_job, extract_level,  # noqa: E402
                         profile_traits, role_profile, workflow_profile,
                         _norm, _covers)

PROFILE_KW = [
    "ai agents", "llm", "react", "next.js", "typescript", "full-stack",
    "real estate investment", "python", "revit", "sql",
]
M = build_matchers(PROFILE_KW)


def _hits(text):
    return {kw for kw, rx in M if rx.search(_norm(text))}


def test_short_token_not_matched_inside_words():
    # 'ai' must NOT fire on detail/email/chair/staircase; 'sql' not inside 'mysql-ish' prose.
    assert not _hits("we detail our email campaign in a chair by the staircase")


def test_bare_ai_synonym_credits_ai_agents():
    assert "ai agents" in _hits("strong enthusiasm for AI in production")
    assert "ai agents" in _hits("we use artificial intelligence heavily")


def test_react_and_nextjs_variants():
    assert "react" in _hits("built with ReactJS")
    assert "react" in _hits("built with React")
    assert "next.js" in _hits("shipped on Next.js")
    assert "next.js" in _hits("shipped on nextjs")
    assert "next.js" in _hits("shipped on next js")


def test_real_estate_synonym():
    assert "real estate investment" in _hits("software for commercial real estate law")


def test_word_boundary_keeps_sql_clean():
    assert "sql" in _hits("experience with SQL databases")
    assert "sql" not in _hits("a mysqlish orm wrapper")  # no standalone 'sql' token


def test_strong_jd_beats_control_and_scores_fairly():
    strong = {"position": "Product Engineer",
              "description": "Build with React, TypeScript or Next.js; integrate AI models "
                             "into production; real estate domain."}
    control = {"position": "Office Administrator",
               "description": "attention to detail across email campaigns; chair meetings; "
                              "maintain a logistics spreadsheet"}
    s_strong = score_job(strong, M)["score"]
    s_control = score_job(control, M)["score"]
    assert s_control == 0
    # Threshold lowered 40 -> 30 with the 2026-08-08 asymptotic curve, NOT because the
    # bar moved but because this fixture is a ONE-LINE synthetic JD worth raw=5, while
    # a real JD in the same batch scores raw 10-19. Under the old hard clip raw=5 hit
    # 50; under the curve it is 37. The property being tested is unchanged: a genuine
    # multi-skill fit is a clear contender, far above an unrelated role at 0.
    assert s_strong >= 30
    assert s_strong > s_control * 3 if s_control else s_strong > 0


def test_full_jd_score_never_saturates():
    """The defect the curve replaced: `min(1, raw/10)` clipped everything with 10+
    weighted hits to exactly 100, so 26 of 137 real roles tied and the number could
    not rank them. More evidence must ALWAYS score strictly higher."""
    def s(desc):
        return score_job({"position": "AI Engineer", "description": desc}, M)["score"]

    good = ("python react typescript next.js llm rag ai agents api github postgresql "
            "fastapi playwright pytest tailwind css vercel stripe")
    better = good + " grasshopper rhino parametric revit bim excel power query sql"
    assert s(good) < s(better) < 100, "score must keep discriminating and stay under 100"


def test_level_extraction_ignores_non_experience_years():
    """Monzo's "grown a lot in the last 10 years" and "16-17 year olds" were parsed as
    a 10-year hiring bar, demoting three real roles by up to 41 points."""
    company_copy = ("Our product offering has grown a lot in the last 10 years in the UK. "
                    "We also offer accounts for 16-17 year olds.")
    assert extract_level("Credit Analyst", company_copy)["min_years"] is None
    real_bar = "You will have 4+ years of commercial experience building web apps."
    assert extract_level("Engineer", real_bar)["min_years"] == 4


def test_level_extraction_reads_a_spelled_out_year_bar():
    """TEO Architects (2026-08-11) asked for "a minimum of three years' post-Part 2
    experience". The digits-only pattern read NO bar, so the ad kept its +10 junior
    bonus for the words "Part 2" and out-scored roles that spell the same bar in
    numerals. Architecture ads write the figure out far more often than tech ads do."""
    spelled = ("Part 2 qualification with a minimum of three years' post-Part 2 "
               "experience across RIBA stages.")
    assert extract_level("Part 2 Architectural Assistant", spelled)["min_years"] == 3
    assert extract_level("Architect", "five to seven years of industry experience"
                         )["min_years"] == 5
    # The experience-cue guard still applies to words: prose years are not a bar.
    assert extract_level("Architect", "The practice was founded three years ago."
                         )["min_years"] is None


def test_level_extraction_reads_n_or_more_years():
    """Found tailoring on 2026-09-15. "Five or more years of experience in Marketing
    Operations" parsed as NO bar, because the pattern allowed a "+" between the
    figure and the noun but not the words that mean the same thing. The role wanted
    five years in a profession the candidate has never worked in and scored as
    though it were open to anyone. "5 years or more" already matched, since there
    the figure and the noun are adjacent; the two phrasings must score alike."""
    for text, want in [
        ("Five or more years of experience in Marketing Operations.", 5),
        ("5 or more years of commercial experience.", 5),
        ("three or more years of professional experience in a similar role.", 3),
        ("4 years or more of hands-on experience.", 4),
        ("You will have 5+ years of relevant experience.", 5),
    ]:
        assert extract_level("Engineer", text)["min_years"] == want, text


def test_n_or_more_does_not_resurrect_the_company_copy_false_positives():
    """The two guards that cost real roles points must survive the widening."""
    assert extract_level("Engineer", "Over the next five years or more, the industry "
                         "is set to grow 3x.")["min_years"] is None
    assert extract_level("Analyst", "Our product has grown a lot in the last 10 "
                         "years of working in the UK.")["min_years"] is None
    assert extract_level("Architect", "The practice was founded three or more years "
                         "ago.")["min_years"] is None


def test_a_title_that_is_itself_a_ladder_scores_neither_end():
    """A London practice advertised "Assistant architect, architect or senior
    architect" as ONE posting (2026-09-15). The ladder rule assumed a title is
    unambiguous about its own vacancy, so the title took -15 for "senior" and +10
    for "assistant" out of the same six words, netting -5 on a role whose entry
    rung is exactly his. Two rungs from different tiers is a job family."""
    from score_match import title_declares_a_ladder

    assert title_declares_a_ladder("Assistant architect, architect or senior architect")
    assert title_declares_a_ladder("Junior or Senior Data Engineer")
    assert title_declares_a_ladder("Graduate / Senior Designer")

    lvl = extract_level("Assistant architect, architect or senior architect",
                        "Strong design skills and advanced 3D modelling in Rhino.")
    assert lvl["level_ladder"] is True
    assert lvl["senior_title"] is False
    assert lvl["junior"] is False
    assert lvl["level_adjust"] == 0, "neither end of a ladder is knowable"


def test_ladder_detection_does_not_fire_on_an_ordinary_title():
    """Measured against all 417 tracker titles when this was written: exactly one
    fired, and it was a genuine two-rung advert. It needs a separator AND rungs
    from two different tiers, so one seniority word on its own is untouched."""
    from score_match import title_declares_a_ladder

    for title in ["Senior Full Stack Engineer - Managed Services",
                  "Part II Architectural Assistant",
                  "Architect/Architectural Assistant Part 2 - London",
                  "Senior Consultant / Consultant - Geospatial and Data Analytics",
                  "Lead Product Designer",
                  "AI Engineer, Biggy Engineering"]:
        assert not title_declares_a_ladder(title), title

    # And a plain senior title still takes its penalty.
    assert extract_level("Senior AI Engineer", "Build things.")["senior_title"] is True


def test_a_body_declared_seniority_survives_a_ladder_title():
    """Only the TITLE half is discarded. An advert whose body says "this is a
    senior role" is still making a claim about this posting."""
    lvl = extract_level("Assistant architect, architect or senior architect",
                        "We are looking for a senior architect to lead the studio.")
    assert lvl["senior_title"] is True


def test_level_reads_seniority_declared_only_in_the_body():
    """Aggregators rewrite titles: LinkedIn listed Geomiq's "Senior AI Automation
    Engineer" as plain "AI Automation Engineer", so a title-only check under-read the
    roles most worth filtering out."""
    body = "About us. The Role We're looking for a Senior AI Automation Engineer to join."
    assert extract_level("AI Automation Engineer", body)["senior_title"] is True
    # ...but working ALONGSIDE senior people is not a seniority bar on the candidate.
    junior = "You'll work alongside senior engineers as a junior developer."
    lvl = extract_level("Junior Developer", junior)
    assert lvl["senior_title"] is False and lvl["junior"] is True


def test_salary_above_band_demotes_a_topically_perfect_role():
    """Cuvva's "Full Stack Engineer" carries no seniority word and pays £72,000-82,500;
    WeDo's AI Product Engineer pays £120k. Both matched the stack almost perfectly."""
    desc = "Full stack role with react, typescript, python. Salary £72,000 - £82,500."
    lvl = extract_level("Full Stack Engineer", desc)
    assert lvl["max_salary"] == 82_500 and lvl["level_adjust"] < 0


def test_gaps_use_boundary_matching():
    job = {"position": "Engineer", "description": "python role",
           "jd_keywords": ["python", "kubernetes", "email campaigns"]}
    out = score_job(job, M)
    assert "python" not in out["gaps"]          # evidenced -> not a gap
    assert "kubernetes" in out["gaps"]           # genuinely missing -> a gap


def test_mentoring_juniors_is_not_a_junior_role():
    """"Mentor junior engineers" describes the team, not the candidate: &Dine and
    Tecknuovo both took the +10 junior credit from that phrase (2026-08-10) and two
    mid-level roles ranked as junior."""
    mid = "You will lead development across product areas and mentor junior engineers."
    assert extract_level("Full Stack Engineer", mid)["junior"] is False
    real = "We're looking for a junior engineer early in their career."
    assert extract_level("Junior Full Stack Engineer", real)["junior"] is True


def test_a_years_figure_in_company_copy_is_not_a_hiring_bar():
    """"Over the next five years, the industry is set to grow 3x" satisfied the
    experience cue on the word "industry", so an AI Engineer role at a
    fund-technology startup carried a five-year bar its JD never states and lost 24
    points (2026-09-05). next/last/past/coming measure a PERIOD, not a candidate."""
    copy = ("Asset management is one of the most influential forces in the global "
            "economy. Over the next five years, the industry is set to grow 3x.")
    assert extract_level("AI Engineer", copy)["min_years"] is None
    # The same sentence shape with a real bar still reads as one.
    assert extract_level("AI Engineer", "You have five years of industry experience."
                         )["min_years"] == 5


def test_a_counted_group_of_senior_people_is_not_a_seniority_bar():
    """"backed by 60+ senior executives from the industry" is an investor list in an
    About-us paragraph. It demoted the same role a further 5 points. A count in front
    of the word is always other people being tallied, never the vacancy."""
    about = ("We have raised $30M so far, with the backing of 60+ senior executives "
             "from the industry.")
    lvl = extract_level("AI Engineer", about)
    assert lvl["senior_body"] is False and lvl["level_adjust"] == 0
    # A role that declares itself senior in the body is still caught.
    assert extract_level("AI Engineer", "We are hiring a Senior AI Engineer."
                         )["senior_title"] is True


# --------------------------------------------------------------------------- #
# Role profiling (2026-09-05). Density measures whether a JD TALKS ABOUT things
# the candidate knows; it is blind to what KIND OF PERSON the role wants. A
# Forward Deployed Engineer advert named three technologies in 2,986 characters
# and scored 24, while a structurally identical role elsewhere scored 63 purely
# because its writer listed LLM vocabulary.
# --------------------------------------------------------------------------- #
BUILDER_PROFILE = {
    "experience": [{"title": "Founder / AI Systems",
                    "bullets": ["Direct end-to-end delivery, client liaison and "
                                "supplier negotiation."]}],
    "skills": {"soft": ["working in ambiguity", "problem framing",
                        "stakeholder management", "multidisciplinary coordination",
                        "visual + verbal communication"],
               "domain": ["computational design"]},
    "projects": [{"name": "Harness", "description": "Shipped an open-source repo."}],
}

# A JD written in BEHAVIOUR, naming almost no technology.
BEHAVIOUR_JD = (
    "You embed with a customer, define the problem with them, and build the "
    "production system that solves it. You own projects end to end, from first "
    "conversation to deployed system. Ambiguity is the default and nobody hands "
    "you a spec. Built for people who have been the single point of ownership: a "
    "technical founder, or a consultant who actually wrote the system. Strong "
    "proficiency in Python or TypeScript. Explaining a technical decision to a "
    "non-technical stakeholder matters here."
)


def test_the_profile_decides_its_own_traits():
    """Derived from the profile text, never asserted. An empty profile evidences
    nothing, so the dimension cannot silently credit a candidate."""
    have = profile_traits(BUILDER_PROFILE)
    assert {"ownership", "ambiguity", "founder", "customer_facing"} <= have
    # ...and the three discriminator traits are absent, which is what stops this
    # dimension being a constant that adds the same number to every role.
    assert not ({"team_leadership", "scale_reliability", "research_depth"} & have)
    assert profile_traits({}) == frozenset()


def test_a_behaviour_written_jd_is_no_longer_scored_as_a_near_miss():
    have = profile_traits(BUILDER_PROFILE)
    plain = score_job({"position": "Forward Deployed Engineer",
                       "description": BEHAVIOUR_JD}, M)
    profiled = score_job({"position": "Forward Deployed Engineer",
                          "description": BEHAVIOUR_JD}, M, have)
    assert plain["role_adjust"] == 0, "evidenced=None must opt out entirely"
    assert profiled["low_signal_jd"] is True, "this advert names almost no stack"
    assert profiled["role_coverage"] == 1.0
    assert profiled["fit_score"] >= plain["fit_score"] + 15


def test_a_role_wanting_traits_the_profile_lacks_gets_no_credit():
    """The mirror case, and the reason the taxonomy carries traits this profile
    does not have. Without them the dimension would add a constant."""
    jd = ("You will lead a team and mentor junior engineers, own the on-call "
          "rotation and incident response, and publish research papers on novel "
          "model architectures with reinforcement learning. Python, Kubernetes, "
          "PyTorch, Terraform, Postgres, Kafka, Datadog, Airflow.")
    out = score_job({"position": "Engineer", "description": jd}, M,
                    profile_traits(BUILDER_PROFILE))
    assert set(out["traits_wanted"]) >= {"team_leadership", "scale_reliability",
                                         "research_depth"}
    assert out["role_coverage"] == 0.0 and out["role_adjust"] < 0


def test_product_copy_about_scale_is_not_a_requirement_on_the_candidate():
    """"engage experts at scale" and "millions of candidates per week" describe the
    PRODUCT. Matching them fired scale_reliability on 11 of 19 adverts in one batch
    and dragged coverage down everywhere for no information. Same failure shape as
    reading "60+ senior executives" as a seniority bar."""
    product = ("Our platform helps investors find and engage experts at scale, "
               "touching millions of candidates per week.")
    assert "scale_reliability" not in role_profile("Engineer", product, frozenset())["traits_wanted"]
    real = "You will own the on-call rotation and our incident response process."
    assert "scale_reliability" in role_profile("Engineer", real, frozenset())["traits_wanted"]


def test_one_trait_is_too_little_to_judge_on():
    """Under two demanded traits the adjustment is skipped rather than guessed:
    one regex hit is a coin toss, not a profile of the role."""
    out = role_profile("Engineer", "You will own the outcome.", frozenset())
    assert out["role_coverage"] is None and out["role_adjust"] == 0


def test_a_stack_heavy_jd_weights_traits_far_less_than_a_behavioural_one():
    """Where a JD names a real stack, density already means something and traits
    are a modifier. Where it names nothing, traits carry the signal."""
    traits = ("You own the problem end to end, thrive in ambiguity, and work "
              "directly with customers.")
    stack = (" We use Python, TypeScript, React, Postgres, AWS, Docker, "
             "Kubernetes, Terraform, Kafka, Datadog.")
    have = profile_traits(BUILDER_PROFILE)
    lean = role_profile("Engineer", traits, have)
    rich = role_profile("Engineer", traits + stack, have)
    assert lean["low_signal_jd"] and not rich["low_signal_jd"]
    assert lean["role_adjust"] > rich["role_adjust"] * 2


def test_a_wide_band_is_judged_by_its_floor_not_its_ceiling():
    """A Design Engineer advert covering Junior through Staff paid GBP 56k-149k and
    took the full -20 for its Staff ceiling, on a posting whose entry rung is in
    range. A ceiling says what the role could pay someone else."""
    wide = "Compensation Range: £56K - £149K"
    lvl = extract_level("Design Engineer", wide)
    assert lvl["min_salary"] == 56_000 and lvl["max_salary"] == 149_000
    assert lvl["level_adjust"] == 0, "a level-spanning band must not be penalised"
    # A band that STARTS above the range is still caught, which is the point of it.
    high = extract_level("Product Engineer", "Compensation Range: £110K - £200K")
    assert high["min_salary"] == 110_000 and high["level_adjust"] == -20
    # Small print does not become the floor: budgets under £20k are ignored.
    perk = extract_level("Engineer", "£1000 setup budget. Salary £72,000 - £82,500.")
    assert perk["min_salary"] == 72_000 and perk["level_adjust"] == -12


def test_a_level_ladder_in_the_body_is_not_a_statement_about_this_posting():
    """One advert listed its whole family: "We've posted levels from Junior to
    Staff" and "This posting covers both Mid and Senior levels". That charged it -5
    for "Senior" and credited it +10 for "Junior", from two lines of the same list."""
    ladder = ("What Seniority Level To Apply For. We've posted levels from Junior to "
              "Staff. Junior Design Engineer - no more than 2 years. Design Engineer "
              "(This Posting) - This posting covers both Mid and Senior levels.")
    lvl = extract_level("Design Engineer", ladder)
    assert lvl["level_ladder"] is True
    assert lvl["senior_body"] is False and lvl["junior"] is False
    # A senior TITLE is unambiguous about its own posting and still counts.
    assert extract_level("Staff Design Engineer", ladder)["senior_title"] is True
    # ...and an ordinary advert is untouched by the rule.
    plain = extract_level("Engineer", "We are hiring a junior engineer.")
    assert plain["level_ladder"] is False and plain["junior"] is True


def test_architecture_adverts_reach_the_trait_dimension_at_all():
    """The taxonomy was tech-role shaped: an architecture practice advert in the
    2026-09-05 batch matched ZERO traits and fell back to bare density."""
    aec = ("Be involved in all project stages from concept to completion. Liaise "
           "with clients and be a point of contact. Participate in coordination "
           "meetings internally and externally. Strong design ability coupled with "
           "an eye for detail. Comfortable working independently or as part of a "
           "team. Provide guidance to less experienced technicians.")
    wanted = set(role_profile("Part 2 Architectural Assistant", aec, frozenset())["traits_wanted"])
    assert {"ownership", "customer_facing", "design_taste", "ambiguity",
            "translation", "team_leadership"} <= wanted


def test_a_range_too_wide_to_be_one_level_is_not_scored_at_all():
    """The employer published FOUR bands for one advert (senior in the capital
    £123-149k, senior elsewhere £114-138k, mid in the capital £72-88k, mid elsewhere
    £56-69k) and the aggregator flattened them to "£56K - £149K". The floor of that
    flattened range belongs to a different level in a different place from the
    ceiling: the rung this candidate would actually be offered starts £16k above the
    advertised "floor". Reading the ceiling over-penalised, reading the floor
    under-penalises, so refuse to score it and let the agent read the numbers."""
    flat = extract_level("Design Engineer", "Compensation Range: £56K - £149K")
    assert flat["salary_spans_levels"] is True and flat["level_adjust"] == 0
    # A band narrow enough to be one level still scores, which is the point of it.
    one = extract_level("Product Engineer", "Compensation Range: £110K - £200K")
    assert one["salary_spans_levels"] is False and one["level_adjust"] == -20
    tight = extract_level("Engineer", "Salary £72,000 - £82,500.")
    assert tight["salary_spans_levels"] is False and tight["level_adjust"] == -12
    # The real four-band block reaches the same verdict as the flattened one.
    four = extract_level("Design Engineer",
                         "L3 (Senior): London £123K - £149K. L3 (Senior): Other "
                         "£114K - £138K. L2 (Mid): London £72K - £88K. L2 (Mid): "
                         "Other £56K - £69K.")
    assert four["salary_spans_levels"] is True and four["level_adjust"] == 0


# ------------------------------------------------ how it is built, and what it tests
def _wp(text):
    return workflow_profile(text)


def test_ai_native_signals_raise_the_adjustment():
    w = _wp("You will use AI coding tools daily, build agentic workflows over MCP, "
            "and own our evaluation framework.")
    assert set(w["ai_signals"]) >= {"ai_tooling", "agentic", "evaluation"}
    assert w["ai_adjust"] > 0


def test_plural_mcps_still_signals_agentic():
    """A real advert said "APIs, MCPs and databases" and scored no agentic signal:
    `\\bMCP\\b` cannot match a trailing "s", because the boundary needs a
    non-word character and "s" is one. Same trailing-\\b bug as `\\bintroduc\\b`
    in the prep-doc gate. Costs a real adjustment on exactly the AI-native adverts
    the dimension exists to find."""
    assert "agentic" in _wp("Familiarity with web applications, APIs, MCPs "
                            "and databases.")["ai_signals"]
    assert "agentic" in _wp("You will build model context protocols for "
                            "our agents.")["ai_signals"]
    assert "agentic" in _wp("Experience with MCP is expected.")["ai_signals"]


def test_a_stated_whiteboard_round_is_penalised_heavily():
    """The format the candidate cannot clear, stated in the advert itself."""
    w = _wp("Process: a whiteboard-style interview with one of our senior engineers.")
    assert w["trad_swe_signals"] == ["whiteboard"]
    assert w["ai_adjust"] <= -12


def test_whiteboard_as_a_metaphor_is_not_a_format():
    """"from whiteboard to production" is ownership language. A first pass by hand
    read it as an interview format and nearly demoted the best-matched role."""
    assert _wp("You'll go from whiteboard to production and own the outcome."
               )["trad_swe_signals"] == []
    assert _wp("Each team meets fortnightly to whiteboard, plan and socialise."
               )["trad_swe_signals"] == []


def test_technical_challenge_needs_interview_context():
    """Marketing copy in a responsibilities list is not a stage."""
    assert _wp("Ideal for someone who enjoys solving complex technical challenges."
               )["trad_swe_signals"] == []
    assert "live_coding" in _wp(
        "Technical challenge with one of our Staff Engineers (1 hr)")["trad_swe_signals"]


def test_algorithms_as_a_bar_counts_but_as_product_copy_does_not():
    assert "algorithms" in _wp(
        "Solid understanding of data structures, algorithms, and system design."
    )["trad_swe_signals"]
    assert _wp("Our marketplace is powered by smart matching algorithms."
               )["trad_swe_signals"] == []


def test_a_cs_degree_gate_only_bites_when_the_equivalent_door_is_shut():
    """Every career-changer clears "or equivalent practical experience" and none
    clears a bare degree requirement, so the two must not score alike."""
    assert _wp("BSc in Computer Science required.")["trad_swe_signals"] == ["cs_gate"]
    assert _wp("Bachelor's degree in computer science, Software Engineering or "
               "equivalent practical experience")["trad_swe_signals"] == []


def test_a_format_outweighs_a_passing_mention():
    """Counting signals equally rated an advertised whiteboard round the same as a
    JD that merely mentions latency. It is not the same risk."""
    fmt = _wp("We run a whiteboard-style interview round.")["ai_adjust"]
    hint = _wp("You will work on distributed systems.")["ai_adjust"]
    assert fmt < hint < 0


def test_a_title_only_stub_gets_no_workflow_adjustment():
    """There is no JD to read, so the dimension must not invent one."""
    out = score_job({"position": "AI Engineer", "description": ""},
                    build_matchers(["python"]))
    assert out["ai_adjust"] == 0 and out["ai_signals"] == []


# --------------------------------------------------------------------------- #
# Coverage: a score with no JD behind it is a guess off a title (2026-09-15).
#
# The pre-rank has four possible values, so a --top cut lands inside a tie almost
# every time: on 2026-09-15 the top-15 boundary fell inside a 21-way tie at 33 and
# eight roles were excluded by input order with nothing said. And a title-only row
# sitting in the same table as a JD-backed one is indistinguishable once printed.
# --------------------------------------------------------------------------- #
def _run_main(tmp_path, jobs, extra_args=()):
    """Drive main() end to end over a temp file, capturing its exit code."""
    import json as _json
    import sys as _sys
    import score_match as S

    src = tmp_path / "in.json"
    src.write_text(_json.dumps(jobs), encoding="utf-8")
    out = tmp_path / "out.json"
    # The tracked sample profile, never the gitignored real one: a fresh clone (the
    # public mirror) has no profile/master_profile.json, and five tests failed there.
    sample = Path(__file__).resolve().parents[2] / "profile" / "master_profile.sample.json"
    argv = ["score_match.py", "--input", str(src), "--output", str(out),
            "--profile", str(sample), *extra_args]
    old = _sys.argv
    try:
        _sys.argv = argv
        code = S.main()
    finally:
        _sys.argv = old
    return code, _json.loads(out.read_text(encoding="utf-8"))


def test_a_top_cut_inside_a_tie_says_so(tmp_path, capsys):
    jobs = [{"company": f"Acme{i}", "position": "Python Developer",
             "link": f"https://fixture.co.uk/{i}"} for i in range(6)]
    code, kept = _run_main(tmp_path, jobs, ("--top", "2"))
    assert code == 0 and len(kept) == 2
    printed = capsys.readouterr().out
    assert "falls INSIDE a tie" in printed
    assert "dropped for no reason the score can defend" in printed


def test_no_tie_warning_when_the_cut_is_clean(tmp_path, capsys):
    jobs = [{"company": "Acme", "position": "Python Developer AI Engineer",
             "link": "https://fixture.co.uk/1"},
            {"company": "Northgate", "position": "Chef",
             "link": "https://fixture.co.uk/2"}]
    _run_main(tmp_path, jobs, ("--top", "1"))
    assert "falls INSIDE a tie" not in capsys.readouterr().out


def test_require_jd_refuses_a_shortlist_with_title_only_rows(tmp_path, capsys):
    from _cli import EXIT_NO

    jobs = [{"company": "Acme", "position": "AI Engineer",
             "link": "https://fixture.co.uk/1", "description": "We build agents in Python."},
            {"company": "Northgate", "position": "Product Engineer",
             "link": "https://fixture.co.uk/2"}]
    code, _ = _run_main(tmp_path, jobs, ("--require-jd",))
    assert code == EXIT_NO
    err = capsys.readouterr().err
    assert "REFUSING" in err and "Northgate" in err


def test_require_jd_passes_when_every_row_has_one(tmp_path):
    jobs = [{"company": "Acme", "position": "AI Engineer",
             "link": "https://fixture.co.uk/1", "description": "We build agents in Python."}]
    code, _ = _run_main(tmp_path, jobs, ("--require-jd",))
    assert code == 0


def test_coverage_line_names_why_each_row_has_no_jd(tmp_path, capsys):
    jobs = [{"company": "Acme", "position": "AI Engineer",
             "link": "https://fixture.co.uk/1", "description": "Agents in Python."},
            {"company": "Northgate", "position": "Engineer",
             "link": "https://fixture.co.uk/2", "_jd_blocked": True},
            {"company": "Beacon", "position": "Engineer",
             "link": "https://fixture.co.uk/3", "_jd_unfetched": "cap"}]
    _run_main(tmp_path, jobs)
    printed = capsys.readouterr().out
    assert "coverage: 1 of 3 carry a JD; 2 are TITLE-ONLY (1 blocked, 1 past a fetch cap)" in printed


def test_a_snippet_scores_but_is_not_a_jd():
    """Indeed embeds ~160 chars of the advert per search card. That is evidence,
    so a generic title is no longer scored on the title alone; it is not a JD, so
    the row stays title-only and still gets fetched."""
    matchers = build_matchers(["python", "react", "postgresql"])
    bare = score_job({"company": "Acme", "position": "Product Engineer",
                      "link": "https://fixture.co.uk/1"}, matchers, None)
    with_snip = score_job({"company": "Acme", "position": "Product Engineer",
                           "link": "https://fixture.co.uk/1",
                           "snippet": "Python and React on PostgreSQL."},
                          matchers, None)
    assert with_snip["score"] > bare["score"], "the snippet is evidence"
    assert with_snip["has_jd"] is False, "and it is not a JD"
    assert with_snip["has_snippet"] is True
    assert bare["has_snippet"] is False
    # Level/role/ai dimensions still refuse to read 160 characters as an advert.
    assert with_snip["fit_score"] == with_snip["score"]


def test_a_real_jd_wins_over_a_snippet_on_the_same_row():
    """If both are present the description is the truth; the snippet is a summary
    of it and must not be double-counted."""
    matchers = build_matchers(["python"])
    r = score_job({"company": "Acme", "position": "Engineer",
                   "link": "https://fixture.co.uk/1",
                   "description": "Python throughout.", "snippet": "Python."},
                  matchers, None)
    assert r["has_jd"] is True and r["has_snippet"] is False
