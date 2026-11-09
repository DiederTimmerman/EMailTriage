"""Multi-agent dashboard: inbox, email, 4-step agent workflow, decision and trace (layout follows docs/dasboard.png)."""
import html
import os
from datetime import date, datetime

import requests
import streamlit as st

API = os.getenv("BACKEND_URL", "http://127.0.0.1:8000")
MODE = "multi"
INBOX_HEIGHT = 520
AGENTS = [
    ("classification_agent", "Classification", "no tools"),
    ("customer_context_agent", "Customer context", "read-only tools"),
    ("supervisor_agent", "Supervisor", "policy decision"),
]

st.set_page_config(page_title="AI Email Operations Center", layout="wide")
st.markdown(
    """
<style>
section[data-testid="stSidebar"] {background:#0b1f4d;}
section[data-testid="stSidebar"] * {color:#e6ecff !important;}
.badge{display:inline-block;padding:2px 10px;border-radius:6px;border:1px solid;font-size:.8rem;margin-left:8px}
.b-green{color:#0f766e;border-color:#0f766e}.b-blue{color:#1d4ed8;border-color:#1d4ed8}
.card{border:1px solid #e5e7eb;border-radius:10px;padding:14px 16px;display:flex;gap:14px;align-items:center;background:#fff}
.icon{width:48px;height:48px;border-radius:10px;display:flex;align-items:center;justify-content:center;font-size:1.5rem;color:#fff}
.card .num{font-size:1.9rem;font-weight:700;line-height:1;color:#111827}.card .lbl{color:#6b7280;font-size:.85rem}
.step{text-align:center;font-size:.8rem;color:#111827}
.dot{width:38px;height:38px;border-radius:50%;margin:0 auto 4px;display:flex;align-items:center;justify-content:center;color:#fff;font-weight:700}
.s-ok{background:#16a34a}.s-sim{background:#2563eb}.s-prop{background:#7c3aed}.s-fail{background:#dc2626}.s-idle{background:#9ca3af}
.pill{display:inline-block;padding:1px 8px;border-radius:5px;border:1px solid;font-size:.72rem;margin-top:4px}
.p-ok{color:#15803d;border-color:#15803d}.p-sim{color:#1d4ed8;border-color:#1d4ed8}.p-prop{color:#6d28d9;border-color:#6d28d9}
.p-fail{color:#b91c1c;border-color:#b91c1c}.p-idle{color:#6b7280;border-color:#9ca3af}
.kv{display:flex;justify-content:space-between;padding:6px 0;border-bottom:1px solid #f1f5f9}
.high{color:#dc2626;font-weight:700}
.trace{width:100%;border-collapse:collapse;font-size:.85rem}
.trace th{text-align:left;color:#374151;border-bottom:1px solid #e5e7eb;padding:6px 8px}
.trace td{padding:6px 8px;border-bottom:1px solid #f1f5f9}
.bul{display:inline-flex;width:22px;height:22px;border-radius:50%;background:#16a34a;color:#fff;align-items:center;justify-content:center;font-size:.75rem;font-weight:700}
.sdot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:6px}
.sdot.ok{background:#16a34a}.sdot.bad{background:#dc2626}
[data-testid="stMain"] div[data-testid="stButton"] button{justify-content:flex-start !important;text-align:left !important}
[data-testid="stMain"] div[data-testid="stButton"] button *{text-align:left !important;justify-content:flex-start !important;width:100%}
</style>
""",
    unsafe_allow_html=True,
)

ss = st.session_state
ss.setdefault("results", {})  # test_id -> run
ss.setdefault("selected", None)
ss.setdefault("page", 0)

try:
    emails = requests.get(f"{API}/emails", timeout=10).json()
except requests.RequestException as error:
    st.error(f"Backend not reachable at {API}: {error}")
    st.stop()
by_id = {e["id"]: e for e in emails}
ss.selected = ss.selected if ss.selected in by_id else "email-003"

PRIORITY_ICON = {"Critical": "🚨", "High": "🔴", "Normal": "🟡", "Low": "🟢"}
CATEGORY_ICON = {"Logistics": "🚚", "Finance": "💶", "Customer Service": "🎧", "None": "➖"}
ACTION_ICON = {
    "create_ticket": "🎫", "update_existing_case": "📝", "prepare_response": "💬",
    "request_clarification": "❓", "request_identity_verification": "🪪", "request_human_review": "🧑‍💼",
    "forward_compliment": "🌟", "quarantine_spam": "🛡️", "defer_or_escalate": "⏫",
}
OUTBOUND = {"prepare_response", "request_clarification", "request_identity_verification", "forward_compliment"}


def action_of(run):
    return ((run or {}).get("decision") or {}).get("action")


def folder_of(email_id):
    run = ss.results.get(email_id)
    return "Spam" if action_of(run) == "quarantine_spam" else "Inbox"


def label_of(text):
    return str(text).replace("_", " ").capitalize()


def fmt_dt(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).strftime("%b %d, %H:%M")
    except ValueError:
        return "no date"


if "folder" not in ss:
    ss.folder = "Inbox"
counts = {
    "Inbox": sum(1 for e in emails if folder_of(e["id"]) == "Inbox"),
    "Spam": sum(1 for e in emails if folder_of(e["id"]) == "Spam"),
    "Outbox": sum(1 for r in ss.results.values() if action_of(r) in OUTBOUND),
}
ICONS = {"Inbox": "📥", "Spam": "🚫", "Outbox": "📤"}

with st.sidebar:
    st.markdown("### ✉️ Email Ops")
    ss.folder = st.radio("Mailbox", list(counts), index=list(counts).index(ss.folder),
                         format_func=lambda f: f"{ICONS[f]}  {f} ({counts[f]})", label_visibility="collapsed")
    reset = st.checkbox("Reset run state first", value=False)
    use_gate = st.checkbox("Decision gate first", value=False,
                           help="Cheap decision model (AI_DECISION_MODEL) routes clear spam/compliments past the full agent flow")
    st.markdown("---\n**LEGEND**\n\n🟢 Implemented\n\n🟣 Proposed")
    st.markdown("---\n**DATA**\n\nSynthetic test data")

h1, h2 = st.columns([5, 1])
h1.markdown(
    '<h2 style="margin:0">AI Email Operations Center <span class="badge b-green">Prototype</span>'
    '<span class="badge b-blue">Azure AI Foundry</span> <span class="badge b-green">Multi-agent</span></h2>',
    unsafe_allow_html=True,
)
h2.markdown(f"**{date.today():%b %d, %Y}**")

runs = list(ss.results.values())
processed = [r for r in runs if r.get("status") == "completed"]
review = [r for r in processed if (r.get("decision") or {}).get("human_review_required")
          or r.get("decision_source") == "backend_fallback"]
tickets = [r for r in processed if (r.get("action") or {}).get("action") == "create_ticket"
           and r["action"].get("status") == "executed"]
for col, (icon, color, num, label, sub) in zip(
    st.columns(4),
    [("✉", "#0d9488", len(emails), "Emails", "Total in inbox"),
     ("✔", "#2563eb", len(processed), "Processed", "This session"),
     ("!", "#f59e0b", len(review), "Needs review", "Requires attention"),
     ("🎫", "#6d28d9", len(tickets), "Tickets", "Created this session")],
):
    col.markdown(
        f'<div class="card"><div class="icon" style="background:{color}">{icon}</div><div>'
        f'<div class="lbl">{label}</div><div class="num">{num}</div><div class="lbl">{sub}</div></div></div>',
        unsafe_allow_html=True,
    )

inbox, detail, decision_col = st.columns([1.1, 1.8, 1.1])

with inbox:
    with st.container(border=True):
        if ss.folder == "Outbox":
            shown = [by_id[i] for i, r in ss.results.items() if action_of(r) in OUTBOUND]
        else:
            shown = [e for e in emails if folder_of(e["id"]) == ss.folder]
        st.markdown(f"**{ICONS[ss.folder]} {ss.folder} ({len(shown)})**")
        pending = [e for e in shown if e["id"] not in ss.results]
        if ss.folder == "Inbox" and st.button(f"▶ Process all ({len(pending)})", disabled=not pending,
                                              key="process-all", width="stretch"):
            bar = st.progress(0.0, text="Starting …")
            failures = []
            for n, e in enumerate(pending, 1):
                bar.progress((n - 1) / len(pending), text=f"Processing {n}/{len(pending)}: {e['subject'][:40]}")
                try:
                    resp = requests.post(f"{API}/process/{e['id']}",
                                         params={"llm": "foundry", "reset": False, "mode": MODE, "gate": use_gate}, timeout=600)
                except requests.RequestException as error:
                    failures.append(f"{e['id']}: {error}")
                    continue
                if resp.status_code == 200:
                    ss.results[e["id"]] = resp.json()
                else:
                    failures.append(f"{e['id']}: {resp.status_code}")
            ss.process_all_failures = failures
            st.rerun()
        if ss.get("process_all_failures"):
            st.warning("Not processed: " + "; ".join(ss.process_all_failures))
        if not shown:
            st.caption("No messages.")
        with st.container(height=INBOX_HEIGHT, border=False):
            for e in shown:
                sender = e["from"].split("<")[0].strip().strip('"') or e["from"]
                unread = e["id"] not in ss.results
                if ss.folder == "Spam":
                    icon = "🚫"
                elif ss.folder == "Outbox":
                    icon = ACTION_ICON.get(action_of(ss.results[e["id"]]), "📤")
                else:
                    icon = "✉️" if unread else "📧"
                first = f"**{sender}**" if unread else sender
                second = f"**{e['subject']}**" if unread else e["subject"]
                if ss.folder == "Outbox":
                    second += f" · {label_of(action_of(ss.results[e['id']]))}"
                if st.button(f"{icon} {first} · {fmt_dt(e.get('received_at'))}\n\n{second}",
                             key=f"pick-{e['id']}", width="stretch",
                             type="primary" if e["id"] == ss.selected else "secondary"):
                    ss.selected = e["id"]
                    st.rerun()

email = by_id[ss.selected]
run = ss.results.get(ss.selected)

with detail:
    with st.container(border=True):
        t1, t2 = st.columns([3, 1])
        t1.markdown(f"### {email['subject']}")
        go = t2.button("▶ Process email", type="primary", width="stretch")
        st.markdown(f"👤 **{email['from']}**  \n🕒 {fmt_dt(email.get('received_at'))}  ·  🆔 `{email['id']}`")
        st.markdown("---")
        st.write(email["body"])
        if go:
            with st.spinner("Running classification → customer context → supervisor …"):
                response = requests.post(f"{API}/process/{ss.selected}",
                                         params={"llm": "foundry", "reset": reset, "mode": MODE, "gate": use_gate}, timeout=600)
            if response.status_code != 200:
                st.error(f"{response.status_code}: {response.json().get('detail')}")
            else:
                run = response.json()
                ss.results[ss.selected] = run
                st.rerun()

        st.markdown("---\n**Processing workflow**")
        outputs = {o["agent_name"]: o for o in (run or {}).get("agent_outputs", [])}
        tool_calls = (run or {}).get("tool_calls", [])
        action = (run or {}).get("action")
        failed = bool(run) and run.get("status") != "completed"
        steps = []
        for key, name, note in AGENTS:
            if key in outputs:
                extra = f" · {len(tool_calls)} calls" if key == "customer_context_agent" else ""
                steps.append((name, "s-ok", "p-ok", f"Succeeded{extra}", outputs[key]))
            else:
                steps.append((name, "s-fail" if failed else "s-idle", "p-fail" if failed else "p-idle",
                              "Failed" if failed else "Pending", None))
        if action:
            cls = ("s-ok", "p-ok") if action.get("status") == "executed" else ("s-prop", "p-prop")
            steps.append(("Executor", cls[0], cls[1],
                          f"{ACTION_ICON.get(action['action'], '')} {label_of(action['action'])} · {action['status']}", action))
        else:
            steps.append(("Executor", "s-idle", "p-idle", "Pending", None))
        for col, (idx, (name, dot, pill, text, _)) in zip(st.columns(len(steps)), enumerate(steps, 1)):
            col.markdown(
                f'<div class="step"><div class="dot {dot}">{idx}</div><b>{name}</b><br>'
                f'<span class="pill {pill}">{text}</span></div>',
                unsafe_allow_html=True,
            )
        if run:
            for key, name, _ in AGENTS:
                if key in outputs:
                    o = outputs[key]
                    with st.expander(f"{name}: tokens {o['input_tokens']}/{o['output_tokens']}, "
                                     f"{round(o['latency_ms'] or 0)} ms"):
                        st.json(o["output"])

with decision_col:
    with st.container(border=True):
        st.markdown("**Decision**")
        decision = (run or {}).get("decision")
        if not run:
            st.caption("Process the email to see the decision.")
        elif not decision:
            st.error(f"No decision (run status: {run['status']}).")
        else:
            if run.get("decision_source") == "backend_fallback":
                st.warning(f"Backend fallback ({run.get('fallback_reason')}): routed by the backend, not an agent decision.")
            if run.get("decision_source") == "decision_gate":
                st.info("Decision gate fast path: the full agent flow was skipped.")
            prio = decision["priority"]
            dept = decision["department"]
            act = decision["action"]
            rows = [
                (f"{CATEGORY_ICON.get(dept, '')} Category", dept),
                (f"{PRIORITY_ICON.get(prio, '')} Priority",
                 f'<span class="{"high" if prio in ("High", "Critical") else ""}">{prio}</span>'),
                (f"{ACTION_ICON.get(act, '')} Action", label_of(act)),
                ("🧑‍💼 Human review", "Required" if decision.get("human_review_required") else "No"),
            ]
            st.markdown("".join(f'<div class="kv"><span>{k}</span><b>{v}</b></div>' for k, v in rows),
                        unsafe_allow_html=True)
            st.caption(decision["decision_reason"])
            st.markdown("**Sources**")
            st.markdown(" ".join(f"`{s}`" for s in decision.get("sources", [])) or "_none_")
            if action:
                st.markdown(f'**Action result:** {ACTION_ICON.get(act, "")} `{action["action"]}` · {action["status"]}')
            else:
                st.markdown("**Action result:** none executed")
            st.markdown("**Customer email:** No customer email sent")
            st.markdown("**Run metrics**")
            cost = run.get("estimated_cost")
            st.caption(f"Tokens in/out: {run['input_tokens']}/{run['output_tokens']} · "
                       f"{round(run['latency_ms'] or 0)} ms · cost: {cost if cost is not None else 'unavailable'} · "
                       f"prompt {run['prompt_version']}")
            evaluation = requests.get(f"{API}/runs/{run['run_id']}/evaluation", params={"mode": MODE}, timeout=10)
            with st.expander("Evaluation (expected outcome)"):
                st.json(evaluation.json() if evaluation.ok else {"error": evaluation.text})

with st.container(border=True):
    st.markdown("**Trace** (agent steps and tool calls) &nbsp; <span style='float:right;color:#6b7280'>All times in ms</span>",
                unsafe_allow_html=True)
    rows = []
    if run:
        for o in run.get("agent_outputs", []):
            rows.append((o["agent_name"], "Agent call", "Succeeded", round(o["latency_ms"] or 0),
                         f"tokens {o['input_tokens']}/{o['output_tokens']}"))
        for c in run.get("tool_calls", []):
            status = str((c["result"] or {}).get("status", "")).capitalize() or "Succeeded"
            rows.append((c["tool_name"], "Tool call", status, round(c["duration_ms"] or 0),
                         f"{c['arguments']} · attempts {c['attempts']}"))
        if action:
            rows.append((action["action"], "Action", action["status"].capitalize(), 0,
                         f"key {action.get('idempotency_key', '')}"))
    if rows:
        body = "".join(
            f'<tr><td><span class="bul">{i}</span></td><td>{html.escape(name)}</td><td>{kind}</td>'
            f'<td><span class="sdot {"ok" if status in ("Succeeded", "Found", "Executed", "Proposed") else "bad"}"></span>'
            f'{status}</td><td>{ms}</td><td>{html.escape(str(details))}</td></tr>'
            for i, (name, kind, status, ms, details) in enumerate(rows, 1)
        )
        st.markdown(
            '<table class="trace"><tr><th>Step</th><th>Tool / Action</th><th>Type</th><th>Status</th>'
            f'<th>Duration (ms)</th><th>Details</th></tr>{body}</table>',
            unsafe_allow_html=True,
        )
    else:
        st.caption("No trace yet.")

st.caption("Legend: 🟢 Implemented · 🟣 Proposed — Data: synthetic test data")
