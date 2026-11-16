# Squad Instruction: Confidence-Based Email Routing with the supervisor agent

## Objective

Make supervise routing aware

## 1. Implement three routing paths

Configure thresholds outside the prompt so they can be adjusted without changing agent instructions.

| Department confidence | Path | Required behavior |
|---|---|---|
| `≥ 0.85` | Fast routing | Assign the email to the predicted department. 
| `≥ 0.60 and < 0.85` |  if customer cotext agent is condident route else request human review. |
| `< 0.60` | Human triage |

## 2. Apply independent safety controls

These controls override the fast path:

- A detected security risk requires restricted handling and human review.
- An unavailable or failed required security check must not be treated as a clean result.
- Department confidence cannot authorize sensitive disclosure, refunds, exports, account changes, or sending.
- Backend tools must continue enforcing customer-scoped access and action permissions.
- All generated customer follow-up emails must retain human approval before sending.

A visible sender address, customer ID, or order number alone is not authorization evidence.

## 3. Implement bounded context enrichment

For medium-confidence emails:

1. Record why routing is uncertain.
2. Determine whether permitted internal context could resolve that uncertainty.
3. Reassess routing **once**, using the approved policy and retrieved evidence.
4. Route if the validated acceptance condition is met; otherwise request human review.

Do not run repeated enrichment loops.

If context cannot help—for example, the request itself is unintelligible—go directly to human review.

## 4. Preserve the gap-analysis workflow

When case handling requires additional information:

- retrieve available permitted context first;
- identify only the remaining action-blocking gaps;
- prepare a follow-up draft in the Outbox;
- link the draft to the original email and department case;
- require human review before sending.

Do not automatically classify every high-confidence email as complete, or every medium-confidence email as missing information.

## 5. Add structured routing output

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

## 6. Add evaluation and observability

For each email, record:

- model and prompt revision;
- threshold configuration version;
- department prediction and score;
- selected processing path;
- number of model and tool calls;
- stage-level and total processing time;
- token usage and cost where available;
- fallback or human-review reason.

add evaulation statistics to open telemetr. see also #7 workbook 

## 7 Azure workbook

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