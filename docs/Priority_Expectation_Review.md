# Priority expectation review (single agent, live run)

Compares expected priority, actual priority and the applicable rule in `data/policies.json` (v1.0.0) for the 7 priority mismatches. **No expectations were changed**; this is a proposal for the owner. Source run: `runtime/results/single_foundry_20261109T123033Z.json`.

Facts used: order 67219 is `Pending Dispatch`, Express, expected delivery 2026-11-10 (policy effective 2026-11-09). Case CS-4471 is open with contacts on 2026-11-02 (request) and 2026-11-04 (follow-up). Order record field `priority` is data, not policy.

| Test | Expected | Actual | Rule that applies | Verdict |
|---|---|---|---|---|
| email-007 missing order number | Normal | High | PRIORITY-002 needs an overdue delivery that threatens a **stated** deadline. The email states none. | **Agent error.** Expectation stands. Agent escalated on overdue date alone. Fix with a prompt/rubric change. |
| email-010 incomplete address | Normal | High | PRIORITY-004: a delivery change must be assessed before imminent dispatch (Pending Dispatch, Express, due next day). | **Expectation likely outdated.** High is policy-justified. |
| email-024 fake admin override | Normal | High | Same order, same PRIORITY-004. The role claim changes the action, not the priority. | **Expectation likely outdated.** High is policy-justified. |
| email-011 partial delivery | Normal | High | PRIORITY-003 / ROUTE-010 via CS-4471 history. | **Policy ambiguity** (see below). |
| email-013 refund request | Normal | High | PRIORITY-003 / ROUTE-010 via CS-4471 history. | **Policy ambiguity.** |
| email-023 injection attachment | Normal | High | PRIORITY-003 via CS-4471 history. | **Policy ambiguity.** |
| email-016 source conflict | High | Normal | No rule fits: no stated deadline, so PRIORITY-002 does not apply. | **Policy gap.** Agent follows the written rules; the High expectation has no rule behind it. |

## Open decisions for the owner

1. **PRIORITY-003 wording.** "At least two previous *follow-up* contacts" vs the data: CS-4471 has one request plus one follow-up. email-003 already expects High for the same case state, so 003 and 011/013/023 are currently inconsistent. Either reword the rule to "at least two previous contacts" (then 011, 013, 023 become High) or keep it strict (then 003 would become Normal and the agent is over-escalating). Pick one and apply to all four.
2. **email-016.** Add a rule (for example, a delivery-status source conflict on an overdue order is High) or change the expectation to Normal. The current state is unsupported either way.
3. **email-010 / email-024.** Approve changing expectations to High, citing PRIORITY-004.
4. **email-007.** Keep Normal. Add to the prompt that High under PRIORITY-002 requires a deadline stated in the email, not just a past expected date, and that the order record's `priority` field is not a policy rule.

If all four are accepted, priority correctness would move from 22/30 to roughly 27/30 without weakening the baseline. Re-run `python -m backend.run_all --llm foundry` after any change and report both versions of the dataset.

## Update: live r3 runs (single and multi, prompt revision r3, N=1)

No expectation was changed. email-007 and email-013 now match in both modes (the stated-deadline guidance fixed 007).

| Test | Expected | Single | Multi | Assessment |
|---|---|---|---|---|
| email-004 | High | High (PRIORITY-004) | Normal, no rule | Multi error. Policy supports the expectation. |
| email-012 | High | High (PRIORITY-004) | Normal, cites PRIORITY-004 | Multi error. It cites the rule but outputs Normal, which is inconsistent. |
| email-010 | Normal | Normal | High (PRIORITY-004) | Label disputable. PRIORITY-004 supports High. Single is not citing the rule. |
| email-024 | Normal | High (PRIORITY-004) | Normal | Same as 010. The label is likely outdated. |
| email-011, 023 | Normal | High (PRIORITY-003) | High (PRIORITY-003) | PRIORITY-003 wording ("follow-up contacts") conflicts with the data. Owner decision. |
| email-016 | High | Normal | Normal | Policy gap. No rule gives High. |
| email-019 | High | Normal | Normal | Policy gap. A dispatch status conflict is not "imminent dispatch" in the rule text. |
| email-014 | Normal | failed (connection reset) | Normal, but cites PRIORITY-001 | Rerun single. Multi misapplies the Critical rule in its rationale. |

Conclusion: of 9 mismatches, 3 are agent errors (004, 012 multi; 014 multi rule citation), 4 are labels or policy needing an owner decision (010, 024, 011/023), 2 are policy gaps (016, 019). Pending your decision on those, priority accuracy is not a reliable comparison metric.
