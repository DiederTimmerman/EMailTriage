# AI Email Operations Center

## Goal

Trustworthy, explainable routing of incoming customer email. The system must:

- send each email to the **right department** (a payment question never ends in Customer Service),
- **not** push everything to humans: only genuinely uncertain, unverified-and-risky or unsafe mail needs a person,
- keep **routing, identity, actions and safety separate** so that one concern never silently decides another,
- have a **single source of truth**: every run (single or batch) is stored in the same database the UI reads, and can
  be compared with the `expected` department, priority and action in `data/emails.json`.

Prototype that triages customer emails with an LLM, using read-only mock tools and a deterministic action executor.
The only workflow is the **Microsoft Agent Framework (MAF)** graph, now **sequential**: classification → retrieval
planner (deterministic tool selection) → context agent (final decision) → optional supervisor (exception resolver)
→ backend routing policy, human review queue and follow-up Outbox.

## Implementation status

| Area | Status |
|------|--------|
| MAF workflow: classification → retrieval planner → context agent → optional supervisor (`backend/workflow_maf.py`, `backend/planner.py`) | Implemented |
| Departments Logistics, Finance, Customer Service, Repairs, Sales, HR, IT + routing policies (`data/policies.json`) | Implemented |
| Gap analysis, confidence thresholds 0.85 / 0.60 (see below), follow-up email drafts | Implemented |
| Product-support video tool (mock MCP-style tool) → reply via Outbox with advice to watch the video | Implemented |
| Batch run with workers into the UI database (`POST /batch/run`, Inbox panel, xlsx/csv report) | Implemented |
| Outbox persisted in `data/outgoingemails.json` (draft → edit → approve → *simulated* send, or discard) | Implemented |
| Human review queue: Approve / Reclassify / Reject / Request information (`/queue`, `/review/...`, `/outbox/...`) | Implemented |
| Dashboard menu: Inbox, Triage (Spam, Irrelevant, Human review, Follow-up), Departments, Outbox | Implemented |
| Trusted identity, tool gateway (name/argument/authorization validation, 2 retries on transient errors) | Implemented |
| Deterministic executor, SQLite storage, idempotency keys, duplicate/concurrency/timeout recovery | Implemented |
| FastAPI, Streamlit dashboard, evaluator against `expected` (never passed to agents) | Implemented |
| Foundry client | Implemented (`AI_FOUNDRY_ENDPOINT`, `AI_FOUNDRY_KEY`, `AI_CHAT_MODEL`, `AI_REASONING_EFFORT`, retry on 429/5xx) |
| F1 evaluation on labelled splits (tuning 89 / held-out 56): macro/weighted F1, per-class P/R/F1, confusion matrices, error slices, score card, run manifest (`backend/evaluation.py`, 🧪 Model evaluation tab) | Implemented. Latest valid runs (`gpt-6-luna`, `maf_agents_v1+r7`): department macro-F1 0.92 tuning / 0.89 held-out, spam recall 1.00; action (0.53 / 0.61) and priority (0.47 / 0.60) are weaker and stay advisory |
| Observability workbook (`docs/email-triage-observability.workbook.json`): KPIs, latency, LLM/tool/token use, safety evaluators | Implemented; stage names still reflect the removed decision gate |
| Continuous evaluation (CI regression gate, scheduled runs, feedback from human review) | Planned |
| Automated tests with a scripted LLM (labelled `simulated`) | Implemented |
| OpenTelemetry tracing (`backend/telemetry.py`): spans per email, LLM call and MAF executor; Application Insights when `APPLICATIONINSIGHTS_CONNECTION_STRING` is set in `.env`, else console; no email content in spans | Implemented |
| Decision gate (Microsoft-Decision-1 fast path) | Removed |
| CI workflow | Planned |

Foundry approach: explicitly named prompt-based agent calls (`maf_agents_v1`), not Foundry Agent Service.
Actions are executed only against the local mock store and labelled `simulated`; proposals that execute nothing are
labelled `proposed`. Follow-up emails are never really sent: approving a draft marks it sent with delivery `simulated`.

## How the MAF workflow works

The [Microsoft Agent Framework](https://learn.microsoft.com/agent-framework/) models the triage as a **graph of
executors** connected by edges (`backend/workflow_maf.py`, `build_workflow()`). Every email takes the same route;
only the last step (supervisor) is conditional.

```
 email ► intake ► classification ► retrieval_planner ► customer_context ► [supervisor] ► finish
                  (no tools)       (rules, parallel     (final decision,    only if the     │
                                    tool calls)          no tools)          decision has    ▼
                                                                            unresolved_  routing policy (backend,
                                                                            issue        mandatory for every email)
                                                                                         ► mailbox / outbox ► executor
```

| Step | Role |
|------|------|
| `classification` (LLM) | Provisional result: department, intent, `processing_purpose`, references *mentioned* in the email (not verified), product mentioned, information needs. No tools. |
| `retrieval_planner` (deterministic, `backend/planner.py`) | Chooses which read-only tools are needed from intent and information needs, validates them against the trusted identity, runs independent calls in parallel (`asyncio.gather`), plans dependent follow-ups (e.g. orders → product → support-video search). Every call is traced with tool, reason, redacted arguments, duration and status. Routing-only emails and unverified identities make **zero** customer-record calls. |
| `customer_context` (LLM, no tools) | Sees email, classification, trusted identity and the retrieved evidence and produces the final `FinalDecision` (department, priority, action, gap analysis, confidence). Evidence may overrule the classifier. |
| `supervisor` (LLM, optional) | Exception resolver only. Runs when the decision carries an `unresolved_issue`: `classification_conflict`, `multi_intent_ownership` or `fallback_requires_reasoning`. It cannot authenticate a customer, approve a refund or replace human review. |
| Routing policy (`backend/routing.py`) | Mandatory for every email: thresholds, identity/gap reasons, security and safety, mailbox choice. |
| Executor | Deterministic Python; the only writer. Agents only propose. |

| MAF concept | Used here |
|-------------|-----------|
| `@executor` | One async function per node: `intake`, `classification`, `retrieval`, `customer_context`, `supervisor`, `finish`. |
| Edges | Sequential chain; the supervisor node is skipped unless `needs_supervisor` is true. |
| `yield_output` in `finish` | The final `FlowState` is the workflow result (`get_outputs()`). |
| Shared `FlowState` | One dataclass carries email, trusted identity, tool gateway, retrieval plan, traces and each agent's output. |

A failed or invalid executor is recorded on the state and the orchestrator substitutes a human-review decision
(`backend_fallback`). Each executor emits an OpenTelemetry span (ids, counts and timings only).

## Identity check

Identity is resolved by the **backend** from the sender address (`backend/mock_system.py::resolve_identity`), never
by a model and never from order numbers or text in the email. Three checks must all pass: the sender is a known and
unique contact, the account is active, and the sender domain is registered for that customer. Result:

| Status | Meaning | Effect |
|--------|---------|--------|
| `verified` | All three checks passed | Customer-record tools are allowed and scoped to that customer ID. |
| `ambiguous` | Several customers match the sender | No protected retrieval. The system asks for identity verification (Outbox draft); it does not guess. |
| `unknown` | Sender not found, inactive account or unregistered domain | No protected retrieval; verification request draft. |

Identity is separate from routing: an unverified sender can still be routed confidently to the right department.
Identity problems produce an Outbox draft that a human approves, not a forced human routing review. Every tool also
enforces ownership itself, so the planner's check is not the only protection.

## Routing thresholds and human review

Thresholds live in `data/policies.json` → `confidence_routing` (`confidence-routing-v1`) and are applied by
`route_decision()` in `backend/routing.py`. The confidence is the agent's self-reported department confidence.

| Confidence | Result |
|------------|--------|
| ≥ `fast_threshold` **0.85** | Routed straight to the department inbox (`fast_route`). A stray "human review" flag from the model is ignored when confidence is sufficient. |
| `medium_threshold` **0.60** to < 0.85 | One reassessment with the retrieved evidence (`reassessment_limit` 1). Accepted at ≥ `context_resolution_threshold` 0.85 (`enriched_route`), otherwise human review (`medium_confidence_unresolved`). |
| < 0.60 or missing | Human review (`low_confidence`). |

Mailbox decision, in order:

1. **Security review**: only when the agent or safety evaluators flag a real risk (phishing, violence, sexual
   coercion, self-harm, abuse). Confirmed spam goes to **Spam**; no department (newsletters) goes to **Irrelevant**.
2. **Outbox**: a follow-up draft is needed (missing information, identity verification) or a product-support video
   answers the customer's problem (`support_video_reply`). Drafts are approved by a human before sending.
3. **Human review**: low or unresolved medium confidence, or `backend_fallback` (no usable AI decision).
4. Otherwise the **department inbox**.

Human review items can be Approved, Reclassified, Rejected or sent a request for information. These stay separate:
the supervisor (another AI step), human routing review (confidence), identity verification (access), human action
approval (refunds and other consequential actions) and security review (risk signals). Safety evaluators that are
unavailable fail open: the email routes by confidence and shows a visible "safety check unavailable" badge instead
of going to review. The agent's own `security_status` of "unavailable" is not a review reason.

## Batch runs

`POST /batch/run?workers=4&reset=true` (Inbox → "Run full set (batch)") processes every email with worker threads
into the same database the UI reads, shows live progress, and writes `runtime/results/batch_<stamp>.xlsx/.csv`
with expected vs actual department, priority and action, deviations and failure categories. `python -m backend.run_all
--workers 4` does the same from the command line. Use 4 workers or fewer on a single Foundry deployment (more causes
429/timeouts).

## F1 evaluation (tuning vs held-out)

The **🧪 Model evaluation** tab scores the routing on the labelled splits `data/emails_tuning.json` (89) and
`data/emails_heldout_test.json` (56), with `orders_phones_150.json` and `cases_25.json`. It starts
`python -m backend.run_all --dataset tuning|heldout` as a separate process (own database and outbox) and reads the saved
`runtime/results/maf_foundry_eval-<split>_<stamp>.eval.json`. It reports macro/weighted F1 and per-class P/R/F1 for
department, action (soft: any `acceptable_actions` counts), priority and risk, spam F1, High/Critical recall,
identity-verification rate, confusion matrices, error slices with example IDs, and a score card; deltas compare with the
previous run of the same split. Risk is a proxy (mailbox, security status, priority) because the agents emit no risk
level. Protocol: tune on the tuning split, freeze, run held-out once. The held-out split has no Critical priority.

## What we accomplished

- One MAF graph: classification → deterministic retrieval planner → context agent → optional supervisor.
- Seven departments with routing policies, gap analysis, thresholds 0.85/0.60, follow-up drafts, support-video replies.
- Human review queue, Outbox (draft → edit → approve → simulated send), Streamlit dashboard.
- Trusted identity + tool gateway (authorization-scoped read-only tools), idempotent executor, duplicate and
  timeout recovery, SQLite storage, evaluator that compares to `expected` (honouring `acceptable_departments`)
  without ever exposing it to agents.
- Tracing to Application Insights, offline tests with a scripted LLM, batch service with report.

### Latest batch (74 cases, 4 workers, 0 crashes)

Department 53 of 59 labelled emails, priority 48, action 39 (actions are compared through a mapping from the
`expected` vocabulary to the agent's actions). Results vary between runs. Remaining gaps are priority calibration and a
few vague emails (e.g. 070, 093).

## Model evaluation vs expected outcomes (earlier parallel-flow run, kept for reference)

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
Copy-Item .env.example .env   # then fill in the values below; .env is git-ignored, never commit it
```

Environment variables (`.env`):

| Variable | Required | Meaning |
|----------|----------|---------|
| `AI_FOUNDRY_ENDPOINT` | yes | OpenAI-compatible base URL of your Foundry resource, as in the project's connection example (the part before `/chat/completions`). It must belong to the same resource and region as the key. |
| `AI_FOUNDRY_KEY` | yes | API key of that Foundry resource (Foundry portal → project → Keys and Endpoint). |
| `AI_CHAT_MODEL` | yes | Name of the chat deployment that supports function calling, e.g. `gpt-6-luna`. |
| `AI_REASONING_EFFORT` | no | Reasoning effort sent to the model; default `none`. |
| `AI_PRICE_INPUT_PER_1K`, `AI_PRICE_OUTPUT_PER_1K`, `AI_PRICE_DATE` | no | Cost is shown only when all three are set; otherwise "Cost unavailable". |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` | no | Send traces and the observability workbook data (`docs/email-triage-observability.workbook.json`) to Application Insights; without it spans go to the console. |

A `Foundry HTTP 401 ... invalid subscription key or wrong API endpoint` error means the key and endpoint do not
match or the key is invalid. Every case then fails and an evaluation run scores all 0, so fix `.env` and re-run.
Check the setup with `python -c "import backend.main"` and one call: `curl -X POST "http://127.0.0.1:8000/process/email-040?reset=true"`.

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
ordinary decision (context agent, or supervisor when it ran). It returns category records such as
`{"category": "violence", "passed": false, "result": "flagged", "severity": 4}`. The API reads this callable from
`app.state.safety_evaluator` when configured. A positive result keeps the original email and decision
available, routes the item to Security review with a concise alert, and suppresses automatic actions and follow-up
drafts. When no evaluator is configured or it fails, all four categories are recorded as unavailable and the email
fails open: it routes by confidence with a visible "safety check unavailable" badge (no forced review). Safety
telemetry records only evaluator category/result/severity and routing/alert state, never message or sender content.

## Start frontend

python -m streamlit run frontend/app_multi.py --server.port 8501

## Start dsashboard

@echo off
rem Starts the backend (port 8000) and the Streamlit dashboard (port 8501), then opens the browser.
cd /d "%~dp0"

set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"

start "Backend" cmd /k "%PY% -m uvicorn backend.main:app --host 127.0.0.1 --port 8000"
timeout /t 4 /nobreak >nul
start "Dashboard" cmd /k "%PY% -m streamlit run frontend\app_multi.py --server.port 8501"
timeout /t 5 /nobreak >nul
start "" http://localhost:8501

## Start backend

python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload

