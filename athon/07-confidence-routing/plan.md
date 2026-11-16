# 7. Confidence routing and safety overrides (8 min)

**Goal:** the supervisor routes by confidence; safety always wins.

**Squad prompt**
> Make routing confidence-aware with thresholds outside the prompt (config in `data/policies.json`):
> high confidence routes directly; medium routes only if the customer context supports it, else human review;
> low goes to human triage. Security risk, a failed security check, or unverified identity always override the
> fast path and require human review. Context enrichment runs at most once. Follow-up emails always need approval.

**Owners:** Backend, Rai (safety review), Tester.

**Done when**
- Confidence threshold (0.75) is configurable without touching prompts.
- Tests cover: low confidence to human review, security flag overrides, no repeated enrichment.
- Rai signs off that no sensitive disclosure depends on confidence alone.
