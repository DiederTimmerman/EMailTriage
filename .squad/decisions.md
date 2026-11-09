# Squad Decisions

## Active Decisions

### 2026-11-09: Project goal and architecture
**By:** Dieder Timmmermane (via Copilot)
**What:** EMailTriage is an LLM-assisted email triage application. Architecture:
- **Backend:** FastAPI (`backend/`), pydantic schemas, SQLite persistence
- **Frontend:** Streamlit (`frontend/`), talks only to the backend API
- **LLM:** Azure Foundry, called only from the backend; output validated against schemas
- **Observability:** OpenTelemetry (traces/metrics around API and LLM calls)
- **Testing:** pytest (LLM mocked) + promptfoo prompt evaluation; JSON fixtures in `data/`
- **Secrets:** via environment / `.env` only; never read or commit them
**Why:** Seed shared team context at squad initialization.

### 2026-11-09: Team cast
**What:** Descriptive naming: Lead, Backend, Frontend, Tester, Infra + built-ins Scribe, Ralph, Rai, Fact Checker; @copilot kept as coding agent.

## Governance

- All meaningful changes require team consensus
- Document architectural decisions here
- Keep history focused on work, decisions focused on direction
