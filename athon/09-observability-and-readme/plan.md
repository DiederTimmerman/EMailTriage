# 9. Observability and README (4 min)

**Goal:** make the run traceable and the project explainable.

**Squad prompt**
> Infra: add OpenTelemetry spans per email, LLM call and workflow executor (ids, counts, timings, never email
> content); export to Application Insights when `APPLICATIONINSIGHTS_CONNECTION_STRING` is set, else console.
> Lead: update the README with how the workflow works, what we accomplished, the evaluation findings and the
> top 3 improvements. Scribe: merge decisions.

**Owners:** Infra, Lead, Scribe.

**Done when**
- Spans appear per email, LLM call and executor; no email content in them.
- README has setup, run instructions, the MAF diagram, evaluation table and improvements.
- `python -m pytest -q` is green (22 passed).
