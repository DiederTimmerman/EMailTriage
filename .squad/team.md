# Squad Team

> EMailTriage

## Coordinator

| Name | Role | Notes |
|------|------|-------|
| Squad | Coordinator | Routes work, enforces handoffs and reviewer gates. |

## Members

| Name | Role | Charter | Status |
|------|------|---------|--------|
| Lead | Lead / Architect | .squad/agents/lead/charter.md | 🏗️ Active |
| Backend | Backend Dev | .squad/agents/backend/charter.md | 🔧 Active |
| Frontend | Frontend Dev | .squad/agents/frontend/charter.md | ⚛️ Active |
| Tester | Tester / Eval Engineer | .squad/agents/tester/charter.md | 🧪 Active |
| Infra | Infra / Observability Engineer | .squad/agents/infra/charter.md | ⚙️ Active |
| Scribe | Durable Decision Merger | .squad/agents/scribe/charter.md | 📋 Scribe |
| Ralph | Work Monitor | .squad/agents/ralph/charter.md | 🔄 Monitor |
| Rai | RAI Reviewer | .squad/agents/Rai/charter.md | 🛡️ RAI |
| Fact Checker | Fact Checker | .squad/agents/fact-checker/charter.md | 🔍 Verifier |


## Coding Agent

<!-- copilot-auto-assign: false -->

| Name | Role | Charter | Status |
|------|------|---------|--------|
| @copilot | Coding Agent | — | 🤖 Coding Agent |

### Capabilities

**🟢 Good fit — auto-route when enabled:**
- Bug fixes with clear reproduction steps
- Test coverage (adding missing tests, fixing flaky tests)
- Lint/format fixes and code style cleanup
- Dependency updates and version bumps
- Small isolated features with clear specs
- Boilerplate/scaffolding generation
- Documentation fixes and README updates

**🟡 Needs review — route to @copilot but flag for squad member PR review:**
- Medium features with clear specs and acceptance criteria
- Refactoring with existing test coverage
- API endpoint additions following established patterns
- Migration scripts with well-defined schemas

**🔴 Not suitable — route to squad member instead:**
- Architecture decisions and system design
- Multi-system integration requiring coordination
- Ambiguous requirements needing clarification
- Security-critical changes (auth, encryption, access control)
- Performance-critical paths requiring benchmarking
- Changes requiring cross-team discussion

## Project Context

- **Project:** EMailTriage
- **Owner:** Dieder Timmmermane
- **Stack:** Python — FastAPI backend, Streamlit frontend, LLM via Azure Foundry, OpenTelemetry, pytest, promptfoo, SQLite, JSON fixtures
- **Goal:** LLM-assisted email triage (classify/prioritize emails, review in a UI)
- **Created:** 2026-11-09
