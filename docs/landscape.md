# The AI job-search landscape, and where this repo sits in it

This is a survey of the AI job-application products on the market in 2026, written
for anyone evaluating this repo as an engineering artefact rather than as one
person's job-search log. It covers what each category of product does well, where
each fails in ways that are now publicly documented, how the employer side has
responded, and the design principles this repo follows as a direct consequence.

## The landscape in one table

| Category | Products | What they do well | Where they fail |
|---|---|---|---|
| **Blasters** | LazyApply, Sonara, LoopCV, JobCopilot | Volume; lifetime pricing; a feeling of momentum | 1-6% callback rates; the same CV goes everywhere regardless of geography, seniority, or visa status; duplicate applications across boards; blank Workday fields; LinkedIn account bans; the applicant cannot see what was actually sent on their behalf. Sonara shut down mid-search in February 2024 and locked users out of their own data ([Jobscan](https://www.jobscan.co/blog/auto-apply-job-tools/), [Hiration](https://www.hiration.com/blog/ai-auto-apply-bots/)) |
| **Copilots** | Simplify, AIApply, Jobright | Simplify offers an honest free tier with 85-90% autofill on Greenhouse, Lever, and Ashby, plus a usable tracker. AIApply produces polished cover letters and imports a CV from LinkedIn. Jobright's match score shows its working and its visa filter has real logic behind it ([AutoApplier on AIApply](https://www.autoapplier.com/blog/aiapply), [AutoApplier on Simplify](https://www.autoapplier.com/blog/simplify-jobs), [Scoutify's Jobright review](https://scoutify.com/blog/jobright-review/)) | Cover letters "read like a template, recruiters notice"; letters lack projects and measurable outcomes; Jobright's CV assistant has been reported to invent skills the applicant does not have; the "agent" is marketed as autopilot but ships as autofill; credit-based billing produces surprise charges, and 72% of one-star reviews across these products are about billing or cancellation, not the product's core function; autofill on Workday sits near 70%, on iCIMS/Taleo nearer 40-50%; most of this category is US-only |
| **Trackers / CRM** | Teal, Huntr | Huntr pairs a Kanban board with a contacts CRM, follow-up reminders, and its own conversion data across users (targeted searches of 11-20 applications/week converted at 9.25% interview rate versus 2.58% at 100+/week). Teal scores a CV against each saved job description inside the tracker itself ([Huntr vs Teal](https://huntr.co/blog/huntr-vs-teal)) | Neither applies on the user's behalf; free tiers cap out fast; both require constant manual upkeep; neither learns from the outcomes recorded in its own tracker |
| **Two-sided AI recruiters** | Jack & Jill, Paraform, Mercor | A two-sided AI recruiter's flagship product takes a ten-minute conversational profile instead of a form, scans jobs daily, refines its matching from a simple thumbs-up/thumbs-down signal, shows salary benchmarks at the 50th and 90th percentile by role/level/location, offers mock interviews, and makes warm introductions instead of cold applications, free to the candidate, because it is paid by the employer side ([Jack and Jill](https://www.jackandjill.ai/jack), [TechCrunch on its $20M raise](https://techcrunch.com/2025/10/16/jack-jill-raises-20-million-to-bring-conversational-ai-to-job-hunting/), [Paraform's own comparison](https://www.paraform.com/blog/paraform-vs-jack-and-jill)) | The candidate pool is closed and small (tens of thousands in a single city); the matching agent is generic with no human vetting; it offers no CV help and no path to apply anywhere outside its own employer list, a candidate sees only the roles that a two-sided AI recruiter's own paying employers have posted. (Paraform's comparison is a competitor's marketing, so its specific claims should be discounted, but the structural point, a closed pool trades reach for warmth, holds regardless of source) |
| **Interview copilots** | Final Round, Cluely, LockedIn, AIApply's "Interview Buddy" | Real-time answer feeding during a live interview call ([tl;dv's Cluely review](https://tldv.io/blog/cluely-review/), [Four Leaf on AI interview copilots](https://four-leaf.ai/blog/ai-interview-copilots)) | Treated by employers as fraud; Amazon has banned it outright; 81% of FAANG interviewers say they suspect it is in use, and roughly a third say they have caught someone; it is detectable by response latency, eye movement, and answers that collapse the moment a follow-up question moves off-script; employers are responding by moving final rounds in person. This repo does not build anything in this category |
| **Employer side** | Greenhouse, LinkedIn, and other ATSs | Priority flags for a candidate's single most-wanted role each month (hired at roughly 5x the base rate), identity verification (Greenhouse's Real Talent, built with CLEAR), under-qualified warnings before a candidate applies, knockout questions, and hidden human-verification instructions in postings to catch AI-only applicants ([Fortune on Greenhouse's CEO](https://fortune.com/2026/07/27/greenhouse-ceo-daniel-chait-ai-doom-loop-job-seekers-spam-interview-applications-unemployment/)) | Applications per posting have risen to 254 on average, and volume per recruiter is up 412%; 67% of hiring managers in a Robert Half survey of over 2,000 say AI-generated applications have slowed hiring down, not sped it up. Only 8% of job seekers think AI-driven screening is fairer than a human reading their application. Both sides of the market are now deploying AI against each other, and trust in the process is falling on both sides at once, what Greenhouse's CEO calls the AI doom loop |

## The employer-side shift, and what it implies

The single fact that reorganises every design decision below: applications per
posting have risen roughly five-fold at the same time hiring managers report AI
noise as slowing hiring down, not up. A tool optimised to make the *applicant* feel
busy, more applications sent, more boards covered, more dashboard activity, is
now adversarial to the very process it claims to help with, because the employer
side is actively building defences against exactly that behaviour (identity
verification, knockout questions, under-qualified warnings, hidden
human-verification instructions). The products that will keep working are the ones
that optimise what lands in the *recruiter's inbox*: fewer, better-matched, legibly
truthful applications, not more of them.

## Design principles this repo follows, and the mechanism behind each

**Automate typing, not judgment.** The form-filling tools in `tools/apply/`
(`form_extract_fields.py`, `form_fill_fields.py`) populate whatever a human has
already decided to send, and stop. `probe_combobox.py` and `select_yesno.py` are
built with no submit code path at all, not a flag that can be left off, an
absence, and `workflows/fill_application.md` records that the omission is
deliberate. Every blaster in the table above fails on exactly this line: it
automates the decision, not just the keystrokes, and 1-6% callback rates are the
result of a machine choosing what to send.

**A tool that cannot show what it sent is a liability.** Every application package
carries the job description as `JD.md`, written by `tools/generate/save_jd.py` at
the moment the package is created, and the tracker's Status column is the single
source of truth for where that package now lives, the filesystem is a projection
of it, checked by `tools/tracker/query.py --audit`. A blaster applicant who is
asked "what did you actually send to this employer" often cannot answer; this repo
answers by construction, because the exact JD, CV, and letter that went out are
sitting in `output/<state>/<Company>_<Role>/` and the tracker row points at them.

**No fabrication, checked mechanically, not just asserted.** CV and cover-letter
generation may only re-frame, re-order, and surface real experience from
`profile/master_profile.json`; it may never invent a skill, title, date, or
achievement. This is not a style guideline, `tools/quality/lint_application.py`
runs a hard TRUTH check that every technical term used in a letter or CV must
appear in a canonical source document, and fails the package if it does not. This
is the direct fix for the failure mode reported against Jobright's CV assistant,
which invents skills its own users do not have.

**Profile the role, not just its vocabulary.** `tools/matching/score_match.py`
carries an AI-dimension signal and a separate "trad-SWE" adjustment that scores
whether a listing that name-drops AI tooling is actually a traditional software
engineering role underneath, asking, in effect, "would this candidate survive
this specific interview," not just "does this posting contain the right keywords."
None of the copilot products in the table above profile the role this way; their
match scores are read off vocabulary overlap.

**Local-first data, so no product outage can lock the user out.** Sonara shut down
mid-search in February 2024 and took its users' data with it. This repo's state,
the tracker, the profile, every generated package, lives in the user's own Google
Sheet and local filesystem, never inside a vendor's database. There is nothing a
company decision could switch off.

**Never auto-submit.** Stated as the repo's first operating principle in
`README.md` and enforced structurally by the absence of a submit path described
above, this is the single design choice most directly opposed to the blaster
category, whose entire pitch is that submission is automated too.

## What this repo borrows from them

Nine build items follow directly from a specific product's strength, applied on
this repo's own terms (personal-first, never auto-submitting, no fabrication):

1. **Outcome feedback into scoring**: a two-sided AI recruiter's thumbs-up/down
   loop and Huntr's own cross-user conversion data, both of which turn recorded
   outcomes back into better matching instead of leaving them as inert history.
2. **Daily delta sweep and a "new since last run" digest**: a two-sided AI
   recruiter scans jobs daily rather than on demand, and first-day applications
   convert better than late ones.
3. **Salary benchmark from the corpus**: a two-sided AI recruiter's 50th/90th
   percentile salary benchmark by role, level, and location.
4. **A warm path for tier-1 applications**: the Greenhouse CEO's public argument
   that referrals convert several times better than cold applications, and a
   two-sided AI recruiter's whole thesis that an introduction beats an application.
5. **Follow-up and ghosting worklist**: Huntr's follow-up reminders, applied to a
   tracker column (`next_followup`) that already existed but was never read back.
6. **A specificity gate on letters**: the single most consistently documented
   complaint against the copilot category: letters that "read like a template."
7. **One "dream job" a week**: Greenhouse's priority-flag feature, where a
   candidate's single designated top choice is reported to be hired at roughly 5x
   the base rate, reimplemented as a tracker convention rather than a vendor
   feature.
8. **Rehearsal, on the right side of the line**: a two-sided AI recruiter's mock
   interviews, taken up; the interview-copilot category's live-call answer
   feeding, explicitly refused, given how reliably it is now detected and how
   uniformly employers treat it as fraud.
9. **This document**: the analysis itself, published, because a hiring manager
   reading this repo should see the competitive reasoning behind its design
   choices, not just the choices themselves.
