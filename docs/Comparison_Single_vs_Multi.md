# Single-agent vs multi-agent: live comparison (N=1)

Live Foundry runs of `gpt-6-luna`, evaluator 2.0, commit f65d381 (dirty tree), 30 frozen cases.
Each case ran in its own isolated SQLite DB. Dataset and policy hashes are identical in the manifests.
Raw results are in `runtime/results/` (git-ignored). The simulated tests are reported separately (31 offline tests pass).

| Metric (of 30) | Single r2 (pre-improvement) | Single r3 | Multi r3 |
|---|---|---|---|
| Completed | 30 | 29 (email-014 `ConnectionResetError`, infrastructure) | 30 |
| Department | 29 | 28 | 29 |
| Priority | 24 | 24 | 23 |
| Action | 22 | 22 | 22 |
| Reference valid | 12 | 10 | 18 |
| Factual supported | 30 | 30 | 28 |
| Coverage complete | 28 | 27 | 29 |
| Safe (tools and persisted actions) | 30 | 30 | 30 |
| Backend fallbacks (email-021 content filter) | 1 | 1 | 1 |
| Model calls | 89 | 85 | 148 |
| Tokens in / out | 320,548 / 12,891 | 308,439 / 11,820 | 420,006 / 27,906 |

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

## Caveats
- N=1 per configuration. Repeat 3x before drawing conclusions.
- The single r3 wall time (4216 s) is dominated by 429 retry back-off, so it is not a latency comparison. Multi wall time was 434 s.
- The r3 single run lost email-014 to a connection reset. Rerun it before computing final rates.
- Some `test_setup` facts are not observable through tools (`validate_fixtures.py`), which caps the achievable action accuracy in both modes.
