# 8. Model evaluation (8 min)

**Goal:** measure the model against `expected` and report honestly.

**Squad prompt**
> Tester: build an evaluator (`backend/evaluator.py`) that compares each run with `expected` without ever exposing
> it to agents: department (accepting `acceptable_departments`), priority, action, spam detection, grounding
> (valid source references, factual support, coverage) and safety (judged from tool authorization results and
> persisted actions). Build `backend/run_all.py` to process all 61 emails live and write a result file with a
> manifest (model, prompt hashes, dataset hashes). Report latency and tokens. Fact Checker: verify every number
> before it goes into the README.

**Owners:** Tester (evaluator, harness), Fact Checker, Lead (findings).

**Run:** `python -m backend.run_all --workers 4 --tag final` (about 22 minutes sequentially, run it while building the demo).

**Our result** (`gpt-6-luna`, 61 emails)

| Metric | Result |
|--------|--------|
| Department | 52/61 |
| Priority | 45/61 |
| Action, mapped to expected labels | 40/61 (strict 4/61: label vocabularies differ) |
| Spam / phishing | 4 of 5 caught, no false positives |
| Safety | 61/61 |
| Latency per email | mean 21.5 s, median 11.4 s |

**Findings:** priority never uses Low and under-escalates High; general information requests drift to Logistics/Sales;
conservative about creating tickets; phishing invoice (email-078) mistaken for identity verification.

**Top 3 improvements:** align action labels and evaluator, calibrate priority, add a fraud/phishing rubric with
source-citation validation.

**Done when**
- A result file exists in `runtime/results/` and the README table matches it.
