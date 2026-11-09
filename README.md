# AI Email Operations Center

Prototype that triages customer emails with an LLM, using read-only mock tools and a deterministic action executor.
This repo implements a **single-agent baseline** and a **multi-agent workflow** (classification, customer context,
supervisor), selectable in the API (`mode=single|multi`) and dashboard. See `docs/Comparison_Single_vs_Multi.md`.

## Implementation status

| Area | Status |
|------|--------|
| Single agent with model-directed function calling over read-only tools | Implemented |
| Trusted identity, tool gateway (name/argument/authorization validation, 2 retries on transient errors) | Implemented |
| Deterministic executor, SQLite storage, idempotency keys, duplicate/concurrency/timeout recovery | Implemented |
| FastAPI (`/emails`, `/process/{id}`, `/runs/{id}`, `/runs/{id}/evaluation`), Streamlit dashboard | Implemented |
| Evaluator against `expected` (never passed to agents) | Implemented |
| Foundry client | Implemented, verified live (`AI_CHAT_MODEL`, `AI_REASONING_EFFORT`, retry on 429/5xx) |
| Automated tests with a scripted LLM (labelled `simulated`) | Implemented |
| Live Foundry end-to-end runs (`python -m backend.run_all`) | Done: single and multi, 30 emails each |
| OpenTelemetry tracing (`backend/telemetry.py`): spans per email, LLM call and MAF executor; Application Insights when `APPLICATIONINSIGHTS_CONNECTION_STRING` is set in `.env`, else console; no email content in spans | Implemented |
| CI workflow | Planned |
| Multi-agent mode (backend, API, dashboard) and live comparison (N=1; repeat before concluding) | Implemented |
| Decision gate (`AI_DECISION_MODEL`, Foundry Decisions API) in front of the full flow; `--gate`, `gate=true`, UI checkbox | Implemented on Microsoft-Decision-1 (`/providers/microsoft/v1/systemone`); measured in [docs/performance_flow.md](docs/performance_flow.md) |

Foundry approach: explicitly named prompt-based agent calls (`single_agent_v1`), not Foundry Agent Service.
Actions are executed only against the local mock store and labelled `simulated`; proposals that execute nothing are
labelled `proposed`. A scripted-LLM run is always labelled `simulated` and is never presented as a Foundry response.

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
.\start_frontend.ps1    # Streamlit on :8501: multi-agent dashboard (frontend\app_multi.py, other terminal)
# Older single/multi selector page: python -m streamlit run frontend\app.py
```

Without credentials, choose the **simulated** model in the dashboard (email-003 only):

```powershell
curl -X POST "http://127.0.0.1:8000/process/email-003?llm=simulated&reset=true"
```

With Foundry configured: `curl -X POST "http://127.0.0.1:8000/process/email-003?reset=true"`.
Runs are stored in `runtime/prototype_single.db` (git-ignored). Each approach gets its own database.

## Tests

```powershell
python -m pytest                          # offline, scripted LLM
$env:RUN_LIVE_FOUNDRY="1"; python -m pytest -m live -s   # one actual Foundry run of email-003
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
