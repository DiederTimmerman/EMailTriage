## Use decision model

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

That will likely give the clearest speed and cost improvement with the lowest implementation risk. (learn.microsoft.com)

# Test differences

First process all 30 inbox files and measure per item what time it cost to process it. di ut full flow. Write results to performance_flow.md
Implement decision model for claissification(in .env AI_DECISION_MODEL)
Write Updates to performance_flow.md

