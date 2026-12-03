# 2. Core flow: parallel agents + supervisor (15 min)

**Goal:** process a customer email end to end with specialised agents that share context.

**Squad prompt**
> Build the first runnable prototype in Codespaces with Azure AI Foundry. Use the Microsoft Agent Framework:
> a workflow graph where the Classification agent (email only, no tools) and the Customer Context agent
> (read-only tools) run in parallel, then a Supervisor agent combines both and decides department, priority and
> action. Agents only propose; a deterministic executor performs the action. Use the data pack in `data/`
> (customers, orders, cases, emails, policies); `expected` is for the evaluator only.


**Owners:** Lead (architecture), Backend (workflow, tools, executor, API), Tester (fixtures, scripted LLM).

**guidelines** see file architecture.md and user-story.md to implement MAF Framework for E-Mail triage. use the mock files implemented in #2. Data pack and policies

**Deliverables**
- `backend/workflow_maf.py`: executors `intake`, `classification`, `customer_context`, `supervisor`, `finish`; fan-out then fan-in edges.
- `backend/mock_system.py` read-only tools behind a tool gateway; `backend/executor.py` with idempotency keys.
- SQLite storage, duplicate handling, invalid model output becomes human review (never an action).
- FastAPI `/emails`, `/process/{id}`, `/runs/{id}`.

**Done when**
- `POST /process/email-040` returns a decision with department, priority, action and per-agent token/latency.
- Offline tests with a scripted LLM pass.


