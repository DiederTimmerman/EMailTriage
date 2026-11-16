"""Operations dashboard: KPIs -> queue -> decision workspace -> audit trail. Agent internals sit behind diagnostics."""
import html
import os
from datetime import date, datetime

import pandas as pd
import requests
import streamlit as st

API = os.getenv("BACKEND_URL", "http://127.0.0.1:8000")
QUEUE_HEIGHT = 560
HIGH_CONFIDENCE = 0.90
DEPARTMENTS = ["Logistics", "Finance", "Customer Service", "Repairs", "Sales", "HR", "IT"]

# key -> (menu label, mailbox name in the backend)
MENU = {
    "inbox": ("📥 Inbox", "inbox"),
    "human_review": ("🧑‍💼 Human review", "human_review"),
    "follow_up": ("❓ Follow-up", "follow_up"),
    "spam": ("🛡️ Spam", "spam"),
    "irrelevant": ("➖ Irrelevant", "irrelevant"),
    "logistics": ("🚚 Logistics", "logistics"),
    "finance": ("💶 Finance", "finance"),
    "customer_service": ("🎧 Customer Service", "customer_service"),
    "repairs": ("🛠️ Repairs", "repairs"),
    "sales": ("💼 Sales", "sales"),
    "hr": ("👥 HR", "hr"),
    "it": ("💻 IT", "it"),
    "outbox": ("📤 Outbox", "outbox"),
}
RISK = {"high": ("🔴", "High risk"), "medium": ("🟡", "Medium risk"), "low": ("🟢", "Low risk")}
PRIORITY_ICON = {"Critical": "🚨", "High": "🔴", "Normal": "🟡", "Low": "🟢"}
CATEGORY_ICON = {"Logistics": "🚚", "Finance": "💶", "Customer Service": "🎧", "Repairs": "🛠️", "Sales": "💼",
                 "HR": "👥", "IT": "💻", "None": "➖"}
ACTION_LABEL = {
    "create_ticket": "Create a ticket", "update_existing_case": "Update the existing case",
    "prepare_response": "Prepare a response", "request_clarification": "Ask the customer for details",
    "request_identity_verification": "Ask the customer to verify identity", "request_human_review": "Send to a human",
    "forward_compliment": "Forward the compliment", "quarantine_spam": "Quarantine as spam",
    "defer_or_escalate": "Escalate",
}
REASON_LABEL = {
    "missing_information": "Missing information", "low_confidence": "Low confidence classification",
    "identity_or_authorization_failure": "Identity not verified",
    "human_review_required": "Flagged for review", "conflicting_information": "Conflicting information",
    "backend_fallback": "No usable AI decision",
}
ORDER_TOOLS, INVOICE_TOOLS, CASE_TOOLS = {"get_order", "search_orders"}, {"get_invoice", "find_invoice_by_purchase_order"}, \
    {"get_case", "list_customer_cases"}

st.set_page_config(page_title="AI Email Operations Center", layout="wide")
st.markdown(
    """
<style>
section[data-testid="stSidebar"] {background:#0b1f4d;}
section[data-testid="stSidebar"] * {color:#e6ecff !important;}
.badge{display:inline-block;padding:2px 10px;border-radius:6px;border:1px solid;font-size:.8rem;margin-left:8px}
.b-green{color:#0f766e;border-color:#0f766e}.b-blue{color:#1d4ed8;border-color:#1d4ed8}
.kpi{border:1px solid #e5e7eb;border-radius:10px;padding:12px 16px;background:#fff;border-top:4px solid var(--c)}
.kpi .lbl{color:#6b7280;font-size:.8rem;text-transform:uppercase;letter-spacing:.03em}
.kpi .num{font-size:1.9rem;font-weight:700;line-height:1.1;color:#111827}.kpi .sub{color:#6b7280;font-size:.8rem}
.tile{border:1px solid #e5e7eb;border-radius:8px;padding:8px 12px;background:#f9fafb}
.tile .lbl{color:#6b7280;font-size:.72rem;text-transform:uppercase}.tile .val{font-weight:700;font-size:1.05rem}
.conf{display:inline-block;padding:2px 10px;border-radius:999px;font-weight:700;font-size:.9rem;color:#fff}
.c-green{background:#16a34a}.c-yellow{background:#d97706}.c-red{background:#dc2626}
.tl{border-left:3px solid #e5e7eb;margin-left:10px;padding-left:14px}
.tl .st{position:relative;padding:3px 0 9px 0;font-size:.9rem}
.tl .st:before{content:"";position:absolute;left:-23px;top:7px;width:11px;height:11px;border-radius:50%;background:var(--c)}
.tl .ok{--c:#16a34a}.tl .warn{--c:#d97706}.tl .bad{--c:#dc2626}.tl .muted{--c:#9ca3af}
.ev{padding:4px 0;border-bottom:1px solid #f1f5f9;font-size:.9rem}.ev span{color:#6b7280}
.bar{display:flex;align-items:center;gap:8px;margin:4px 0;font-size:.85rem}
.bar .name{width:210px;color:#374151}.bar .fill{height:18px;border-radius:4px;background:var(--c)}
.bar .n{font-weight:700;color:#111827}
.kv{display:flex;justify-content:space-between;padding:6px 0;border-bottom:1px solid #f1f5f9}
.trace{width:100%;border-collapse:collapse;font-size:.85rem}
.trace th{text-align:left;color:#374151;border-bottom:1px solid #e5e7eb;padding:6px 8px}
.trace td{padding:6px 8px;border-bottom:1px solid #f1f5f9}
.sdot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:6px}
.sdot.ok{background:#16a34a}.sdot.bad{background:#dc2626}
[data-testid="stMain"] div[data-testid="stButton"] button{justify-content:flex-start !important;text-align:left !important}
[data-testid="stMain"] div[data-testid="stButton"] button *{text-align:left !important;justify-content:flex-start !important;width:100%}
</style>
""",
    unsafe_allow_html=True,
)

ss = st.session_state
ss.setdefault("results", {})  # test_id -> run processed in this session
ss.setdefault("selected", None)
ss.setdefault("folder", "inbox")
ss.setdefault("notice", None)


def api(method: str, path: str, **kwargs):
    try:
        return requests.request(method, f"{API}{path}", timeout=kwargs.pop("timeout", 30), **kwargs)
    except requests.RequestException as error:
        st.error(f"Backend not reachable at {API}: {error}")
        st.stop()


def label_of(text):
    return str(text).replace("_", " ").capitalize()


def fmt_dt(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).strftime("%b %d, %H:%M")
    except ValueError:
        return "no date"


def bars(rows, color, width_px=260):
    top = max([n for _, n in rows] + [1])
    return "".join(
        f'<div class="bar" style="--c:{color}"><span class="name">{html.escape(str(name))}</span>'
        f'<span class="fill" style="width:{max(2, int(width_px * n / top))}px"></span><span class="n">{n}</span></div>'
        for name, n in rows
    )


emails = api("GET", "/emails", timeout=10).json()
by_id = {e["id"]: e for e in emails}
ss.selected = ss.selected if ss.selected in by_id else emails[0]["id"]
queue = {q["message_id"]: q for q in api("GET", "/queue", timeout=10).json()}
outbox_items = api("GET", "/outbox", timeout=10).json()
outbox_by_message = {}
for entry in outbox_items:
    outbox_by_message.setdefault(entry["message_id"], entry)
summary = api("GET", "/dashboard/summary", timeout=30).json()
kpis, risk_of = summary["kpis"], summary["risk"]
threshold = summary["confidence_threshold"]


def mailbox_of(email_row) -> str:
    entry = queue.get(email_row["message_id"])
    return entry["mailbox"] if entry else "inbox"


def members(folder: str) -> list[dict]:
    if folder == "outbox":
        return [e for e in emails if e["message_id"] in outbox_by_message]
    return [e for e in emails if mailbox_of(e) == MENU[folder][1]]


def run_for(test_id: str):
    if test_id in ss.results:
        return ss.results[test_id]
    entry = queue.get(by_id[test_id]["message_id"])
    if entry:
        response = api("GET", f"/runs/{entry['run_id']}", timeout=10)
        if response.ok:
            ss.results[test_id] = response.json()
            return ss.results[test_id]
    return None


def run_email(test_id: str, reset: bool):
    return api("POST", f"/process/{test_id}", params={"reset": reset}, timeout=600)


def confidence_badge(conf):
    if conf is None:
        return "—"
    css, text = ("c-green", "High") if conf >= HIGH_CONFIDENCE else \
        ("c-yellow", "Medium") if conf >= threshold else ("c-red", "Low")
    return f'<span class="conf {css}">{conf:.0%} {text}</span>'


def tool_status(run, names):
    """None when no such lookup ran, True when one found data, False when all lookups found nothing."""
    results = [(c["result"] or {}).get("status") for c in run.get("tool_calls", []) if c["tool_name"] in names]
    return None if not results else any(r == "found" for r in results)


def evidence(run, decision):
    sources = decision.get("sources", [])
    rows = []
    rows.append(("ok", "Email message", "the customer's message") if any(s.startswith("email:") for s in sources)
                else ("warn", "Email message", "not cited"))
    if any(s.startswith("customers.json") for s in sources):
        rows.append(("ok", "Customer record", decision.get("customer_id") or ""))
    else:
        rows.append(("warn", "Customer record", "sender not verified: no customer data used"))
    for names, label in ((ORDER_TOOLS, "Order record"), (INVOICE_TOOLS, "Invoice record"), (CASE_TOOLS, "Case history")):
        found = tool_status(run, names)
        if found is True:
            rows.append(("ok", label, "found"))
        elif found is False:
            rows.append(("bad", label, "looked up, nothing found"))
    if decision.get("applied_policy_rules"):
        rows.append(("ok", "Policy rules applied", ", ".join(decision["applied_policy_rules"])))
    return rows


def timeline(run, decision, entry):
    outputs = {o["agent_name"]: o["output"] for o in run.get("agent_outputs", [])}
    steps = [("ok", "Email received")]
    intent = (outputs.get("classification_agent") or {}).get("intent")
    if intent:
        steps.append(("ok", f"Request identified: {label_of(intent).lower()}"))
    steps.append(("ok", "Customer verified") if decision.get("customer_id")
                 else ("warn", "Sender could not be verified"))
    for names, found_text, miss_text in (
        (ORDER_TOOLS, "Order located", "Order not found"),
        (INVOICE_TOOLS, "Invoice located", "Invoice not found"),
        (CASE_TOOLS, "Case history checked", "No matching case found"),
    ):
        found = tool_status(run, names)
        if found is not None:
            steps.append(("ok", found_text) if found else ("warn", miss_text))
    gap = decision.get("gap_analysis") or {}
    if gap.get("gap_status") and gap["gap_status"] != "sufficient_information":
        missing = len(gap.get("missing_information", []))
        steps.append(("warn", f"Completeness checked: {missing} item(s) missing"))
    else:
        steps.append(("ok", "Completeness checked: enough information"))
    steps.append(("ok", f"Department and priority set: {decision['department']}, {decision['priority']}"))
    steps.append(("ok", f"Action selected: {ACTION_LABEL.get(decision['action'], label_of(decision['action']))}"))
    if entry:
        steps.append(("warn" if entry["mailbox"] == "human_review" else "ok",
                      f"{label_of(entry['mailbox'])} · {label_of(entry['state'])}"))
    return steps


counts = {key: len(members(key)) for key in MENU}

with st.sidebar:
    st.markdown("### ✉️ Email Ops")
    keys = list(MENU)
    ss.folder = st.radio("Mailbox", keys, index=keys.index(ss.folder),
                         format_func=lambda k: f"{MENU[k][0]} ({counts[k]})", label_visibility="collapsed")
    reset = st.checkbox("Reset run state first", value=False)
    st.markdown("---\n**DATA**\n\nSynthetic test data")

h1, h2 = st.columns([5, 1])
h1.markdown(
    '<h2 style="margin:0">AI Email Operations Center <span class="badge b-green">Prototype</span>'
    '<span class="badge b-blue">Azure AI Foundry</span></h2>',
    unsafe_allow_html=True,
)
h2.markdown(f"**{date.today():%b %d, %Y}**")

rc = summary["risk_counts"]
avg = kpis["avg_processing_seconds"]
automation = kpis["automation_rate"]
cards = [
    ("Inbox", kpis["inbox"], f"{kpis['inbox'] - kpis['processed']} not processed yet", "#0d9488"),
    ("Human review ⚠", kpis["human_review"], f"🔴 {rc['high']} · 🟡 {rc['medium']} · 🟢 {rc['low']}", "#dc2626"),
    ("Drafts awaiting approval", kpis["drafts_awaiting_approval"], "follow-up emails", "#6d28d9"),
    ("Avg processing time", f"{avg:.0f}s" if avg is not None else "—", "per email, all agents", "#2563eb"),
    ("Automation rate", f"{automation:.0%}" if automation is not None else "—", "routed without a human", "#16a34a"),
]
for col, (label, num, sub, color) in zip(st.columns(5), cards):
    col.markdown(f'<div class="kpi" style="--c:{color}"><div class="lbl">{label}</div>'
                 f'<div class="num">{num}</div><div class="sub">{sub}</div></div>', unsafe_allow_html=True)

if ss.notice:
    st.success(ss.notice)
    ss.notice = None

tab_work, tab_overview = st.tabs(["📬 Queue & decision workspace", "📊 Operations overview"])

with tab_overview:
    f_col, w_col, e_col = st.columns([1.2, 1.1, 1.3])
    with f_col:
        with st.container(border=True):
            st.markdown("**Automation funnel**")
            st.markdown(bars([(f["step"], f["count"]) for f in summary["funnel"]], "#2563eb", 200),
                        unsafe_allow_html=True)
    with w_col:
        with st.container(border=True):
            st.markdown("**Department workload**")
            frame = pd.DataFrame(
                {"Routed": [v["routed"] for v in summary["workload"].values()],
                 "Awaiting review": [v["awaiting_review"] for v in summary["workload"].values()]},
                index=list(summary["workload"]))
            st.bar_chart(frame, height=230, color=["#16a34a", "#d97706"])
    with e_col:
        with st.container(border=True):
            st.markdown("**Why emails are in human review**")
            st.markdown(bars([(x["label"], x["count"]) for x in summary["exceptions"]], "#d97706", 150)
                        or "_Nothing in review._", unsafe_allow_html=True)
            if summary["top_missing_information"]:
                st.markdown("**Most often missing**")
                st.markdown(bars([(x["item"], x["count"]) for x in summary["top_missing_information"]],
                                 "#6d28d9", 120), unsafe_allow_html=True)
    with st.container(border=True):
        st.markdown("**Human review by risk** — High: security, identity or urgent priority · "
                    "Medium: low confidence or missing information · Low: routine check")
        for col, tier in zip(st.columns(3), ("high", "medium", "low")):
            col.metric(f"{RISK[tier][0]} {RISK[tier][1]}", rc[tier])

with tab_work:
    queue_col, work_col = st.columns([1, 2.4])

    with queue_col:
        with st.container(border=True):
            shown = members(ss.folder)
            risk_filter = "All"
            if ss.folder == "human_review":
                st.markdown("**Human review queue**")
                risk_filter = st.segmented_control(
                    "Risk", ["All", "high", "medium", "low"], default="All", label_visibility="collapsed",
                    format_func=lambda k: "All" if k == "All" else f"{RISK[k][0]} {rc[k]}") or "All"
                if risk_filter != "All":
                    shown = [e for e in shown if risk_of.get(e["message_id"], {}).get("tier") == risk_filter]
            else:
                st.markdown(f"**{MENU[ss.folder][0]} ({len(shown)})**")
            pending = [e for e in members("inbox") if e["message_id"] not in queue]
            if ss.folder == "inbox" and st.button(f"▶ Process all ({len(pending)})", disabled=not pending,
                                                  key="process-all", width="stretch"):
                bar = st.progress(0.0, text="Starting …")
                failures = []
                for n, e in enumerate(pending, 1):
                    bar.progress((n - 1) / len(pending), text=f"Processing {n}/{len(pending)}: {e['subject'][:40]}")
                    resp = run_email(e["id"], False)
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
            with st.container(height=QUEUE_HEIGHT, border=False):
                for e in shown:
                    sender = e["from"].split("<")[0].strip().strip('"') or e["from"]
                    entry = queue.get(e["message_id"])
                    if entry is None:
                        icon, first, second = "✉️", f"**{sender}**", f"**{e['subject']}**"
                    else:
                        risk = risk_of.get(e["message_id"])
                        icon = RISK[risk["tier"]][0] if risk else "📧"
                        first, second = sender, e["subject"]
                        if ss.folder != "inbox":
                            second += f" · {label_of(entry['state'])}"
                    if st.button(f"{icon} {first} · {fmt_dt(e.get('received_at'))}\n\n{second}",
                                 key=f"pick-{e['id']}", width="stretch",
                                 type="primary" if e["id"] == ss.selected else "secondary"):
                        ss.selected = e["id"]
                        st.rerun()

    email = by_id[ss.selected]
    run = run_for(ss.selected)
    entry = queue.get(email["message_id"])
    decision = (run or {}).get("decision")

    with work_col:
        with st.container(border=True):
            t1, t2 = st.columns([3, 1])
            t1.markdown(f"### {email['subject']}")
            go = t2.button("▶ Process email", type="primary", width="stretch")
            st.caption(f"👤 {email['from']} · 🕒 {fmt_dt(email.get('received_at'))} · 🆔 {email['id']}")
            if go:
                with st.spinner("Identifying the request and checking customer records …"):
                    response = run_email(ss.selected, reset)
                if response.status_code != 200:
                    st.error(f"{response.status_code}: {response.json().get('detail')}")
                else:
                    ss.results[ss.selected] = response.json()
                    st.rerun()

        left, right = st.columns([1, 1.25])
        with left:
            with st.container(border=True):
                st.markdown("**Original email**")
                with st.container(height=230, border=False):
                    st.write(email["body"])
            with st.container(border=True):
                st.markdown("**What happened**")
                if decision:
                    st.markdown('<div class="tl">' + "".join(
                        f'<div class="st {cls}">{html.escape(text)}</div>' for cls, text in timeline(run, decision, entry)
                    ) + "</div>", unsafe_allow_html=True)
                else:
                    st.caption("Process the email to see the steps.")

        with right:
            if not run:
                st.info("Process the email to see the AI summary and decision.")
            elif not decision:
                st.error(f"No decision (run status: {run['status']}).")
            else:
                if run.get("decision_source") == "backend_fallback":
                    st.warning(f"No usable AI decision ({run.get('fallback_reason')}): the backend routed this to a human.")
                with st.container(border=True):
                    st.markdown("**AI summary**")
                    st.write(decision["decision_reason"])
                    for fact in decision.get("verified_facts", [])[:4]:
                        st.markdown(f"- {fact}")
                    st.markdown(f"**Recommended action:** {ACTION_LABEL.get(decision['action'], label_of(decision['action']))}")
                with st.container(border=True):
                    st.markdown("**Decision**")
                    prio = decision["priority"]
                    review_needed = bool(entry and entry["mailbox"] == "human_review")
                    tiles = [
                        ("Department", f"{CATEGORY_ICON.get(decision['department'], '')} {decision['department']}"),
                        ("Priority", f"{PRIORITY_ICON.get(prio, '')} {prio}"),
                        ("Confidence", confidence_badge(decision.get("confidence"))),
                        ("Review needed", "⚠ Yes" if review_needed else "✓ No"),
                    ]
                    for col, (label, value) in zip(st.columns(4), tiles):
                        col.markdown(f'<div class="tile"><div class="lbl">{label}</div><div class="val">{value}</div></div>',
                                     unsafe_allow_html=True)
                    st.caption(f"🟢 ≥{HIGH_CONFIDENCE:.0%} high · 🟡 {threshold:.0%}–{HIGH_CONFIDENCE:.0%} medium · "
                               f"🔴 <{threshold:.0%} a human must review")
                    if review_needed:
                        why = ", ".join(REASON_LABEL.get(r, label_of(r)) for r in entry.get("reasons", []))
                        risk = risk_of.get(email["message_id"])
                        st.markdown(f"**Why review:** {why or 'not specified'}")
                        if risk:
                            st.markdown(f"**Risk:** {RISK[risk['tier']][0]} {RISK[risk['tier']][1]} — {risk['why']}")
                with st.container(border=True):
                    st.markdown("**Evidence used**")
                    st.markdown("".join(
                        f'<div class="ev">{"✅" if s == "ok" else "⚠️" if s == "warn" else "❌"} <b>{html.escape(label)}</b> '
                        f'<span>{html.escape(str(detail))}</span></div>' for s, label, detail in evidence(run, decision)
                    ), unsafe_allow_html=True)

        if entry and entry["mailbox"] == "human_review":
            with st.container(border=True):
                st.markdown("### 🧑‍💼 Human review actions")
                detail_resp = api("GET", f"/queue/{entry['message_id']}")
                info = detail_resp.json() if detail_resp.ok else {}
                ctx = info.get("review_context") or {}
                dec = info.get("decision") or {}
                identity = ctx.get("identity") or {}
                customer = ctx.get("customer")
                gap = dec.get("gap_analysis") or {}
                ids = {"Customer ID": identity.get("customer_id") or dec.get("customer_id"),
                       "Case ID": dec.get("case_id"), "Order ID": dec.get("order_id"),
                       "Proposed department": entry.get("proposed_department")}
                st.markdown("".join(f'<div class="kv"><span>{k}</span><b>{v or "—"}</b></div>' for k, v in ids.items()),
                            unsafe_allow_html=True)
                if gap.get("missing_information"):
                    st.markdown("**Missing information:** " + ", ".join(gap["missing_information"]))
                if customer:
                    st.markdown(f"**Customer:** {customer.get('name', '')} · {customer.get('email', '')} · "
                                f"{customer.get('phone', 'no phone')}")
                else:
                    st.caption("Sender identity is not verified: no customer data shown.")
                if ctx.get("order"):
                    with st.expander("Order history"):
                        st.json(ctx["order"])
                if ctx.get("cases"):
                    with st.expander(f"Case history ({len(ctx['cases'])})"):
                        st.json(ctx["cases"])

                key = entry["message_id"]
                c1, c2 = st.columns(2)
                if c1.button("✅ Approve proposed department", key=f"approve-{key}", width="stretch"):
                    r = api("POST", f"/review/{key}/approve")
                    if r.ok:
                        ss.notice = "Routed to the proposed department."
                        st.rerun()
                    st.error(r.json().get("detail"))
                if c2.button("🚫 Reject (not relevant)", key=f"reject-{key}", width="stretch"):
                    r = api("POST", f"/review/{key}/reject")
                    if r.ok:
                        ss.notice = "Rejected and moved to Irrelevant."
                        st.rerun()
                    st.error(r.json().get("detail"))
                department = st.selectbox("Reclassify to", DEPARTMENTS, key=f"dept-{key}")
                if st.button("🔀 Reclassify", key=f"reclassify-{key}"):
                    r = api("POST", f"/review/{key}/reclassify", json={"department": department})
                    if r.ok:
                        ss.notice = f"Reclassified to {department}."
                        st.rerun()
                    st.error(r.json().get("detail"))
                suggestion = info.get("suggested_follow_up") or {}
                st.markdown("**Request information** (sent only after approval in the Outbox)")
                subject = st.text_input("Subject", suggestion.get("subject", ""), key=f"fsub-{key}")
                body = st.text_area("Body", suggestion.get("body", ""), height=200, key=f"fbody-{key}")
                if st.button("❓ Request information", key=f"reqinfo-{key}"):
                    r = api("POST", f"/review/{key}/request_information", json={"subject": subject, "body": body})
                    if r.ok:
                        ss.notice = "Follow-up draft saved to the Outbox for approval."
                        st.rerun()
                    st.error(r.json().get("detail"))

        draft = outbox_by_message.get(email["message_id"])
        if draft:
            with st.container(border=True):
                st.markdown(f"### 📤 Draft response · {label_of(draft['status'])}")
                st.caption(f"To {draft['to']} · reason: {draft.get('reason', '')}")
                editable = draft["status"] == "draft_awaiting_approval"
                key = draft["outbox_id"]
                d_subject = st.text_input("Subject", draft["subject"], key=f"osub-{key}", disabled=not editable)
                d_body = st.text_area("Body", draft["body"], height=220, key=f"obody-{key}", disabled=not editable)
                if draft["status"] == "sent":
                    st.info("Marked as sent (simulated): nothing left the system.")
                if editable:
                    b1, b2, b3 = st.columns(3)
                    if b1.button("💾 Save changes", key=f"osave-{key}", width="stretch"):
                        r = api("PUT", f"/outbox/{key}", json={"subject": d_subject, "body": d_body})
                        if r.ok:
                            ss.notice = "Draft saved."
                            st.rerun()
                        st.error(r.json().get("detail"))
                    if b2.button("📨 Approve and send (simulated)", key=f"osend-{key}", type="primary", width="stretch"):
                        api("PUT", f"/outbox/{key}", json={"subject": d_subject, "body": d_body})
                        r = api("POST", f"/outbox/{key}/approve")
                        if r.ok:
                            ss.notice = "Follow-up marked as sent (simulated). Awaiting customer response."
                            st.rerun()
                        st.error(r.json().get("detail"))
                    if b3.button("🗑️ Discard", key=f"odiscard-{key}", width="stretch"):
                        r = api("POST", f"/outbox/{key}/discard")
                        if r.ok:
                            ss.notice = "Draft discarded; the email is back in Human review."
                            st.rerun()
                        st.error(r.json().get("detail"))

        with st.expander("Show AI diagnostics ▼"):
            if not run:
                st.caption("No run yet.")
            else:
                action = run.get("action")
                st.caption(f"Tokens in/out: {run['input_tokens']}/{run['output_tokens']} · {round(run['latency_ms'] or 0)} ms · "
                           f"cost: {run.get('estimated_cost') if run.get('estimated_cost') is not None else 'unavailable'} · "
                           f"prompt {run['prompt_version']} · classification and customer context ran in parallel")
                for o in run.get("agent_outputs", []):
                    with st.expander(f"{o['agent_name']}: tokens {o['input_tokens']}/{o['output_tokens']}, "
                                     f"{round(o['latency_ms'] or 0)} ms"):
                        st.json(o["output"])
                rows = [(o["agent_name"], "Agent call", "Succeeded", round(o["latency_ms"] or 0),
                         f"tokens {o['input_tokens']}/{o['output_tokens']}") for o in run.get("agent_outputs", [])]
                for c in run.get("tool_calls", []):
                    status = str((c["result"] or {}).get("status", "")).capitalize() or "Succeeded"
                    rows.append((c["tool_name"], "Tool call", status, round(c["duration_ms"] or 0),
                                 f"{c['arguments']} · attempts {c['attempts']}"))
                if action:
                    rows.append((action["action"], "Action", action["status"].capitalize(), 0,
                                 f"key {action.get('idempotency_key', '')} · {action['status']}"))
                body_html = "".join(
                    f'<tr><td>{i}</td><td>{html.escape(name)}</td><td>{kind}</td>'
                    f'<td><span class="sdot {"ok" if status in ("Succeeded", "Found", "Executed", "Proposed") else "bad"}"></span>'
                    f'{status}</td><td>{ms}</td><td>{html.escape(str(details))}</td></tr>'
                    for i, (name, kind, status, ms, details) in enumerate(rows, 1))
                st.markdown('<table class="trace"><tr><th>#</th><th>Step</th><th>Type</th><th>Status</th>'
                            f'<th>ms</th><th>Details</th></tr>{body_html}</table>', unsafe_allow_html=True)
                evaluation = api("GET", f"/runs/{run['run_id']}/evaluation", timeout=10)
                with st.expander("Evaluation (expected outcome, test data only)"):
                    st.json(evaluation.json() if evaluation.ok else {"error": evaluation.text})

st.caption("Synthetic test data · actions are simulated; nothing is sent to customers.")
