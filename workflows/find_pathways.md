# Workflow: find_pathways

## Objective
Surface career pathways the user likely HASN'T considered — lateral moves, hybrid
roles, adjacent industries, emerging niches — that genuinely fit their demonstrated
experience. Deliberately ADJACENT to the tracks they already pursues; every pathway
grounded in profile evidence with skill gaps surfaced honestly.

## When to use
- "What other careers fit me", "suggest paths I haven't thought of", "where else
  could my skills go", "analyse my profile for new directions".
- Needs `profile/master_profile.json` (from `build_master_profile`). Do not run
  without it.
- NOT for ranking specific job listings — that's `match_and_score`.

## The WAT split (critical)
| Step | Who | Why |
|---|---|---|
| Distil profile → capability brief (evidence index, cross-domain signals, most-evidenced skills) | **Tool** `pathway_finder.py` (`build_capability_brief`) | Deterministic — keeps the reasoning honest and grounded |
| Generate scored, evidence-grounded pathways | **Generative reasoning** — either one structured Claude call inside the tool, OR the agent reasons over the brief directly | "Unthought-of pathways" is creative judgment, not keyword work |

The brief is the *grounding*, not the answer. Anti-pattern: free-associating
pathways from a single skill; every pathway must cite specific profile evidence
and exploit the user's rare COMBINATION, not a lone skill.

## Tools
| Tool | Role | Status |
|---|---|---|
| `tools/profile/pathway_finder.py` | profile → capability brief → scored pathways | Built |
| `tools/_schemas/pathways.json` | output schema (also the Claude structured-output schema) | Built |

## Two ways to run the generative half

### A. Agent reasoning (default — free, no API call)
Preferred when no `ANTHROPIC_API_KEY` / credits are set, or to keep it free.
1. Build + inspect the deterministic brief (no API call, no credits):
   ```bash
   python tools/profile/pathway_finder.py --dry-run --count 8
   ```
2. The **agent** reads the printed capability brief and generates the pathways
   directly — strongest fit first, each conforming to `tools/_schemas/pathways.json`
   (title, why_unobvious, fit_rationale, evidence, transferable_strengths,
   skill_gaps, example_titles, example_employers, salary_signal, first_moves,
   confidence). Avoid the `KNOWN_TRACKS` listed in the tool.
3. Save the report to `.tmp/pathways.json` and present a readable ranking.

### B. Live Claude call (when API key + credits are available)
```bash
python tools/profile/pathway_finder.py --count 8 --output .tmp/pathways.json
```
One structured call (`claude-opus-4-8`, adaptive thinking, schema-constrained).
**Paid API call — confirm with the user before running** (CLAUDE.md). Prereqs:
`pip install anthropic` into `.venv`, and `ANTHROPIC_API_KEY` set in `.env`
(currently empty). Optional `--focus "theme"` to steer (e.g. "climate tech, remote").

## Hard rules
- **No fabrication.** Every pathway cites real profile evidence; never invent
  experience (invariant: surface gaps, don't paper over them).
- **Adjacent, not obvious.** Don't restate the tracks in `KNOWN_TRACKS` (computational
  design, Part II practice, property/dev analytics, generic data/AI roles).
- **Gaps are learnable only** — never list an un-attainable blocker as a to-do
  (see memory: cv-jd-learnable-skills).
- Respect constraints: full-time only, no visa sponsorship, UK-relevant, salary
  tiers per memory: salary-expectations.

## What this does NOT do
No live job scraping (hand a chosen pathway to `scrape_jobs` →`match_and_score`),
no CV/letter writing (`tailor_application`), no tracker writes (`track_application`).

## Status (2026-06-23)
Built. First run produced 7 pathways via agent reasoning (no API call): top fits
were Forward-Deployed/Solutions Engineer at AEC-SaaS, Applied AI Engineer
(built-environment vertical), and Whole-Life Carbon analyst-consultant. Saved to
`.tmp/pathways.json`.
