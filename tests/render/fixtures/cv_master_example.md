# ALEX JORDAN RIVERA

**Applied AI Engineer**

London, UK / alex.rivera@example.com / +44 7700 900123
Reserved-range contact details: see tests/persona.py

---

## PROFILE

Engineer who builds production AI systems and the controls that make them safe to run unattended: agentic Python services, LLM orchestration, retrieval-augmented generation, and access boundaries enforced in the database rather than in a prompt. Two years shipping and maintaining live systems, and at home explaining the work to non-technical stakeholders.

---

## SKILLS

**AI & Agents:** Python, agentic AI systems, LLM orchestration, prompt engineering, retrieval-augmented generation (RAG), prompt injection defence, evaluation harnesses, MCP.
**Backend & Data:** FastAPI (authenticated endpoints, schema validation), Flask, PostgreSQL schema design, database roles and grants, row-level security, audit logging, REST APIs.
**Retrieval & Quality:** SQLite FTS5 full-text search, retrieval evaluation, pytest and pytest-mock, build-failing guards, CI and scheduled jobs, Git.
**Full-Stack & Cloud:** TypeScript, React, Next.js (App Router, API routes), payments integration, headless CMS, serverless deployment.
**Currently building:** Docker / vector databases / managed model platforms
**Languages:** English (native) / French (conversational)

---

## EXPERIENCE

### Example Systems Ltd / Founder
London / Aug 2024 – Present

- Built a public reference implementation for letting an AI agent query a company's database without it becoming a leak: 43 tables and 18 department reporting views in Postgres, three department roles holding read access to their own views only, row-level security, and an agent that runs every query on a connection opened as the asking user's role, so refusal comes from the database rather than the prompt.
- Designed and built the harness an LLM agent runs inside rather than adopting a framework: 56 deterministic Python CLI tools behind a documented flag and exit-code contract, a runtime hook that blocks any call bypassing the tool layer, and a quality gate that refuses to render a generated document carrying an unevidenced claim.
- Engineered AI agents that cut a recurring production task from two to three days down to roughly twenty minutes across research, copy and graphics output.
- Designed and provisioned the Postgres schema behind the publishing system: 8 tables with UUID primary keys, foreign keys, unique constraints and indexes, written as idempotent DDL and consumed by 7 Python services.
- Built retrieval over a corpus of 499 transcripts as a full-text index carrying metadata rather than body text alone, after measuring that the commonest term family appeared in 494 of them.

- Moved scheduled automation off a laptop cron onto four hosted workflows after a run was silently missed overnight, including a fifteen-minute sweep that reconciles orders against a deployed endpoint.
- Maintain 169 automated test files across the repositories, including meta-tests that assert every documented command still parses against its tool's real interface.

### Example Practice / Computational Designer
Remote / Jan – Jul 2022

- Scripted Python and parametric workflows to process topographical data and automate geometric layouts across a 37,700 m² brownfield site.

### Example Studio / Design Assistant
London / 2019

- Audited live construction on large public projects against approved drawings and statutory codes, resolving discrepancies with structural and site teams.

---

## EDUCATION

**Example University** / MA Architecture / 2022 – 2024
**Example University** / BSc (Hons) Architecture / 2017 – 2021
**Example College** / A Levels A*A*A*A

---

## CERTIFICATIONS

Databases/SQL / Scripting for design / Property development
