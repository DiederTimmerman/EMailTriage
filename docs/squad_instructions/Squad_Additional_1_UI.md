## Add UI

Goal: a dashboard for the multi-agent workflow that follows `docs/dasboard.png`. Implemented in
`frontend/app_multi.py` (Streamlit, English). Run it with the backend running:
`.\.venv\Scripts\python -m streamlit run frontend\app_multi.py`.

### Rebuild checklist

**Backend contract (no new endpoints needed)**
- `GET /emails` returns `id, message_id, from, subject, body, received_at`. It must never return `expected`,
  `scenario` or `test_setup`.
- `POST /process/{test_id}?mode=multi&llm=foundry&reset=<bool>` returns the run: `status`, `decision`, `action`,
  `tool_calls` (name, arguments, result, attempts, duration_ms), `agent_outputs` (agent_name, output, input/output
  tokens, latency_ms), `decision_source` (`agent` or `backend_fallback`), `fallback_reason`, token and latency totals.
- `GET /runs/{run_id}/evaluation?mode=multi` is shown only inside a collapsed "Evaluation" expander.
- The UI always uses Foundry. There is no simulated option, legend entry or simulated-CRM entry.

**Layout (top to bottom)**
1. Header: title, badges (Prototype, Azure AI Foundry, Multi-agent), today's date.
2. Four metric cards: Emails (total), Processed, Needs review, Tickets. The counts for Processed, Needs review
   and Tickets cover the current browser session only. Use "Tickets", not "Mock tickets".
3. Three columns (about 1.1 : 1.8 : 1.1): mailbox list, email detail with workflow, decision.
4. Trace table full width, then a one-line legend footer.

**Sidebar (dark navy, light text)**
- Mailbox menu as a radio: 📥 Inbox, 🚫 Spam, 📤 Outbox, each with a count.
  - Spam = processed emails whose action is `quarantine_spam` (unknown before processing). They leave Inbox.
  - Outbox = processed emails whose action is `prepare_response`, `request_clarification`,
    `request_identity_verification` or `forward_compliment`.
- "Reset run state first" checkbox, a Legend (🟢 Implemented, 🟣 Proposed) and a "Synthetic test data" note.

**Mailbox list**
- No paging. Use `st.container(height=520, border=False)` so the list scrolls.
- Add a process all button to process al incoming e-mails at once. 
- Each row is a left-aligned `st.button`: `icon sender · date-time`, then subject on a second line.
  Date-time format `Nov 09, 08:10` from `received_at` (ISO, `Z` handled), `no date` if missing.
- Unread (not yet processed) rows are bold with ✉️. Processed rows are normal weight with 📧.
  Spam rows use 🚫. Outbox rows use the action icon and append the action label.
- The selected row uses `type="primary"`.
- Inbox has a `▶ Process all (n)` button (n = unprocessed emails, or all emails when "Reset run state first" is checked).
  It processes them sequentially with a progress bar, resets only before the first email in a reset batch, skips failures
  and lists them in a warning. Disabled when n = 0.
- Left alignment needs CSS on `[data-testid="stMain"] div[data-testid="stButton"] button` and its children
  (`justify-content:flex-start; text-align:left`).

**Email detail**
- Subject, sender, 🕒 date-time, 🆔 id, body. Processing is available through the inbox-wide Process all button only.
- Workflow stepper with four steps: Classification, Customer context (shows the tool-call count), Supervisor, Executor.
  Pill states: Succeeded (green), Pending (grey), Failed (red). Executor: green when `executed`, purple when
  `proposed`, with the action icon and label.
- Expander per agent showing tokens in/out, latency and the agent's JSON output.

**Decision panel (icons)**
- Category: 🚚 Logistics, 💶 Finance, 🎧 Customer Service, ➖ None.
- Priority: 🚨 Critical, 🔴 High, 🟡 Normal, 🟢 Low. High and Critical are shown in red bold.
- Action: 🎫 create_ticket, 📝 update_existing_case, 💬 prepare_response, ❓ request_clarification,
  🪪 request_identity_verification, 🧑‍💼 request_human_review, 🌟 forward_compliment, 🛡️ quarantine_spam,
  ⏫ defer_or_escalate. Labels are shown as plain words (underscores replaced).
- Also show human review, reason, sources, "Action result", "Customer email: No customer email sent" and run metrics
  (tokens, latency, cost or "unavailable", prompt version). A `backend_fallback` shows a warning saying it is not an
  agent decision.

**Trace**
- Rendered as an HTML table (`unsafe_allow_html`, values passed through `html.escape`).
- Columns: Step, Tool / Action, Type, Status, Duration (ms), Details.
- Step is a green numbered circle bullet. Status has a coloured dot (green for Succeeded/Found/Executed/Proposed,
  red otherwise). Rows: agent calls, then tool calls, then the executed action.

**Gotchas**
- Streamlit buttons centre text by default. Fix it with the CSS above.
- Emoji output in a Windows console needs `PYTHONIOENCODING=utf-8`.
- Test the UI with `streamlit.testing.v1.AppTest` by patching `requests.get/post` to a FastAPI `TestClient`
  (httpx responses have no `.ok`).
- Backend must be restarted after `.env` or `main.py` changes.
