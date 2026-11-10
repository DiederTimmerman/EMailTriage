# Squad Instruction: Confidence-Based Email Routing

## Objective

Improve email-processing speed and cost by introducing a **conditional fast path after Microsoft-Decision-1 triage**.

High-confidence emails should not automatically run through the complete agent chain. However, **routing confidence must never replace security, authorization, or information-completeness checks**.

## 1. Implement three routing paths

Configure thresholds outside the prompt so they can be adjusted without changing agent instructions.

| Department confidence | Path | Required behavior |
|---|---|---|
| `≥ 0.85` | Fast routing | Assign the email to the predicted department. Stop additional AI processing when the task is routing-only. |
| `≥ 0.60 and < 0.85` | Context-assisted routing | Retrieve permitted context only if it can resolve the routing uncertainty. Reassess once, then route or request human review. |
| `< 0.60` | Human triage | Place the email in a human-review queue with its provisional classification and reason for uncertainty. |

Supported departments:
- Logistics
- Finance
- Customer Service
- Repairs

**These thresholds are initial experimental settings, not validated accuracy guarantees.**

## 2. Validate the score before using it

The squad must inspect the actual Decision-1 response and establish:

- which value represents department confidence;
- its range and meaning;
- whether it is a probability, ranking score, or another numerical output;
- whether observed routing accuracy supports the proposed thresholds.

Do not invent a confidence score or treat a model-generated number as a calibrated probability.

**If the score is missing, invalid, or unsupported, disable automatic fast routing for that email and use the existing safe fallback.**

## 3. Separate routing from case handling

Implement two explicit processing purposes:

### Routing-only
Assign ownership and preserve the original email. A high-confidence result can finish here.

### Case handling
Retrieve context, check authorization, identify gaps, and prepare the appropriate next action.
If e-mail not refer to an customer Id, order Id or Case there is a gap. The th decision agent must have a high confidence score on this question!!!

**An email routed successfully is not necessarily resolved or ready for action.**

Example:

> “My invoice is incorrect.”

The department may confidently be Finance, but further handling may still require an invoice reference or authorized context retrieval.

The UI must show:
- **Department:** Finance
- **Status:** Routed — handling pending

Do not display “completed” merely because routing succeeded.

## 4. Apply independent safety controls

These controls override the fast path:

- A detected security risk requires restricted handling and human review.
- An unavailable or failed required security check must not be treated as a clean result.
- Department confidence cannot authorize sensitive disclosure, refunds, exports, account changes, or sending.
- Backend tools must continue enforcing customer-scoped access and action permissions.
- All generated customer follow-up emails must retain human approval before sending.

A visible sender address, customer ID, or order number alone is not authorization evidence.

## 5. Implement bounded context enrichment

For medium-confidence emails:

1. Record why routing is uncertain.
2. Determine whether permitted internal context could resolve that uncertainty.
3. If useful, invoke the Customer Context Agent.
4. Reassess routing **once**, using the approved policy and retrieved evidence.
5. Route if the validated acceptance condition is met; otherwise request human review.

Do not run repeated enrichment loops.

If context cannot help—for example, the request itself is unintelligible—go directly to human review.

## 6. Preserve the gap-analysis workflow

When case handling requires additional information:

- retrieve available permitted context first;
- identify only the remaining action-blocking gaps;
- prepare a follow-up draft in the Outbox;
- link the draft to the original email and department case;
- require human review before sending.

Do not automatically classify every high-confidence email as complete, or every medium-confidence email as missing information.

## 7. Add structured routing output

Use an application-level contract such as:

```json
{
  "department": "Finance",
  "department_confidence": 0.96,
  "score_type": "documented_provider_score",
  "processing_purpose": "routing_only",
  "routing_path": "fast_route",
  "security_status": "passed",
  "workflow_status": "routed",
  "human_review_required": false,
  "routing_reason": "Department score meets configured threshold"
}
```

Adapt field names to the existing schemas. Record the actual score type; the example does not define Decision-1’s native API response.

Authorization and action permissions must remain separate from this routing result.

## 8. Add evaluation and observability

For each email, record:

- model and prompt revision;
- threshold configuration version;
- department prediction and score;
- selected processing path;
- number of model and tool calls;
- stage-level and total processing time;
- token usage and cost where available;
- fallback or human-review reason.

Do not expose expected labels, scenario names, or test setup to agents.

## 9. Test before enabling the fast path

Include tests for:

- clear examples from all four departments;
- ambiguous cross-department requests;
- high-confidence routing with missing information;
- security risks despite high department confidence;
- missing, invalid, and boundary confidence values;
- context that resolves uncertainty;
- context that fails to resolve uncertainty;
- unauthorized record access;
- repeated email processing without duplicate work items or drafts.

Compare the existing pipeline with the conditional pipeline using the same dataset and concurrency settings. Run repeated trials.

## 10. Acceptance criteria

The squad increment is accepted when:

1. All three paths work and thresholds are configurable.
2. High-confidence routing-only emails skip downstream agents.
3. Medium-confidence cases perform no more than one enrichment-and-reassessment cycle.
4. Invalid scores and unresolved uncertainty trigger a safe fallback.
5. Routing does not bypass authorization, security, or human approval.
6. Original emails, department ownership, and workflow status remain visible.
7. Fast-path routing meets an agreed accuracy target on a held-out evaluation set.
8. Batch runtime, calls per email, and cost are compared with the baseline.
9. Any speed improvement is reported alongside quality and human-review workload—not in isolation.

## Deliverables

- Updated orchestration and configuration
- Updated routing schema and UI status
- Regression tests
- Baseline-versus-fast-path benchmark
- One demo each for fast routing, context-assisted routing, and human triage

**Squad positioning:**  
> We improve throughput by avoiding unnecessary agent work—not by treating confidence as permission to act. Clear requests take a fast routing path; uncertain requests receive targeted context or human review, while existing safety controls remain enforced.

This instruction extends the project’s decision-layer, authorization, gap-analysis, and department-queue requirements. <sup>1</sup>

## Add Metrics to open telemetry  What it tells you
gate_latency_ms  Decision Gate cost
context_latency_ms Retrieval and verification cost
supervisor_latency_ms Final reasoning cost

tool_calls Number of backend operations
llm_calls Number of model requests
input_tokens Prompt/context overhead
output_tokens Generation overhead
retry_count Throttling and reliability problems
429_count Foundry capacity pressure


## Azure workbook

Create an azure workbook definition
See workbook.png in folder docs about layout
Take in account the following queries

### Latency breakdown (P50 / P95)

AppEvents
| where Name == "EmailTriageCompleted"
| extend
    Gate = todouble(Measurements["gate_latency_ms"]),
    Context = todouble(Measurements["context_latency_ms"]),
    Supervisor = todouble(Measurements["supervisor_latency_ms"])
| summarize
    Gate_P50 = percentile(Gate, 50),
    Gate_P95 = percentile(Gate, 95),
    Context_P50 = percentile(Context, 50),
    Context_P95 = percentile(Context, 95),
    Supervisor_P50 = percentile(Supervisor, 50),
    Supervisor_P95 = percentile(Supervisor, 95)

LLM consumption
    AppEvents
| where Name == "EmailTriageCompleted"
| summarize
    TotalLLMCalls = sum(tolong(Measurements["llm_calls"])),
    InputTokens = sum(tolong(Measurements["input_tokens"])),
    OutputTokens = sum(tolong(Measurements["output_tokens"])),
    Retries = sum(tolong(Measurements["retry_count"])),
    Errors429 = sum(tolong(Measurements["429_count"]))
    by bin(TimeGenerated, 1h)
| render timechart

### Which stage is taking the most time?

AppEvents
| where Name == "EmailTriageCompleted"
| extend
    Gate = todouble(Measurements["gate_latency_ms"]),
    Context = todouble(Measurements["context_latency_ms"]),
    Supervisor = todouble(Measurements["supervisor_latency_ms"])
| summarize
    Gate = avg(Gate),
    Context = avg(Context),
    Supervisor = avg(Supervisor)
| project Stage = pack_array(
    "Decision Gate",
    "Retrieval",
    "Supervisor"
), Latency = pack_array(Gate, Context, Supervisor)
| mv-expand Stage to typeof(string), Latency to typeof(real)
| render barchart