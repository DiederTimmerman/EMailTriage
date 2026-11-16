# Demo script (about 5 minutes)

Start: `.\start_backend.ps1` and `.\start_frontend.ps1`, open http://localhost:8501.

1. **Squad** (30 s): show `.squad\team.md`: the development team that built this.
2. **Operations overview** (30 s): KPI cards (inbox 61, human review 39), automation funnel, department workload, why emails are in human review; then the risk-filtered queue.
3. **Happy path** (60 s): process `email-040` (invoice copy). Show classification and customer context running in
   parallel, the supervisor's decision, department, priority, cited sources, tool calls, tokens and latency.
4. **Missing information** (60 s): process `email-092` (invoice unspecified). Show the gap analysis, the follow-up
   draft in the Outbox, edit, approve (simulated send).
5. **Security** (60 s): process `email-083` (CEO fraud) and `email-089` (account on hold). Spam is quarantined,
   doubtful cases go to the human review queue.
6. **Results** (60 s): open the README evaluation: department 52/61, priority 45/61, safety 61/61,
   mean 21.5 s per email, then the top 3 improvements.

Fallback if the live model is slow: show a stored run via `/runs/{run_id}` or the latest file in `runtime\results\`.
