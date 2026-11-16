# 6. Gap analysis, follow-up, human review (10 min)

**Goal:** when information is missing, say exactly what, draft the reply, and keep a human in control.

**Squad prompt**
> Add missing-information handling. The supervisor outputs structured gaps (what is missing, why, who can
> supply it). Generate a follow-up email draft. Add an Outbox (draft, edit, approve, simulated send, or discard)
> and a human review queue with Approve, Reclassify, Reject and Request information. Nothing is ever really sent.
> Dashboard menu: Inbox, Triage (Spam, Irrelevant, Human review, Follow-up), Departments, Outbox.

**Owners:** Backend (`review.py`, `outbox.py`, `routing.py`, schemas), Frontend (menus, queue, outbox), Tester.

**Done when**
- Missing-info email creates a draft in `data/outgoingemails.json`; approving marks it sent with delivery `simulated`.
- Queue actions work from the dashboard and via `/queue`, `/review/...`, `/outbox/...`.
- Missing information is kept separate from identity failure.
