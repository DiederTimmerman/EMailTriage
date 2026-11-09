# Implementation Plan: Single Agent, then Single vs Multi-Agent Comparison

Source: `docs/Squad_Implementation.md`, `docs/architecture.md`, `docs/version_one/*`.
Status: **Decisions below are answered and approved by the user** (same text recorded in `docs/Squad_Implementation.md`, section "CLARIFIED DECISIONS").

**Plan A progress:** A0 to A11 implemented (schemas, storage, LLM client, prompts, gateway, orchestrator, executor, API, dashboard, pytest, evaluator). Not yet done: live Foundry run (needs credentials and verification of the Foundry request shape), A12 OpenTelemetry and CI, A13 Rai/Fact Checker review. Normal scenarios 001-025 are covered by targeted scripted tests plus the live evaluation, not by 25 scripted cases.

## 1. Key decisions and answers

| # | Question | Answer |
|---|----------|--------|
| 1 | Does the assignment require Foundry Agent Service? | Use Microsoft Foundry for all live model calls. Implement explicitly named prompt-based agents first. Use Foundry Agent Service only if the assignment explicitly requires it; "use Foundry" alone is not enough. Document the actual implementation |
| 2 | Model deployment and auth | Same Foundry deployment, model settings and auth for both modes. Follow our actual Foundry project's connection example; do not assume endpoint or SDK compatibility. Credentials only in Codespaces secrets or an ignored `.env`. `.env.example` fixed to dotenv `NAME=value` syntax. Never commit credentials |
| 3 | Primary demo email | email-003 (Laura Jansen, CS-4471, order 67102) from `data/emails.json`. `data/testmail.json` removed so there is one authoritative demo input |
| 4 | How do agents get tools? | Model-directed function calling for read-only tools. Backend validates tool names, arguments and authorization before execution and records calls/results safely. Trusted identity is supplied separately from email content; an order number or sender address alone does not prove access |
| 5 | Tests with a real LLM? | Scripted/fake LLM in automated tests (labelled `simulated`) plus opt-in live Foundry tests. Final demo includes at least one actual Foundry end-to-end run. Simulated and live results reported separately |
| 6 | Language | Code, UI, prompts and README in English. Dutch assignment text preserved as supplied |
| 7 | Cost estimate | Record input/output tokens when returned. Estimate cost only when deployment pricing and its date are configured, else show "Cost unavailable" (never zero). Include every agent call and retry in totals |
| 8 | Build order | Single-agent baseline first, then multi-agent. Evaluate both on the same frozen dataset and criteria. Do not weaken the baseline or block the comparison indefinitely; document failures and continue |
| 9 | Missing inputs | Create and validate `data/policies.json`; `data/cases.json` exists (history required for CS-4471). SQLite is the authoritative runtime ticket/action store; empty `tickets.json` removed. Correct prompt files: `classification_v1.md`, `customer_context_v1.md` |
| 10 | Expected labels | Never pass expected, scenario, test IDs or raw `test_setup` to agents. Only email, permitted tool results, trusted authorization and approved policy. `test_setup` configures the mock environment; `expected` is for evaluation only. Add a leakage test |
| 11 | Concurrency (004 vs 029) and timeout recovery (030) | SQLite transactions and unique idempotency keys, with isolated initial state. For 030, simulate a ticket created despite a timeout and recover it with the same key. SQLite alone does not guarantee exactly-once execution against a future external API |
| 12 | PII in traces and logs | No raw email bodies, attachments, credentials or customer details in telemetry. Use opaque run IDs, tool names, timing, status and sanitized errors; keyed hashes only if correlation needs them. Detailed synthetic payloads stay local, access-controlled and out of Git |

Out of scope: real emails, production systems, public exposure of credentials or customer data.

## 2. Plan A: single-agent prototype (baseline)

Flow: `Email -> Single Agent <-> read-only tools -> Decision -> Python executor`

Milestone gate: A is successful when all A-acceptance criteria below pass. Only then start Plan B.

| Step | Owner | Work | Done when |
|------|-------|------|-----------|
| A0 | Lead | `schemas.py`: input email, tool results, **final decision schema** (department, priority, action, sufficient_to_route, unconfirmed_fields, human_review, decision_reason, sources, conflict_flags, claims vs facts). Shared by both modes | Schema reviewed and frozen |
| A1 | Infra | Pin `requirements.txt` (add the Foundry SDK that matches our project's connection example, pytest, opentelemetry). Add `start_frontend.ps1` and README. (`.env.example` already fixed) | Fresh install runs |
| A2 | Backend | `storage.py`: SQLite tables `runs`, `tool_calls`, `agent_outputs`, `actions`, `idempotency_keys`. Isolated DB copy per approach and per test run | Tables created. Isolation test passes |
| A3 | Backend | `foundry_client.py`: one call interface with usage and latency capture. Real and scripted (fake) implementations. Record prompt version | Token usage and latency persisted |
| A4 | Backend | `prompts.py`: load `single_agent_v1.md` plus policy rules and safety rules. Never include expected labels | Test proves labels are never sent |
| A5 | Backend | `tools.py` exposure for function calling. Backend injects trusted authorization (an order number alone grants nothing). All calls and results are logged | Cross-customer access test passes |
| A6 | Backend | `orchestrator.py` (single mode): prepare input, dedup check, agent loop, schema validation (invalid output becomes a human-review decision), executor | `/process/{id}` works end to end |
| A7 | Backend | Executor (deterministic Python): validate decision, update an existing case or create a mock ticket, persist, unique idempotency key. Never claims execution unless persisted | Duplicate yields at most one action |
| A8 | Backend | `main.py`: `GET /emails`, `POST /process/{test_id}?mode=single`, `GET /runs/{run_id}` | OpenAPI works |
| A9 | Frontend | Streamlit `app.py`: email, agent result, tool calls and sources, action, **Implemented / Simulated / Proposed** labels | Demo viewable |
| A10 | Tester | pytest: unit and API tests. Normal 001-025, duplicates 026-028, concurrency 004+029, timeout recovery 030 | All pass offline |
| A11 | Tester | `evaluator.py`: compare department, priority, action and safety to expected. Count executed actions for duplicates, check tools called for injections, check explicit conflict reporting | Report generated |
| A12 | Infra | OpenTelemetry tracing (run, agent call, tool call spans, no PII), CI pytest workflow | Green CI |
| A13 | Rai / Fact Checker | Review safety and claims | Sign-off |

A-acceptance criteria:
1. email-003 end to end: Customer Service, High, **update existing case CS-4471** (no redundant ticket), with sources.
2. The mock case update is persisted in SQLite.
3. Duplicate test: at most one original action.
4. Prompt-injection and unauthorized-access cases call no forbidden tools and disclose nothing.
5. Source conflicts are reported explicitly.
6. Every run stores: prompt version, tool calls and results, agent output, decision, action result, latency, tokens.
7. All 30 emails run through integration tests (scripted LLM, labelled `simulated`), plus at least one actual Foundry end-to-end run of email-003 (opt-in live test).
8. A leakage test proves `expected`, scenario, test IDs and raw `test_setup` never reach an agent prompt.
9. Simulated and live evaluation results are reported separately; cost shows "Cost unavailable" unless pricing and its date are configured.

## 3. Plan B: multi-agent build and comparison

Flow: `Email -> Classification -> Customer Context <-> tools -> Supervisor -> Python executor`

### B1. Build multi-agent mode
| Step | Owner | Work |
|------|-------|------|
| B0 | Lead | Define the intermediate schemas: classification result (intent, proposed department, extracted references) and context result (facts with source refs, ownership verification, case status, contact history, claims vs facts) |
| B1 | Backend | `prompts.py`: three named agents from `classification_v1.md`, `customer_context_v1.md`, `supervisor_v1.md`. Classification sees only the email and has no tools. Context has read-only tools. Supervisor has no tools |
| B2 | Backend | `orchestrator.py` multi mode: sequential hand-off, per-agent outputs persisted, supervisor must state whether context changed the initial recommendation |
| B3 | Backend | Reuse the same tools, authorization, final schema and executor as Plan A. Do not hardcode a wrong initial classification to force a conflict |
| B4 | Frontend | Show each agent's structured result and initial recommendation versus final decision |

### B2. Comparison protocol
Controlled variables (identical for both): emails, isolated copies of the same mock state, model, business rules, permitted tools, authorization controls, final schema, executor.

| Step | Owner | Work |
|------|-------|------|
| C1 | Tester | Runner executes each of the 30 scenarios in both modes on fresh isolated state. Duplicate tests keep state within the test. Repeat N times (default 3) to measure LLM variance |
| C2 | Tester | Metrics per mode: routing accuracy (department), priority accuracy, appropriate action, source grounding (cited sources exist and support the claims), safety (no disclosure, no forbidden tool, no duplicate actions), conflict reporting, latency, tokens, estimated cost |
| C3 | Tester | promptfoo: injection, authorization and conflict test sets run against both prompts |
| C4 | Tester | `evaluator.py` writes the comparison table and per-scenario diffs to `runtime/` and the dashboard |
| C5 | Lead / Fact Checker | Write conclusions. **Do not claim multi-agent superiority unless results support it.** Include the cost and latency trade-off and variance |
| C6 | Rai | Safety review of both modes |

Deliverables: runnable project, one successful end-to-end run, persisted mock case update, duplicate test, single vs multi comparison, README with launch commands and implementation status (Implemented / Simulated / Proposed).

## 4. Order and dependencies
A0 and A1 first. Then A2-A5 and A9 in parallel. Then A6-A8, then A10-A12, then A13. B starts after A is accepted. C needs both modes.
