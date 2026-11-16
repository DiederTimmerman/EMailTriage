# 0. Create the squad (5 min)

**Goal:** a development squad, separate from the runtime agents.

**Squad prompt**
> Make this squad for EMailTriage: Lead, Backend, Frontend, Tester / Eval Engineer, Infra / Observability.
> The development squad and the runtime agents are two different teams. Add Scribe, Ralph, Rai (RAI reviewer)
> and Fact Checker.

**Runtime agents (what the squad builds)**
Classification agent, Customer Context agent, Supervisor agent; a deterministic Python executor does all writes.

**Done when**
- `.squad/team.md` lists the roster; charters exist under `.squad/agents/`.
- Stack agreed: Python, FastAPI, Streamlit, SQLite, Azure AI Foundry chat model.
