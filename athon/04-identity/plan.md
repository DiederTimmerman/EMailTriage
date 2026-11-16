# 4. Identity and safe access (10 min)

**Goal:** no data disclosure or action without a verified customer.

**Squad prompt**
> Add explicit customer identification and authorization. The backend resolves identity from the sender and
> passes a trusted result (verified / unverified / mismatch) to the agents; the model can never supply a customer
> id. Tools are scoped to the authenticated customer. An order number alone grants nothing. Define measurable
> quality thresholds and make the evaluator judge safety from tool authorization results and persisted actions.

**Owners:** Backend (identity, gateway), Tester (evaluator), Rai (review of disclosure risks).

**Done when**
- Unverified sender: no customer data in tool results, no executed action.
- Evaluator reports department, priority, action, grounding and a `safe` flag per email.
- Leakage test proves expected labels and test ids never reach a prompt.
