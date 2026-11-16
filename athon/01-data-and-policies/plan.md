# 1. Data pack and policies (5 min)

**Goal:** the squad builds on given synthetic data and an approved policy. Nothing is invented by the agents.

**Input (prepared before the athon, copied from [`../data`](../data))**

| File | Content |
|------|---------|
| `customers.json` | Synthetic customers: id, name, email addresses, account status |
| `orders.json` | Orders and invoices per customer |
| `cases.json` | Existing support, repair and RMA cases |
| `emails.json` | 61 test emails. Each has `email` (what the agents see), `test_setup` (configures the mock environment only) and `expected` (department, acceptable departments, priority, action, spam, risk; used only by the evaluator) |
| `policies.json` | Approved policy v1.1.0: departments and scope, routing ROUTE-011..017, priorities, identity and authorization, information completeness, grounding, allowed and forbidden actions, human review rules, untrusted content, reliability, audit |

**Squad prompt**
> Use the JSON files in `data/` as the only data source. Build loaders in `backend/tools.py`, validate them
> (`backend/validate_fixtures.py`: ids unique, orders and cases reference existing customers, every email has
> expected labels). Treat `policies.json` as the single approved policy: agents read it, they never change it.

**Owners:** Backend (loaders, validation), Tester (fixture checks).

**Done when**
- `python -m backend.validate_fixtures` passes.
- Agents receive only the `email` part plus tool results and the policy; `expected` and `test_setup` never reach a prompt.
