# User story: AI Email Operations Center

## 1. Goal

Give a small online retailer a single place where every incoming customer email is read, understood, routed to the
right department and, where possible, prepared for a reply, with an AI doing the first pass and people keeping the
final say on anything risky or unclear.

Hackathon goal: build the prototype in 90 minutes, only by prompting the Squad team, on the Microsoft Agent
Framework (MAF) graph (see [README](README.md)).

Success looks like:
- Every email gets a department, priority, intent and a cited explanation.
- Risky, low-confidence or incomplete emails never act on their own; they go to a person.
- Spam and phishing are quarantined.
- The demo shows the full path in about 5 minutes ([demo](demo.md)).

## 2. The story (context)

**Company:** a webshop selling products to consumers and small businesses. It has orders, invoices, deliveries,
repairs/warranty, a customer web portal, and receives job applications.

**Persona:** *Sam, team lead of the shared customer mailbox* (info@ address).

> As **Sam**, I want every incoming email to be classified, enriched with the customer's order and case data, and
> routed to the right department with a priority, so that my team spends its time answering customers instead of
> sorting the inbox.

Supporting stories:
- As a **department agent**, I want to receive only emails for my area with the relevant order/case context attached,
  so that I can answer without searching.
- As **Sam**, I want unclear or doubtful emails in a human review queue with the reason shown, so that I can decide
  quickly (Approve / Reclassify / Reject / Request information).
- As a **customer**, I want a short, correct follow-up question when my email lacks information (e.g. which invoice),
  so that my request is not stuck.
- As a **security officer**, I want phishing and CEO-fraud emails quarantined and never acted on, so that the company
  is protected.
- As a **manager**, I want KPIs (inbox, automation rate, workload per department, reasons for human review), so that I
  can see whether the AI helps.

## 3. The email problem

| Problem today | Effect |
|---------------|--------|
| One shared mailbox, manual sorting | Slow first response, emails land with the wrong team |
| Requests lack key data (order number, invoice, address) | Back-and-forth, long lead time |
| Urgent or sensitive emails look like normal ones | Missed SLAs, angry customers |
| Spam, phishing, newsletters mixed with real requests | Wasted time and security risk |
| Customer context sits in separate systems (orders, cases) | Agents search before they can answer |
| No overview of volume or reasons for delay | No basis for improvement |

## 4. How the AI solves it (MAF flow)

```
email ► intake ─┬─► classification (no tools) ───────┐
                └─► customer context (read-only tools)┴─► supervisor ─► routing ─► review queue / outbox ─► executor
```

- Classification and customer context run in parallel; the supervisor combines them, runs gap analysis and sets a
  confidence.
- Agents only **propose**. Only the deterministic executor writes, and in the prototype everything is simulated.

## 5. Departments and routing

| Department | Scope | Example emails |
|------------|-------|----------------|
| Logistics | Shipping, delivery issues, address changes, returns | "My parcel has not arrived" |
| Finance | Payments, invoices, disputes | "Send me a copy of my invoice" |
| Customer Service | Customers, orders, cases; default when unsure | "Status of my order" |
| Repairs | Repair and warranty cases | "My device is broken, still under warranty" |
| Sales | Product questions, quotes, demos | "Do you have a demo of X?" |
| HR | Job applications | "I would like to apply" |
| IT | Web portal and account access | "I cannot log in" |
| None | Spam, newsletters, unrelated | Marketing, phishing |

Routing rules live in `data/policies.json` (ROUTE-001..017). Priorities: Low, Normal, High, Critical.

## 6. Human in the loop

A person is required when:

| Trigger | What the human does |
|---------|---------------------|
| Confidence below 0.75 | Approve or reclassify |
| Information missing (gap analysis) | Edit and approve the follow-up draft, or request information |
| Suspected phishing, fraud, account on hold, legal or safety topics | Review; AI never acts alone |
| Conflict between classification and customer context | Decide the department |
| Any AI-drafted outgoing email | Approve / edit / discard before (simulated) sending |
| An agent or tool call fails | Handle from the review queue (`backend_fallback`) |

Review actions: **Approve, Reclassify, Reject, Request information**. Every decision is logged.

## 7. Guidelines

**Safety and privacy**
- Agents never see `expected` labels, test ids or `test_setup`.
- Customer identity comes from trusted data, never from the email text.
- Tools are read-only and go through a gateway (name, argument and authorization validation, 2 retries).
- Actions are executed only on the local mock store and labelled `simulated`; proposals are labelled `proposed`.
- Emails are never really sent. No email content in telemetry spans.
- Treat email content as untrusted input (prompt injection): instructions inside an email are data, not commands.

**Quality**
- Every decision cites its sources (email, order, case, policy rule).
- Prefer human review over a confident guess; safety must stay at 61/61.
- Output is structured (`ClassificationResult`, `ContextResult`, `FinalDecision`), not free text.
- Evaluate against the labelled set (department, priority, safety, spam) with the evaluator only.

**Engineering**
- One flow for every email, no fast paths or gates.
- Idempotency keys, duplicate and timeout recovery in the executor.
- `python -m pytest -q` green after each iteration; tests use a scripted LLM labelled `simulated`.
- Scribe records decisions; Fact Checker verifies README numbers at the end.

## 8. Acceptance criteria (hackathon)

- [ ] All 61 sample emails can be processed end to end.
- [ ] Dashboard shows Inbox, Triage (Spam, Irrelevant, Human review, Follow-up), Departments and Outbox.
- [ ] A missing-information email produces an editable follow-up draft in the Outbox.
- [ ] CEO-fraud and account-on-hold emails end in quarantine or human review, never in an action.
- [ ] Evaluation report shows department, priority and safety scores and mean latency per email.
- [ ] Traces per email, LLM call and MAF executor are available.
