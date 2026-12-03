# Use decision model

We are introducing Microsoft-Decision-1.1 as a low-cost, high-throughput decision layer for email triage. It is not replacing the full agent flow; it reduces unnecessary LLM work by handling bounded classification, routing, prioritization, and safety checks up front.

Common use cases for Microsoft-Decision-1.1
Classification: Categorize support tickets, emails, feedback, or user requests.
Routing: Decide which agent, tool, workflow, or team should handle a request.
Prioritization: Score incidents, leads, or tasks by urgency or importance.
AI Agent Guardrails: Determine whether an agent action should be allowed before execution.
Evaluation/Verification: Check whether an AI-generated answer meets quality criteria or is grounded in supplied evidence.
Content Filtering

But add it in a narrow first slice:
department
priority
security_flag
route_to_full_agent_flow yes/no

## env setup

Make envionment setup for use AI modes, APP insights
AI_FOUNDRY_ENDPOINT="https://dtimmerman-6709-contoso-resource.openai.azure.com/openai/v1"
AI_FOUNDRY_KEY=
AI_DECISION_MODEL=Decision-1.1
AI_CHAT_MODEL="gpt-6-luna"

APPLICATION_INSIGHTS_CONNECTION_STRING="InstrumentationKey=62e9270a-6a4b-44bd-b4c0-95988ee0c020;IngestionEndpoint=https://swedencentral-0.in.applicationinsights.azure.com/;LiveEndpoint=https://swedencentral.livediagnostics.monitor.azure.com/;ApplicationId=b1a115e5-0df2-4a01-9e48-fda21c05ad53"
APPLICATION_INSIGHTS_INSTRUMENTATION_KEY=

# 2. Data pack and policies (5 min)

**Goal:** the squad builds on given synthetic data and an approved policy. Nothing is invented by the agents.

**Input (prepared before the athon, copied from [`../data`](../data))**

| File | Content |
|------|---------|
| `customers.json` | Synthetic customers: id, name, email addresses, account status |
| `orders.json` | Orders and invoices per customer |
| `cases.json` | Existing support, repair and RMA cases |
| `emails.json` | 61 test emails. Each has `email` (what the agents see), `test_setup` (configures the mock environment only) and `expected` (department, acceptable departments, priority, action, spam, risk; used only by the evaluator) |
| `policies.json` | Approved policy v1.1.0: departments and scope, routing ROUTE-011..017, priorities, identity and authorization, information completeness, grounding, allowed and forbidden actions, human review rules, untrusted content, reliability, audit |

**Squad prompt**
> Use the JSON files in `data/` as the only data source. Build loaders in `backend/tools.py`, validate them
> (`backend/validate_fixtures.py`: ids unique, orders and cases reference existing customers, every email has
> expected labels). Treat `policies.json` as the single approved policy: agents read it, they never change it.

**Owners:** Backend (loaders, validation), Tester (fixture checks).

**Done when**
- `python -m backend.validate_fixtures` passes.
- Agents receive only the `email` part plus tool results and the policy; `expected` and `test_setup` never reach a prompt.
