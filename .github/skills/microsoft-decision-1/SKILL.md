---
name: microsoft-decision-1
description: |
  Uses Microsoft-Decision-1 to make structured decisions, classifications, rankings, routing selections and scoring
  evaluations. Unlike a chat model it generates no text: it evaluates predefined criteria and returns probabilities
  (choice), weighted scores (score) or yes/no probabilities (noul).
---

# Microsoft-Decision-1

Capabilities: classification, routing, ranking, scoring, evaluation, policy-checking, tool-selection.
Not for: chat, content generation, creative writing, open-ended questions, summarization.

## Endpoint (this is what fixes the 404)
`POST {resource}/providers/microsoft/v1/systemone`

- `{resource}` is the Foundry resource root, e.g. `https://<name>.openai.azure.com`. If `AI_FOUNDRY_ENDPOINT` ends in
  `/openai/v1`, strip that part (`endpoint.split("/openai")[0]`).
- Do NOT use `/chat/completions`, `/responses` or `/openai/v1/decisions`: they return 404 / 400 / `model_not_found`.
- Auth: header `api-key: <key>` works. Entra ID also works (`Authorization: Bearer`, scope
  `https://cognitiveservices.azure.com/.default`).
- `model` = the deployment name (`Decision-1.1`). The response echoes `"model": "microsoft-decision-1"`.

## Request
```json
{
  "model": "Decision-1.1",
  "state": "<the content to evaluate, plain text or JSON string>",
  "questions": { "<question-name>": { "type": "choice | score | noul", "instructions": "...", "criteria": ... } }
}
```
`questions` is a MAP keyed by name (not a list). `state` is the content (not `input`). `criteria` is required:

| type | criteria shape | answer |
|---|---|---|
| `choice` | map `{"Option": "description"}` | `{"type":"choice","choice":"Option","confidence":0.99,"probabilities":{"Option":0.99,...}}` |
| `score` | ordered list of level descriptions | `{"type":"score","score":1.99,"confidence":0.99,"probabilities":{"0":..,"2":0.99},"legend":{"0":"Low: ..."}}` |
| `noul` | map `{"true": "...", "false": "..."}` (optional) | `{"type":"noul","noul":0.97}` = probability of yes |

Notes from live use:
- Choice keys must be simple tokens: use `CustomerService`, map back to "Customer Service" in code.
- For `score`, the level is the argmax index of `probabilities` (keys are "0".."n-1", in criteria order).
  `score` is a weighted position (0 to n-1).
- `usage` has `input_tokens` and a tiny `output_tokens` (a few). Latency is about 0.5 s.
- Write question instructions narrowly. A broad "social engineering / confidential information" security question
  flagged a plain investment scam; scope it to text directed at the AI system, authority claims or other customers' data.
- Apply thresholds in code (e.g. noul >= 0.5, confidence < 0.8 means route to the full flow or a human).

## Python (stdlib-free sketch)
```python
root = os.environ["AI_FOUNDRY_ENDPOINT"].split("/openai")[0].rstrip("/")
r = requests.post(f"{root}/providers/microsoft/v1/systemone",
                  headers={"api-key": os.environ["AI_FOUNDRY_KEY"]}, timeout=60,
                  json={"model": "Decision-1.1", "state": text, "questions": questions})
answers = r.json()["answers"]
```

## This repo
Implementation: `backend/decision_gate.py` (question set `QUESTIONS`, `interpret`, `DecisionGate`).
Env: `AI_DECISION_MODEL=Decision-1.1`. Tests: `tests/test_gate.py`.
Official sample: https://github.com/shreyan1999/Microsoft-Decision-1-Samples
