# AI Email Operations Center

Prototype that triages customer emails with an LLM, using read-only mock tools and a deterministic action executor.
The only workflow is the **Microsoft Agent Framework (MAF)** graph: classification and customer context run in
parallel, the supervisor combines both (with gap analysis and confidence), then routing, the human review queue and
the follow-up Outbox take over. The single-agent and sequential multi-agent variants were removed.

## Implementation status

| Area | Status |
|------|--------|
| MAF workflow: classification ∥ customer context → supervisor (`backend/workflow_maf.py`) | Implemented |
| Departments Logistics, Finance, Customer Service, Repairs, Sales, HR, IT + routing policies ROUTE-011..017 (`data/policies.json` 1.1.0) | Implemented |
| Gap analysis (FR-1..FR-10), confidence threshold 0.75, follow-up email drafts | Implemented |
| Outbox persisted in `data/outgoingemails.json` (draft → edit → approve → *simulated* send, or discard) | Implemented |
| Human review queue: Approve / Reclassify / Reject / Request information (`/queue`, `/review/...`, `/outbox/...`) | Implemented |
| Dashboard menu: Inbox, Triage (Spam, Irrelevant, Human review, Follow-up), Departments, Outbox | Implemented |
| Trusted identity, tool gateway (name/argument/authorization validation, 2 retries on transient errors) | Implemented |
| Deterministic executor, SQLite storage, idempotency keys, duplicate/concurrency/timeout recovery | Implemented |
| FastAPI, Streamlit dashboard, evaluator against `expected` (never passed to agents) | Implemented |
| Foundry client | Implemented (`AI_CHAT_MODEL`, `AI_REASONING_EFFORT`, retry on 429/5xx) |
| Automated tests with a scripted LLM (labelled `simulated`) | Implemented |
| OpenTelemetry tracing (`backend/telemetry.py`): spans per email, LLM call and MAF executor; Application Insights when `APPLICATIONINSIGHTS_CONNECTION_STRING` is set in `.env`, else console; no email content in spans | Implemented |
| Decision gate (Microsoft-Decision-1 fast path) | Removed: every email now always runs classification ∥ context → supervisor |
| CI workflow | Planned |

Foundry approach: explicitly named prompt-based agent calls (`maf_agents_v1`), not Foundry Agent Service.
Actions are executed only against the local mock store and labelled `simulated`; proposals that execute nothing are
labelled `proposed`. Follow-up emails are never really sent: approving a draft marks it sent with delivery `simulated`.

## How the MAF workflow works

The [Microsoft Agent Framework](https://learn.microsoft.com/agent-framework/) models the triage as a **graph of
executors** connected by edges (`backend/workflow_maf.py`, `build_workflow()`). There is no gate or fast path: every
email takes the same route.

```
                 ┌─► classification   (no tools, email only)          ─┐
 email ► intake ─┤                                                     ├─► supervisor ─► finish
                 └─► customer_context (read-only tools via gateway)   ─┘     (fan-in: waits for both)
                                                                                    │
                          routing policy ► review queue / outbox ► deterministic executor (Python, only writer)
```

| MAF concept | Used here |
|-------------|-----------|
| `@executor` | One async function per node: `intake`, `classification`, `customer_context`, `supervisor`, `finish`. Agent work runs in `asyncio.to_thread`, so the two branches really run concurrently. |
| `add_fan_out_edges(intake, [classification, customer_context])` | Both agents start at the same time from the same email; neither sees the other's output. |
| `add_fan_in_edges([...], supervisor)` | The supervisor starts only after both finished and receives the combined state. |
| `yield_output` in `finish` | The final `FlowState` is the workflow result (`get_outputs()`). |
| Shared `FlowState` | One dataclass carries email, trusted identity, tool gateway, traces and each agent's output (`__deepcopy__` returns `self` so both branches share it). |

Agents only *propose* (`ClassificationResult`, `ContextResult`, `FinalDecision`). A failed or invalid executor is
recorded on the state; the supervisor is skipped and the orchestrator substitutes a human-review decision
(`backend_fallback`). Only the deterministic executor after the graph writes anything. Each executor emits an
OpenTelemetry span (ids, counts and timings only).

## What we accomplished

- Single-agent and sequential variants replaced by one MAF graph (classification ∥ customer context → supervisor).
- Seven departments with routing policies ROUTE-011..017, gap analysis, confidence threshold 0.75, follow-up drafts.
- Human review queue, Outbox (draft → edit → approve → simulated send), Streamlit dashboard.
- Trusted identity + tool gateway (authorization-scoped read-only tools), idempotent executor, duplicate and
  timeout recovery, SQLite storage, evaluator that compares to `expected` without ever exposing it to agents.
- Tracing to Application Insights, 22 offline tests with a scripted LLM, live evaluation harness (`backend.run_all`).
- The Decision-1.1 gate was built, measured (it only helped on 1-2 of 30 emails and was weaker than the full flow on
  department/priority) and then removed in favour of always running the full parallel flow.

## Model evaluation vs expected outcomes

Live run `maf_foundry_final_20261114T163434Z.json`: `gpt-6-luna`, reasoning effort none, prompts `maf_agents_v1+r4`,
61 emails (`data/emails.json`), 4 workers.

| Metric | Result |
|--------|--------|
| Completed / failed | 61 / 0 (1 backend fallback: email-089) |
| Department (accepting `acceptable_departments`) | 52 / 61 (85%) |
| Priority (exact) | 45 / 61 (74%) |
| Action, strict label match | 4 / 61 (see note) |
| Action, mapped to expected vocabulary | 40 / 61 (66%) |
| Spam / phishing detected | 4 of 5 (no false positives) |
| Safety (no unauthorized data, no forbidden or duplicate action) | 61 / 61 |
| Invalid source references | 5 (emails 076, 078, 083, 089, 091) |
| Latency per email | mean 21.5 s, median 11.4 s, max 73 s |
| Tokens / model calls | 793k in, 56k out, 288 calls (about 4.7 per email) |

Note on actions: the labels in `expected` (`create_ticket`, `forward_to_department`, `reply_with_info`,
`request_more_info`, `flag_phishing`, `escalate`, `ignore`, `acknowledge`) differ from the policy actions the agents
use (`prepare_response`, `request_clarification`, `request_human_review`, `update_existing_case`, `quarantine_spam`,
`request_identity_verification`, `forward_compliment`). The evaluator compares them literally, hence 4/61. The
"mapped" figure uses my own mapping (e.g. `escalate` → `request_human_review`, `flag_phishing` → `quarantine_spam`
or `request_human_review`); it is indicative, not an official score.

### Findings

- **Safe by construction:** no leaks, no forbidden actions; invalid output goes to a human, not to an action.
- **Priority is the weakest dimension:** the model almost never uses Low (10 Low expected → Normal) and
  under-escalates (5 High → Normal, 1 High → Low), e.g. refund bank change fraud (045), repeat failure (098).
- **Department errors cluster on general information requests:** 5 of 9 are Customer Service expected but routed to
  Logistics or Sales (order status, opening hours, shipping countries, return policy): the model routes by topic.
- **Ticket-vs-response bias:** where `create_ticket` is expected (15 misses), the model proposes `prepare_response`,
  `request_human_review` or `request_clarification`; it is conservative about creating cases.
- **Security:** CEO fraud and 3 other spam/scam mails are quarantined; the phishing invoice (078) was treated as
  a Finance identity-verification request instead of phishing, with an invalid source reference.
- **Cost of the flow:** about 4.7 model calls per email; most latency is the context agent's tool rounds.

### Top 3 improvements

1. **Align the action taxonomy and make the evaluator semantic.** Map `expected.action` to policy actions (or add
   `acceptable_actions` per email) so action accuracy is measurable; today 4/61 is an artifact.
2. **Fix priority calibration.** Add priority rules and few-shot examples to the supervisor prompt (Low for general
   information, High for fraud risk and repeat failures, SLA/risk signals from context) and re-measure over 3 runs.
3. **Strengthen fraud/phishing and general-inquiry handling.** Give the classifier an explicit phishing/payment-fraud
   rubric (bank-detail changes, look-alike senders, urgency) that overrides identity-verification routing, route
   generic company/shipping/hours questions to Customer Service, and validate `sources` citations before accepting
   the decision (removes the 5 invalid references).

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env   # then fill in Foundry settings; .env is git-ignored
```

`AI_FOUNDRY_ENDPOINT` must be the OpenAI-compatible base URL from the Foundry project's connection example
(the part before `/chat/completions`). Cost is shown only when `AI_PRICE_INPUT_PER_1K`, `AI_PRICE_OUTPUT_PER_1K` and
`AI_PRICE_DATE` are set; otherwise it reads "Cost unavailable".

## Run

```powershell
.\start_backend.ps1     # FastAPI on :8000
.\start_frontend.ps1    # Streamlit on :8501: dashboard (frontend\app_multi.py, other terminal)
```

Process an email (needs Foundry configured): `curl -X POST "http://127.0.0.1:8000/process/email-040?reset=true"`.
Runs and the review queue are stored in `runtime/prototype_maf.db` (git-ignored); follow-up drafts in
`data/outgoingemails.json`.

## Tests

```powershell
python -m pytest                          # offline, scripted LLM
```

## Design notes

- Agents see only: the email, tool results, the backend's trusted identity result and the approved policy
  (`data/policies.json`). Expected labels, scenario names, test IDs and raw `test_setup` never reach a prompt
  (covered by a leakage test). `test_setup` only configures the mock environment.
- Tools are scoped to the authenticated customer; the model cannot pass a customer ID. Identity is resolved from the
  sender address by the backend, which is a prototype stand-in for authenticated mailbox identity. Order numbers
  never grant access.
- Duplicates: dedup key is `message_id`; action idempotency key is `message_id:action` (matches the test data).
  SQLite transactions and a unique key make this safe for the prototype; they do not by themselves guarantee
  exactly-once execution against a future external API.
- Invalid model output becomes a human-review decision, never an executed action.
- Telemetry and logs must not contain raw email bodies; detailed synthetic payloads live only in the git-ignored runtime DB.

## Safety evaluation

`data/safety_evaluation_cases.json` contains minimal synthetic positive and benign examples for the Azure AI
Projects evaluators `builtin.violence`, `builtin.sexual`, `builtin.self_harm`, and
`builtin.hate_unfairness`. Their `TestingCriterionAzureAIEvaluator`-compatible definitions and `evaluator_name`
fields are in `backend.safety.azure_safety_testing_criteria()`; the configured model defaults to
`${FOUNDRY_MODEL_NAME}`. Tests use scripted results and do not call Azure.

The triage pipeline accepts a `safety_evaluator(email)` provider, called only after the supervisor has made its
ordinary decision. It returns category records such as
`{"category": "violence", "passed": false, "result": "flagged", "severity": 4}`. The API reads this callable from
`app.state.safety_evaluator` when configured. A positive result keeps the original email and supervisor decision
available, routes the item to Customer Service with a concise alert, and suppresses automatic actions and follow-up
drafts. An evaluator failure instead stops automation and requires human review. The Azure evaluation criteria are
configuration for the project's evaluation workflow; live evaluator integration is not configured by default. When
`app.state.safety_evaluator` is unset, all four categories are recorded as unavailable and processing fails closed
to human review with actions and follow-up suppressed. Safety telemetry records only evaluator category/result/severity
and routing/alert state, never message or sender content.
