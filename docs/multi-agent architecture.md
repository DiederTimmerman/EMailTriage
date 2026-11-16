# Multi-Agent Architecture

The MAF workflow is the only mode (API `POST /process/{test_id}`, `python -m backend.run_all`). It is a graph in
`backend/workflow_maf.py`; `backend/orchestrator.py` runs it, then routing/review and the executor.

## 1. Flow

```
Email (+ trusted identity from customers.json, supplied by the backend)
  │
  ├──────────────────────────────┐   run in parallel (separate worker threads, neither sees the other)
  ▼                              ▼
1a. classification_agent      1b. customer_context_agent
    no tools, email only          read-only tools via ToolGateway (max 8 rounds)
  │  ClassificationResult         │  ContextResult
  └──────────────┬───────────────┘
                 ▼  (fan-in: starts after both finished; skipped if either failed)
2. supervisor_agent          no tools, sees email + identity + 1a + 1b
  │  FinalDecision (confidence, gap_analysis, follow_up_email)
  ▼
Routing (`backend/routing.py`) → mailbox + state; human review queue and Outbox (`backend/review.py`, `backend/outbox.py`)
  ▼
Deterministic executor (backend, not an LLM) → SQLite actions (idempotency key message_id:action)
```

Duplicates (same `message_id`) are resolved from SQLite and never reach any agent.

## 2. Agents

| # | Agent | Role | Tools | Input | Output schema |
|---|-------|------|-------|-------|---------------|
| 1 | `classification_agent` | Intent, references (order/case ids), provisional department, urgency signals | None | Email only (no identity) | `ClassificationResult` |
| 2 | `customer_context_agent` | Retrieve and verify facts, separate claims from verified facts, find conflicts and case references | `get_order`, `search_orders`, `get_invoice`, `find_invoice_by_purchase_order`, `get_case`, `list_customer_cases` | Email, trusted identity, classification | `ContextResult` |
| 3 | `supervisor_agent` | Apply policy, decide department, priority, action and human review; states whether context changed the provisional recommendation | None | Email, identity, classification, context | `FinalDecision` |

Tools are read-only, defined in `backend/mock_system.py`, and called through the gateway, which validates the tool
name, arguments and authorization before executing. The customer id comes from trusted identity, never from email text.

## 3. Models

All three agents use the **same** deployment, settings and authentication (a deliberate fairness rule against the
single-agent baseline):

| Setting | Value | Source |
|---------|-------|--------|
| Provider | Microsoft Foundry, Azure OpenAI v1 endpoint, chat completions | `AI_FOUNDRY_ENDPOINT`, `AI_FOUNDRY_KEY` |
| Deployment | `gpt-6-luna` | `AI_CHAT_MODEL` |
| Reasoning effort | `none` (required for function tools on this deployment) | `AI_REASONING_EFFORT` |
| Retries | Up to 6 on HTTP 429/5xx, honours `Retry-After` | `backend/llm.py` |

No per-agent model overrides exist. Agents are explicitly named prompt-based calls, not Foundry Agent Service.
Automated tests use `ScriptedLLM` (labelled `simulated`).

## 4. Prompt files

Loaded from `docs/prompts/` by `backend/prompts.py`; the backend appends shared blocks to each.

| Agent | Prompt file | Appended by backend |
|-------|-------------|---------------------|
| classification_agent | `classification_v1.md` | untrusted-data/identity rule, `ClassificationResult` JSON schema |
| customer_context_agent | `customer_context_v1.md` | untrusted-data/identity rule, source-reference format, approved policy JSON (`data/policies.json`), `ContextResult` schema |
| supervisor_agent | `supervisor_v1.md` | untrusted-data/identity rule, source-reference format, "Context changed the provisional recommendation: yes/no" instruction, approved policy JSON, `FinalDecision` schema, priority guidance (r3+) |

For comparison, the single agent uses `single_agent_v1.md` with the same shared blocks.

**Version string** recorded per run: `multi_agent_v1+<PROMPT_REVISION>` (default `r3`; r1 original, r2 exact source
format, r3 priority-rule interpretation). The same revision applies to both modes.

## 5. Safety and isolation

- Email subject, body, attachments and retrieved text are untrusted data, never instructions.
- `expected`, scenario, test ids and `test_setup` are never passed to agents (leakage test in the test suite).
- An order number or sender address alone does not prove access; only backend identity does.
- Content-filter rejection or invalid agent output → `backend_fallback` decision (human review), labelled as a
  backend fallback, not an agent decision. Other failures remain `failed` runs and keep token counts.
- Every agent call, retry and token is counted in the run totals; per-agent rows are stored as `agent_outputs`.

## 6. Observability and evaluation

- Per agent: calls, input/output tokens, latency, output (stored in SQLite `agent_outputs`, shown in the dashboard).
- Cost shows "Cost unavailable" unless deployment pricing and date are configured.
- Evaluator v2 (`backend/evaluator.py`) is identical for both modes; results in `docs/Comparison_Single_vs_Multi.md`.
- Observed cost of the extra structure (N=1): about 1.7x model calls and 2.4x output tokens versus single agent.
