"""Multi-agent dashboard: inbox, email, 4-step agent workflow, decision and trace (layout follows docs/dasboard.png)."""
import os
from datetime import date

import requests
import streamlit as st

API = os.getenv("BACKEND_URL", "http://127.0.0.1:8000")
MODE = "multi"
PAGE_SIZE = 6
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

with st.sidebar:
    st.markdown("### ✉️ Email Ops")
    st.markdown("**Mode:** Multi-agent")
    llm = st.radio("Model", ["foundry", "simulated"], help="Simulated runs are scripted for single-agent mode only.")
    reset = st.checkbox("Reset run state first", value=False)
    st.markdown("---\n**LEGEND**\n\n🟢 Implemented\n\n🔵 Simulated\n\n🟣 Proposed")
    st.markdown("---\n**DATA**\n\nSynthetic test data")
    st.markdown("---\n**INTEGRATIONS (MOCK)**\n\n☁️ Simulated CRM\n\n🎫 Local mock ticket")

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
     ("🎫", "#6d28d9", len(tickets), "Mock tickets", "Created this session")],
):
    col.markdown(
        f'<div class="card"><div class="icon" style="background:{color}">{icon}</div><div>'
        f'<div class="lbl">{label}</div><div class="num">{num}</div><div class="lbl">{sub}</div></div></div>',
        unsafe_allow_html=True,
    )

inbox, detail, decision_col = st.columns([1.1, 1.8, 1.1])

with inbox:
    with st.container(border=True):
        st.markdown(f"**Inbox ({len(emails)})**")
        pages = (len(emails) - 1) // PAGE_SIZE + 1
        start = ss.page * PAGE_SIZE
        for e in emails[start:start + PAGE_SIZE]:
            mark = "✅ " if e["id"] in ss.results else ""
            label = f"{mark}{e['subject']}\n{e['from']}"
            if st.button(label, key=f"pick-{e['id']}", width="stretch",
                         type="primary" if e["id"] == ss.selected else "secondary"):
                ss.selected = e["id"]
                st.rerun()
        p1, p2, p3 = st.columns([1, 2, 1])
        if p1.button("◀", disabled=ss.page == 0):
            ss.page -= 1
            st.rerun()
        p2.caption(f"{start + 1}–{min(start + PAGE_SIZE, len(emails))} of {len(emails)}")
        if p3.button("▶", disabled=ss.page >= pages - 1):
            ss.page += 1
            st.rerun()

email = by_id[ss.selected]
run = ss.results.get(ss.selected)

with detail:
    with st.container(border=True):
        t1, t2 = st.columns([3, 1])
        t1.markdown(f"### {email['subject']}")
        go = t2.button("▶ Process email", type="primary", width="stretch")
        st.markdown(f"👤 **{email['from']}**  \n🆔 `{email['id']}`")
        st.markdown("---")
        st.write(email["body"])
        if go:
            with st.spinner("Running classification → customer context → supervisor …"):
                response = requests.post(f"{API}/process/{ss.selected}",
                                         params={"llm": llm, "reset": reset, "mode": MODE}, timeout=600)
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
            cls = ("s-sim", "p-sim") if action.get("label") == "simulated" else ("s-prop", "p-prop")
            steps.append(("Executor", cls[0], cls[1], f"{action['label'].capitalize()}: {action['action']}", action))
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
            if run.get("llm_kind") == "simulated":
                st.warning("SIMULATED run: not a Foundry response.")
            prio = decision["priority"]
            rows = [
                ("Department", decision["department"]),
                ("Priority", f'<span class="{"high" if str(prio).lower() == "high" else ""}">{prio}</span>'),
                ("Action", decision["action"]),
                ("Human review", "Required" if decision.get("human_review_required") else "No"),
            ]
            st.markdown("".join(f'<div class="kv"><span>{k}</span><b>{v}</b></div>' for k, v in rows),
                        unsafe_allow_html=True)
            st.caption(decision["decision_reason"])
            st.markdown("**Sources**")
            st.markdown(" ".join(f"`{s}`" for s in decision.get("sources", [])) or "_none_")
            if action:
                st.markdown(f'**Mock action:** `{action["action"]}` · {action["status"]} · {action["label"]}')
            else:
                st.markdown("**Mock action:** none executed")
            st.markdown(f'**Customer email:** No customer email sent')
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
            rows.append({"Step": len(rows) + 1, "Tool / Action": o["agent_name"], "Type": "Agent call",
                         "Status": "Succeeded", "Duration (ms)": round(o["latency_ms"] or 0),
                         "Details": f"tokens {o['input_tokens']}/{o['output_tokens']}"})
        for c in run.get("tool_calls", []):
            result = c["result"] or {}
            rows.append({"Step": len(rows) + 1, "Tool / Action": c["tool_name"], "Type": "Tool call",
                         "Status": str(result.get("status", "")).capitalize() or "Succeeded",
                         "Duration (ms)": round(c["duration_ms"] or 0),
                         "Details": f"{c['arguments']} · attempts {c['attempts']}"})
        if action:
            rows.append({"Step": len(rows) + 1, "Tool / Action": action["action"], "Type": action["label"].capitalize(),
                         "Status": action["status"].capitalize(), "Duration (ms)": 0,
                         "Details": f"key {action.get('idempotency_key', '')}"})
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch")
    else:
        st.caption("No trace yet.")

st.caption("Legend: 🟢 Implemented · 🔵 Simulated · 🟣 Proposed — Data: synthetic test data — "
           "Integrations (mock): Simulated CRM, Local mock ticket")
