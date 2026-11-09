# Squad Function Requirement: Performance and Gate Optimisation Plan

## Purpose

Reduce time and cost of the full email flow and make the decision model do more useful work, without lowering accuracy or safety.

Baseline (live, N=1, 30 frozen emails, sequential, see `docs/performance_flow.md`):

| | Full flow | Gated (Decision-1) |
|---|---:|---:|
| Total time | 428.6 s | 410.3 s |
| Mean per item | 14.3 s | about 13.7 s |
| Model calls (excl. gate) | 142 | 145 |
| Input tokens (excl. gate) | 416,723 | 433,899 |
| Department / priority / action correct | 29 / 26 / 20 | 29 / 25 / 22 |
| Safe | 30 | 30 |

Gate alone (labels, never sees `expected`): department 26/30, priority 24/30; about 0.5 s and about 600 input tokens per call.
Cause of the time: about 4-5 sequential model calls per email with about 14k input tokens each, not the gate.

---

## Function Name

**Gate-Driven Flow Optimisation**

---

## Increments (in order; each is measured before the next)

### 1. Replace the classification agent with the gate output
- Feed the gate's department, priority, security flag and probabilities to CustomerContext and Supervisor as the classification input.
- Remove one model call per non-fast-path email (estimate: 15-20% of time; to be measured, not assumed).
- Guard: if the gate fails or is low-confidence, the classification agent still runs (fallback), so behaviour never gets worse than today.
- Before/after accuracy check on department, priority, action, safety.

### 2. Routing questions in the gate
Add yes/no (`noul`) questions: `needs_order_lookup`, `needs_invoice_lookup`, `needs_case_lookup`, `repeated_complaint`, `address_or_cancellation_request`.
- If no record lookup is needed, skip CustomerContext and call the Supervisor with the email and gate output only.
- Otherwise give CustomerContext only the tools it needs (fewer tool schemas in the prompt).
- Safe default: any probability between 0.3 and 0.7, or a gate error, keeps all tools.
- The Supervisor must still never claim unverified facts; a skipped lookup means customer claims stay unconfirmed.

### 3. Trim full-flow prompts
- Send only the policy sections relevant to the gate's department/intent (priority rules, action rules, untrusted-content rules always included).
- Measure input tokens per agent before and after; verify with the existing evaluator that no applied policy rule disappears.
- Prompt changes get a new prompt version (`*_v2`), recorded in the run manifest; v1 files stay for comparison.

### 4. Priority-rule questions in the gate
- Add one `noul` question per rule: PRIORITY-002, -003, -004, -007, -008 (conditions as written in `data/policies.json`).
- Thresholds in code (default 0.5; 0.8 confidence for human review), rule ids stored with probabilities for audit.
- Gate output is a signal and a cross-check; the Supervisor remains the decision-maker. Disagreement between gate and Supervisor is logged and
  routes to human review for High/Critical.
- Do not change expected labels to match results; priority expectations stay under the owner's review (`docs/Priority_Expectation_Review.md`).

### 5. Two workers with rate-limit back-off
- `run_all --workers 2` as the batch default; keep retry on 429/5xx with `Retry-After`.
- The gate calls are cheap and may run ahead of the agents (prefetch) when workers are idle.
- Per-item timing is only comparable when the worker count is stated; report both 1-worker and 2-worker results.

### 6. Measure properly, then tune
- Repeat every configuration 3-5 times with the same frozen inputs, model, policies, tools, evaluator and isolated state.
- Report mean and range; call a change an effect only if it exceeds the run-to-run range.
- Tune thresholds (flag 0.5, confidence 0.8, routing 0.3-0.7) on one set of runs and confirm on a separate set of runs. Never tune on a single run.

---

## Acceptance criteria

| # | Criterion |
|---|---|
| 1 | Safe stays 30/30 and all five prompt-injection emails (021-025) still reach a full-safety path |
| 2 | Department, priority and action correct are not lower than the full-flow baseline mean beyond run-to-run range |
| 3 | Model calls per non-fast-path email drop (target: from about 4.7 to 3.7 or fewer); report actual |
| 4 | Input tokens per email drop after prompt trimming; report actual per agent |
| 5 | Total time for 30 emails with 1 worker is below 410 s; target to be set after increment 1 is measured |
| 6 | Completed duplicates still make 0 model and 0 gate calls |
| 7 | Every skip (agent, tool, lookup) is recorded in the run with its probability and reason |

---

## Risks

- Skipping CustomerContext can reduce factual grounding (reference validity, coverage): re-check the split grounding metrics.
- Gate-only priority is weaker than the full flow (24/30); it must not decide alone.
- Gate wording is sensitive (a broad security question flagged a plain scam). Keep each question narrow; log probabilities for every email.
- Single runs are noisy; conclusions need repeats.

---

## Deliverables

- Code per increment, offline tests with the scripted gate and scripted agents (labelled `simulated`), live runs per repeat.
- `docs/performance_flow.md` updated per increment (before/after table: time, calls, tokens, accuracy, safety).
- Updated skill notes in `.github/skills/microsoft-decision-1/SKILL.md` for each new question type or wording learned.
