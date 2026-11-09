## Make this squad 

This is the team

DEVELOPMENT SQUAD                  APPLICATION AGENTS            Foundry Model
Builds the solution                Processes customer emails     General Chat Model

Lead                               Classification Agent          Decision Model
Backend Engineer                   Customer Context step         General Chat Model
Foundry AI Engineer                Completeness step             General Chat Model
Frontend Engineer                  Supervisor Agent              General Chat Model
QA Engineer                        Action step                   General Chat Model 

The development squad and the runtime agents are two different teams.

### Team roles

1. Lead / Architect
Define a shared request, context, decision and run-result schema before parallel implementation. Build the orchestrator that calls the other components. Keep the prototype small and integrate one working email flow first.

Deliverables:

- Shared schemas.
- process_email(test_id) workflow.
- Clear error handling.
- Working launch instructions.

2 Backend & Tools Engineer
Implement local JSON-backed customer, order and invoice lookups. Verify customer ownership before returning order or invoice information. Expose the API and persist mocktickets in SQLite. Prevent duplicate actions using a unique idempotency key.

Deliverables

- All API calls
- Mocktool functions.
- Persistent run and ticket records.
- pytest for each API method call

3 Foundry AI Engineer
Use the connection example from the selected Azure AI Foundry project. Implement classification and supervisor analysis with validated structured output. Treat emails and attachments as untrusted content. Ground factual claims in tool results.

4 Frontend Engineer
Build a Streamlit dashboard that calls FastAPI. Show the selected email, tool results, supervisor decision, mockticket(s) and processing status. Keep Azure credentials out of the frontend. Mak

Deliverables

Email selector.
Process button.
Step-by-step results.
Source references.
Implemented/simulated/proposed labels.
Clear API error display.

5 QA & Evaluation Engineer
Validate the 30-email dataset and customer/order references. Keep expected outcomes outside agent input. Test source conflicts, promptinjecties and duplicate processing. Check actual tool actions, not just generated text.

Deliverables

Dataset consistency checks.
Happy-path test for email-001.
Unauthorized invoice-access test.
Prompt-injection test.
Duplicate-ticket test.
Evaluation summary.

Deliverables

Foundry connection smoke test.
Classification prompt.
Supervisor prompt.
Output validation.
Explicit failure reporting—no silent mock result presented as an actual Foundry response.
If your course requires Foundry Agent Service, use that. Otherwise, specialized prompt-based calls are a simpler prototype implementation.

## Squad rules

These are the rules:

- The Lead owns shared schemas and integration.
- No credentials in Git.
- Mock failures and conflicts are configured by the test harness.

## Definition of done

First prototype is ready when you can:

Select one email in the dashboard.
Dashboard concept: email, department, priority, missing information, agent status and proposed action, with the underlying analysis available for inspection.
Use one agent to handle the flow in first ptototype.
Show actual customer and order toolcalls on dashboard.
Show a real Foundry supervisor response.
Persist one mockticket.
Process the same message again without creating another ticket.
use one flow only.
Explain what is implemented, simulated and still proposed.
Create and update readme

## Shared squad mission

Give the squad this brief:

Build a runnable AI Email Operations Center prototype (in VS Code/GitHub Codespaces) using Azure AI Foundry.

Start with processing one synthetic customer email and one AI agent (General Chat model end-to-end): 

- classify it.
- retrieve customer and order context using local mocktools
- then check for completeness
- obtain a structured supervisor decision
- and persist a mockticket in tickets.json.

Start with checking if AI enpoints work
Provide a Streamlit dashboard

FastAPI endpoints
Execution traces (log api calls too) 
and evaluation against 30 test scenarios using e