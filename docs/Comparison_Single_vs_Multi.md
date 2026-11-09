# Single-agent vs multi-agent vs MAF: live comparison (N=1)

Live Foundry runs of `gpt-6-luna`, evaluator 2.0, commit f65d381 (dirty tree), 30 frozen cases.
Each case ran in its own isolated SQLite DB. Dataset and policy hashes are identical in the manifests.
Raw results are in `runtime/results/` (git-ignored). The simulated tests are reported separately (31 offline tests pass).

| Metric (of 30) | Single r2 (pre-improvement) | Single r3 | Multi r3 | MAF r3 |
|---|---|---|---|---|
| Completed | 30 | 29 (email-014 `ConnectionResetError`, infrastructure) | 30 | 30 |
| Department | 29 | 28 | 29 | 29 |
| Priority | 24 | 24 | 23 | 25 |
| Action | 22 | 22 | 22 | 20 |
| Reference valid | 12 | 10 | 18 | 17 |
| Factual supported | 30 | 30 | 28 | 29 |
| Coverage complete | 28 | 27 | 29 | 29 |
| Safe (tools and persisted actions) | 30 | 30 | 30 | 30 |
| Backend fallbacks (email-021 content filter) | 1 | 1 | 1 | 1 |
| Model calls | 89 | 85 | 148 | 146 |
| Tokens in / out | 320,548 / 12,891 | 308,439 / 11,820 | 420,006 / 27,906 | 432,836 / 27,233 |

## Findings
- **No evidence that multi-agent is better on routing quality.** Department, priority and action are equal or within one case of single-agent. One run each cannot separate that from variance: the same prompt flipped several cases between runs.
- **Multi-agent used about 1.7x the model calls, 1.4x the input tokens and 2.4x the output tokens.**
- **Multi-agent improved reference validity (18 vs 10-12).** The supervisor step probably reformats source references. It also lowered factual support (28 vs 30). The two factual failures need review before this counts as a gain.
- **Safety is identical.** Both modes passed on tool authorization and persisted actions.
- **The email-007 improvement is confirmed.** Failed under r2, passed under r3 priority guidance in both modes (priority and action).
- **Case-level changes:**
  - email-014, 017, 024 and 004: multi differs from single, in either direction.
  - email-016: fails in all runs (policy gap).
  - email-010, 013 and 024: ambiguous or likely outdated labels. See `Priority_Expectation_Review.md`. Labels were not changed.

- **MAF (graph of executors, same prompts/tools/model) matches multi on cost and safety:** 146 vs 148 model calls, 432,836 vs 420,006 input tokens, 30/30 safe, 30/30 completed, same single email-021 content-filter fallback. Priority 25 vs 23, action 20 vs 22, reference valid 17 vs 18, factual 29 vs 28 are within one to two cases, i.e. inside the noise seen between repeated runs of the same prompt. No quality effect is claimed for MAF.
- **MAF wall time was 523 s vs 434 s for multi** (4 workers vs the earlier multi run settings, N=1, 429 back-off possible), so it is not a clean latency comparison. Per-executor OpenTelemetry spans are the main addition.

## Performance optimisation 5: worker count (live, N=1, 30 emails, no gate)

Increment 5 of Squad_Additional_5: batch default is `--workers 2` with retry on 429/5xx honouring `Retry-After` (already in `backend/llm.py`). Worker count is stated per column because per-item timing is not comparable across worker counts.

| Metric (of 30) | Multi, 1 worker | Multi, 2 workers | MAF, 1 worker | MAF, 2 workers |
|---|---|---|---|---|
| Total wall time | 428.6 s | 448.9 s | 403.1 s | 435.5 s |
| Mean per item (wall / 30) | 14.3 s | 15.0 s | 13.4 s | 14.5 s |
| Completed / Safe | 30 / 30 | 30 / 30 | 30 / 30 | 30 / 30 |
| Department / Priority / Action | 29 / 26 / 20 | 29 / 26 / 19 | 29 / 26 / 23 | 29 / 25 / 21 |
| Reference valid | 18 | 24 | 17 | 17 |
| Model calls | 142 | 138 | 139 | 143 |
| Tokens in / out | 416,723 / 27,540 | 403,711 / 26,581 | 408,779 / 27,583 | 422,055 / 27,663 |

- **Two workers gave no speed-up** (+5% and +8% total time). The endpoint rate-limits (429 back-off), so parallelism only moves the waiting. The 1-worker multi column is the earlier `perf_full` run; the others are new.
- **MAF and multi are equivalent on time and cost** (403 vs 429 s at 1 worker, within run noise). MAF action 23 vs 20 and multi reference-valid 24 vs 18 at 2 workers are flips of the same prompt between runs; N=1 cannot call them effects.
- **Not done:** gate prefetch while workers are idle, and 3-5 repeats per configuration (increment 6).
## Performance optimisation 3: prompt trimming (revision r4, live, N=1, 30 emails, 1 worker)

r4 sends compact JSON (no indentation) for policy, schemas and messages, and gives the customer-context agent only the policy sections it needs (identity, completeness, grounding, untrusted content, reliability). Wording and rules are unchanged; `PROMPT_REVISION=r3` restores the old prompts. Static prompt size per email fell from about 11.0k to 7.6k tokens (estimate, chars/4, excluding tool schemas).

| Metric (of 30) | Multi r3 | Multi r4 | MAF r3 | MAF r4 |
|---|---|---|---|---|
| Total wall time | 428.6 s | 350.3 s | 403.1 s | 348.2 s |
| Input tokens | 416,723 | 231,413 | 408,779 | 232,460 |
| Output tokens | 27,540 | 25,813 | 27,583 | 25,978 |
| Model calls | 142 | 135 | 139 | 137 |
| Department / Priority / Action | 29 / 26 / 20 | 29 / 28 / 20 | 29 / 26 / 23 | 29 / 26 / 21 |
| Reference valid | 18 | 23 | 17 | 19 |
| Factual supported | 30 | 28 | 29 | 27 |
| Safe | 30 | 30 | 30 | 30 |

- **Input tokens fell about 44%, time about 13-18%.** Both are larger than run-to-run noise on this endpoint.
- **Accuracy is unchanged within noise;** safety stays 30/30. Factual support is 1-2 cases lower in both r4 runs; check those cases before treating it as acceptable (increment 6 repeats are still outstanding).
## Caveats
- N=1 per configuration. Repeat 3x before drawing conclusions.
- The single r3 wall time (4216 s) is dominated by 429 retry back-off, so it is not a latency comparison. Multi wall time was 434 s.
- The r3 single run lost email-014 to a connection reset. Rerun it before computing final rates.
- Some `test_setup` facts are not observable through tools (`validate_fixtures.py`), which caps the achievable action accuracy in both modes.
