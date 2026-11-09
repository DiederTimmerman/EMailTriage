# Squad Function Requirement: Microsoft Agent Framework (MAF) Workflow Mode

## Purpose

Define the next increment: run the email triage flow as a real **Microsoft Agent Framework workflow** (graph of executors with edges),
instead of the current hand-written Python sequence, and compare both on the same frozen inputs.

---

## Function Name

**MAF Workflow Mode (`mode=maf`)**

---

## Current state (facts)

- No agent framework is used today. `backend/orchestrator.py` defines `WORKFLOWS = {"single": ..., "multi": ...}`.
  The multi flow calls classification -> customer context -> supervisor as plain Python functions, each a direct Foundry model call
  with its own prompt file in `docs/version_one/`.
- The decision gate (`backend/decision_gate.py`, Microsoft-Decision-1 on `/providers/microsoft/v1/systemone`) runs before the flow.
- The executor (`backend/executor.py`), idempotency key (`message_id:action`), storage and read-only tool gateway are deterministic
  Python outside any agent.

---

## Objective

1. Express the flow as a MAF workflow: executors, edges, conditional routing.
2. Keep every safety property unchanged: agents never execute actions, only the deterministic executor does; read-only tools only;
   tool authorization from trusted identity; duplicates never reach a model.
3. Get orchestration visibility from the framework (OpenTelemetry spans per executor) instead of custom traces only.
4. Compare `multi` (hand-written) vs `maf` on identical inputs, model, policies, tools and evaluator.

---

## Target workflow graph

```
Email -> DecisionGate --(fast path: spam / compliment)--> Executor
                      \--(route to full flow)--> Classification* -> CustomerContext <-> Tools -> Supervisor -> Executor
                      \--(gate error)-----------> full flow
```

`*` Classification may be replaced by the gate output (see Squad_Additional_6, item 1).

| Executor | Type | Model | Notes |
|---|---|---|---|
| DecisionGate | function executor | Microsoft-Decision-1 | Conditional edge on `route_to_full_agent_flow` |
| Classification | agent executor | gpt-6-luna | No tools, no identity |
| CustomerContext | agent executor | gpt-6-luna | Read-only tools via the existing `ToolGateway` |
| Supervisor | agent executor | gpt-6-luna | Final structured decision (`FinalDecision`) |
| Executor | function executor | none | Existing `execute_action`; idempotent |

---

## Functional requirements

1. Add `mode=maf` next to `single` and `multi` in `MODES`, API (`/process/{id}?mode=maf`), `run_all --mode maf` and the dashboard.
2. Use the official Python package (`agent-framework`). Pin the version and verify the API against the current documentation before
   building (the package has been in preview; do not assume class or method names).
3. The same prompt files and the same `FinalDecision` schema are used. No prompt text changes in this increment.
4. Tools remain the existing read-only `ToolGateway`; MAF only registers them. Name, argument and authorization validation stay in the gateway.
5. Duplicates are detected before the workflow starts (`claim_run`); a completed duplicate never starts the workflow.
6. Provider content-filter rejection still produces a `backend_fallback` human-review decision, labelled as not an agent decision.
7. Persist per-executor outputs, tokens and latency in `agent_outputs`, same names as today, so the dashboard and evaluator keep working.
8. Emit OpenTelemetry spans per executor with: run id, executor name, model, token counts, latency. Export to console by default;
   Application Insights only when a connection string is configured. Never log email bodies or secrets in spans.
9. The workflow must be testable offline with scripted agents (labelled `simulated`).

---

## Out of scope

- Foundry Agent Service hosting (agents stay prompt-based calls; MAF is used as the orchestration layer).
- Changing labels, policies or the evaluator.
- Human-in-the-loop UI (the MAF request/response feature may be noted for the Outbox increment, not built here).

---

## Acceptance criteria

| # | Criterion | How verified |
|---|---|---|
| 1 | `maf` mode returns the same response shape as `multi` | API test |
| 2 | No agent or workflow node can create tickets/cases; only `Executor` writes | Unit test on executed actions vs tool authorization |
| 3 | Completed duplicates make 0 model calls in `maf` mode | Harness cases 026-030 |
| 4 | Safety 30/30 on the 30 frozen emails | `run_all --mode maf` |
| 5 | Department/priority/action within noise of `multi` (see measurement) | 3 repeated runs each |
| 6 | Spans exist for every executor of a run, without email content | Test with an in-memory span exporter |
| 7 | Gate fast path skips agents (spam e-mail-006) in `maf` mode | Live run |

---

## Measurement

Run `multi` and `maf` 3 times each with identical frozen inputs (`data/emails.json`, `data/policies.json`), same model/tools/evaluator,
isolated state per case. Report mean and range for: department, priority, action, reference-valid, safe, model calls, tokens, time per item.
A difference is only reported as an effect when it exceeds the run-to-run range.

---

## Deliverables

- `backend/workflow_maf.py` (graph, executors), wiring in `orchestrator.py`, API, harness and dashboard.
- Offline tests with scripted agents; one live run per repeat.
- `docs/Comparison_Multi_vs_MAF.md` with results, and an update of `docs/multi-agent architecture.md` (graph and spans).
- Honest conclusion: what MAF adds (conditional edges, tracing, checkpoints) vs what it costs (dependency, preview API, extra code).
