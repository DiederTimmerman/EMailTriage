# 3. Operations dashboard (15 min)

**Goal:** an operations dashboard, not a debug console: **KPIs → queue → decision workspace → audit trail**.
Agent internals are hidden behind "Show AI diagnostics".

**Owners:** Backend (`/dashboard/summary`) + Frontend (`frontend/app_multi.py`).
Run order: Backend prompt first, then Frontend.

## Squad prompt 1 – Backend aggregation
> Add `backend/dashboard.py` and `GET /dashboard/summary`. It returns, from the queue storage:
> - `kpis`: `inbox`, `processed`, `human_review`, `drafts_awaiting_approval`, `avg_processing_seconds`, `automation_rate` (routed automatically / inbox).
> - `confidence_threshold` (from `data/policies.json`, 0.75).
> - `risk_counts` and a per-message `risk` map (`high|medium|low`).
> - `exceptions`: why emails are in human review (supervisor/policy flag, low confidence, missing information, identity not verified) with counts.
> - `top_missing_information`: most frequent missing items.
> - `workload`: per department `routed` and `awaiting_review`.
> - `funnel`: Received, Classified, Routed automatically, Needs human review, Follow-up drafted.
>
> Risk rules: **High** = backend fallback, no decision, security events, identity failure, or priority High/Critical.
> **Medium** = conflicting info, confidence below threshold, or missing information. **Low** = otherwise.
> Never expose `expected`, `scenario` or `test_setup`. Add `tests/test_dashboard.py` for the risk tiers and the summary.

## Squad prompt 2 – Streamlit UI (`frontend/app_multi.py`, English)
> Build the dashboard from `/dashboard/summary`, `/queue`, `/messages/{id}` and the existing process/review/outbox endpoints.
>
> **Header + 5 KPI cards:** Inbox, Human review (warning accent), Drafts awaiting approval, Avg processing time, Automation rate.
> (There is no SLA data, so SLA breaches is replaced by avg processing time; success rate is the automation rate.)
>
> **Tab 1 – Queue & decision workspace**
> - Left: queue/folder list. In *Human review*, a segmented risk filter (All / High / Medium / Low with counts) and a risk dot on every row.
> - Right top: subject, sender and the **Process** button.
> - Right, two columns:
>   - Left column: *Original email*, then *What happened* timeline in business language:
>     Email received → Request identified → Customer verified → Order verified → Invoice located → Response prepared.
>     Derive the steps from `decision` and `tool_calls` (a tool result with `status == "found"` ticks the step); unticked steps show as not done.
>   - Right column, top to bottom: **AI summary** → **Decision tiles** (department, action, priority, review needed, confidence badge) → **Evidence used** (✅/⬜ for Email, Customer record, Order record, Invoice record).
> - Confidence badge: 🟢 ≥ 90% High (auto-approved), 🟡 ≥ policy threshold (75%) Medium (supervisor review), 🔴 below Low (human required).
> - Below: human-review actions (approve / reassign / reject), Outbox draft with approve, and a backend-fallback warning when `decision_source == backend_fallback`.
> - `Show AI diagnostics ▼` expander: agent outputs, tool-call trace table, tokens/latency, evaluation. Technical names (`classification_agent`, …) appear only here.
>
> **Tab 2 – Operations overview:** automation funnel, department workload bar chart (routed vs awaiting review),
> exceptions with top missing information, risk counts.
>
> Use `st.segmented_control`, `st.tabs`, `st.bar_chart`, `width="stretch"`. No exceptions on any folder or email.

## Done when
- `GET /dashboard/summary` returns the contract above (real data: inbox 61, human review 39, drafts 11, automation ≈ 36%).
- Tabs render; the risk filter narrows the Human review list.
- Selecting email-040 shows summary, decision, confidence badge, evidence and timeline; diagnostics are collapsed.
- A fallback email (email-089) shows the warning, and the Outbox approve still works.
- `pytest` passes (24 tests); `start_backend.ps1` + `start_frontend.ps1` run both servers.

## Gotcha
The backend runs without `--reload`: restart it after backend changes, or `/dashboard/summary` returns 404 and the UI fails.
