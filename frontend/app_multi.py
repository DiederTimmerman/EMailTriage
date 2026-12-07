"""Operations dashboard: KPIs -> queue -> decision workspace -> audit trail. Agent internals sit behind diagnostics."""
import html
import os
import re
import time
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import requests
import streamlit as st

API = os.getenv("BACKEND_URL", "http://127.0.0.1:8000")
LOGO_PATH = Path(__file__).resolve().with_name("vieflogo.png")
QUEUE_HEIGHT = 560
HIGH_CONFIDENCE = 0.90
DEPARTMENTS = ["Logistics", "Finance", "Customer Service", "Repairs", "Sales", "HR", "IT"]

# key -> (menu label, mailbox name in the backend)
MENU = {
    "inbox": ("📥 Inbox", "inbox"),
    "human_review": ("🧑‍💼 Human review", "human_review"),
    "security_review": ("🔒 Security review", "security_review"),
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
    "harmful_or_abusive_intent_detected": "Potential harmful or abusive intent detected",
    "safety_evaluation_unavailable": "Safety screening unavailable",
    "security_risk_detected": "Backend security risk detected",
    "security_check_unavailable": "Backend security check unavailable",
}
SECURITY_REASONS = {"security_risk_detected", "security_check_unavailable"}
ORDER_TOOLS, INVOICE_TOOLS, CASE_TOOLS = {"get_order", "search_orders"}, {"get_invoice", "find_invoice_by_purchase_order"}, \
    {"get_case", "list_customer_cases"}

st.set_page_config(page_title="AI Email Operations Center", layout="wide")
st.markdown(
    """
<style>
:root {
  --app-panel-border: light-dark(rgba(32,33,36,.18), rgba(255,255,255,.4));
}
section[data-testid="stSidebar"] {background:light-dark(#111155, #001010);}
section[data-testid="stSidebar"] * {color:#f1f5f9 !important;}
section[data-testid="stSidebar"] [data-testid="stSidebarHeader"] {height:0;min-height:0;padding:0;margin:0}
section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {padding-top:0}
.stApp,
[data-testid="stAppViewContainer"],
[data-testid="stMain"] {background-color:light-dark(#faf9f8, #000)}
[class*="st-key-panel-"],
div[data-testid="stPopoverBody"] {
  background-color:light-dark(#fff, #262626);
  border-color:var(--app-panel-border);
  box-shadow:light-dark(0 1.6px 3.6px rgba(0,0,0,.13), none), light-dark(0 .3px .9px rgba(0,0,0,.11), none);
}
div[data-baseweb="popover"],
div[data-baseweb="popover"] > div,
div[data-testid="stPopoverBody"] {
  background-color:var(--secondary-background-color, light-dark(#fff, #262626)) !important;
  color:var(--text-color) !important;
}
div[data-testid="stPopoverBody"] * {color:var(--text-color)}
button[data-testid="stBaseButton-primary"] {background-color:#0078d4;border-color:#0078d4;color:#fff}
button[data-testid="stBaseButton-primary"]:hover {background-color:#106ebe;border-color:#106ebe;color:#fff}
.badge{display:inline-block;padding:2px 10px;border-radius:6px;font-size:.8rem;margin-left:8px}
.b-green{background:#dff6dd;color:#0e700e}.b-blue{background:#deecf9;color:#004578}
.kpi{border:1px solid var(--app-panel-border);border-radius:10px;padding:12px 16px;background:light-dark(#fff, #000);border-top:4px solid var(--c);box-shadow:light-dark(0 1.6px 3.6px rgba(0,0,0,.13), none)}
.kpi .lbl{color:var(--text-color);opacity:.75;font-size:.8rem;text-transform:uppercase;letter-spacing:.03em}
.kpi .num{font-size:1.9rem;font-weight:700;line-height:1.1;color:var(--text-color)}.kpi .sub{color:var(--text-color);opacity:.8;font-size:.8rem}
.tile{border:1px solid var(--app-panel-border);border-radius:8px;padding:8px 12px;background:light-dark(#fff, #262626)}
.tile .lbl{color:var(--text-color);opacity:.75;font-size:.72rem;text-transform:uppercase}.tile .val{color:var(--text-color);font-weight:700;font-size:1.05rem}
.conf{display:inline-block;padding:2px 10px;border-radius:999px;font-weight:700;font-size:.9rem}
.c-green{background:#dff6dd;color:#0e700e}.c-yellow{background:#fff4ce;color:#835b00}.c-red{background:#fde7e9;color:#a4262c}
.tl{border-left:3px solid var(--app-panel-border);margin-left:10px;padding-left:14px}
.tl .st{position:relative;padding:3px 0 9px 0;font-size:.9rem}
.tl .st:before{content:"";position:absolute;left:-23px;top:7px;width:11px;height:11px;border-radius:50%;background:var(--c)}
.tl .ok{--c:#16a34a}.tl .warn{--c:#d97706}.tl .bad{--c:#dc2626}.tl .muted{--c:#9ca3af}
.ev{padding:4px 0;border-bottom:1px solid var(--app-panel-border);font-size:.9rem}.ev span{color:var(--text-color);opacity:.8}
.bar{display:flex;align-items:center;gap:8px;margin:4px 0;font-size:.85rem}
.bar .name{width:210px;color:var(--text-color);opacity:.85}.bar .fill{height:18px;border-radius:4px;background:var(--c)}
.bar .n{font-weight:700;color:var(--text-color)}
.kv{display:flex;justify-content:space-between;padding:6px 0;border-bottom:1px solid var(--app-panel-border)}
.trace{width:100%;border-collapse:collapse;font-size:.85rem}
.trace th{text-align:left;color:var(--text-color);border-bottom:1px solid var(--app-panel-border);padding:6px 8px}
.trace td{padding:6px 8px;border-bottom:1px solid var(--app-panel-border)}
.sdot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:6px}
.sdot.ok{background:#16a34a}.sdot.bad{background:#dc2626}
[data-testid="stMain"] div[data-testid="stButton"] button{justify-content:flex-start !important;text-align:left !important}
[data-testid="stMain"] div[data-testid="stButton"] button *{text-align:left !important;justify-content:flex-start !important;width:100%}
</style>
""",
    unsafe_allow_html=True,
)

ss = st.session_state
# The popover renders in a portal outside the app, where light-dark() does not follow the theme.
_dark = getattr(getattr(st.context, "theme", None), "type", None) == "dark"
if _dark:
    st.markdown(
        """<style>
div[data-testid="stPopoverBody"], div[data-baseweb="popover"], div[data-baseweb="popover"] > div {
  background-color:#262626 !important;color:#f1f5f9 !important;color-scheme:dark;
}
div[data-testid="stPopoverBody"] *:not(.stDataFrame *) {color:#f1f5f9}
</style>""",
        unsafe_allow_html=True,
    )
FOLDER_COLOR = {"inbox": "#0078D4", "human_review": "#FFB900", "security_review": "#D13438", "outbox": "#5C2D91",
                "finance": "#0B6A0B", "customer_service": "#038387", "sales": "#4F6BED"}
st.markdown(
    "<style>" + "".join(
        f'section[data-testid="stSidebar"] [role="radiogroup"] > label:nth-of-type({i}) '
        f'{{border-left:4px solid {FOLDER_COLOR[key]};padding-left:8px;border-radius:2px}}'
        for i, key in enumerate(MENU, 1) if key in FOLDER_COLOR) + "</style>",
    unsafe_allow_html=True,
)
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


def _addr(a):
    if not a:
        return "—"
    return f"{a.get('street', '')}, {a.get('postal_code', '')} {a.get('city', '')}, {a.get('country', '')}"


def _money(amount, currency="EUR"):
    return f"{currency} {amount:,.2f}" if isinstance(amount, (int, float)) else "—"


def render_customer(c):
    st.markdown(
        f"**{c.get('company_name', '—')}**  \n"
        f"👤 {c.get('contact_name', '—')} · ✉️ {c.get('contact_email', '—')} · 📞 {c.get('phone', '—')}  \n"
        f"🆔 Customer {c.get('customer_id', '—')} · Account {c.get('account_number', '—')}  \n"
        f"🧾 Billing: {_addr(c.get('billing_address'))}  \n"
        f"📦 Shipping: {_addr(c.get('shipping_address'))}"
    )


def render_order(o):
    st.markdown(
        f"**Order {o.get('order_id', '—')}** · {o.get('status', '—')} · {o.get('priority', '—')} priority  \n"
        f"📅 Ordered {o.get('order_date') or '—'} · 🚚 {o.get('shipping_method') or '—'} · "
        f"expected {o.get('expected_delivery_date') or '—'} · delivered {o.get('actual_delivery_date') or 'not yet'}  \n"
        f"🧾 Invoice {o.get('invoice_id') or '—'} · PO {o.get('purchase_order_number') or '—'}  \n"
        f"📦 Ship to: {_addr(o.get('shipping_address'))}"
    )
    items = o.get("items") or []
    if items:
        cur = o.get("currency", "EUR")
        st.dataframe(
            pd.DataFrame([{
                "Product": i.get("product_name"), "SKU": i.get("sku"), "Qty": i.get("quantity"),
                "Unit price": _money(i.get("unit_price"), cur),
                "Line total": _money((i.get("quantity") or 0) * (i.get("unit_price") or 0), cur),
            } for i in items]),
            hide_index=True, use_container_width=True,
        )
    st.markdown(f"**Total: {_money(o.get('total_amount'), o.get('currency', 'EUR'))}**")


def render_case(case):
    st.markdown(
        f"**🎫 Ticket {case.get('case_id', '—')}** · {case.get('status', '—')} · "
        f"{label_of(case.get('issue_type', '—'))} · {case.get('owner_team', '—')}  \n"
        f"Order {case.get('order_id') or '—'}"
    )
    for h in case.get("contact_history") or []:
        st.markdown(f"- {h.get('date', '')} · {label_of(h.get('channel', ''))}: {h.get('summary', '')}")


def summary_for_display(value):
    summary = str(value or "").strip()
    summary = re.sub(
        r"(?i)context changed the provisional recommendation:\s*(?:yes|no)?\s*[.;,:—-]?\s*",
        "",
        summary,
    ).strip()
    return summary or "Decision summary unavailable."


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


def is_security_review_item(email_row) -> bool:
    entry = queue.get(email_row["message_id"])
    if not entry or entry.get("mailbox") == "spam":
        return False
    routing = entry.get("routing") or {}
    reasons = set(entry.get("reasons") or []) | set(routing.get("reasons") or [])
    signal = security_signal(entry)
    return (
        entry.get("mailbox") == "security_review"
        or routing.get("routing_path") == "security_review"
        or "security_risk_detected" in reasons
        or signal["active"]
    )


def security_signal(entry) -> dict:
    routing = (entry or {}).get("routing") or {}
    reasons = list(dict.fromkeys([
        *((entry or {}).get("reasons") or []),
        *(routing.get("reasons") or []),
    ]))
    status = routing.get("security_status") or (entry or {}).get("security_status")
    events = routing.get("security_events") or (entry or {}).get("security_events") or []
    active = "security_risk_detected" in reasons or status == "risk_detected" or bool(events)
    # The agent's own "unavailable" status is not a review reason (see README); only the backend reason is.
    unavailable = "security_check_unavailable" in reasons
    return {
        "active": active,
        "unavailable": unavailable and not active,
        "reasons": [reason for reason in reasons if reason in SECURITY_REASONS],
        "status": status,
        "events": events,
    }


def members(folder: str) -> list[dict]:
    if folder == "outbox":
        return [e for e in emails if e["message_id"] in outbox_by_message]
    if folder == "security_review":
        return [e for e in emails if is_security_review_item(e)]
    if folder == "human_review":
        return [
            e for e in emails
            if mailbox_of(e) == "human_review" and not is_security_review_item(e)
        ]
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
        alert = (entry.get("routing") or {}).get("safety_alert") or {}
        signal = security_signal(entry)
        if signal["active"]:
            reasons = ", ".join(REASON_LABEL.get(reason, label_of(reason)) for reason in signal["reasons"])
            suffix = f": {reasons}" if reasons else ""
            steps.append(("warn", f"Backend security signal detected{suffix}"))
        elif signal["unavailable"]:
            steps.append(("warn", "Backend security check unavailable; review required"))
        if alert.get("active"):
            categories = ", ".join(label_of(category) for category in alert.get("categories", []))
            suffix = f" ({categories})" if categories else ""
            steps.append(("warn", f"Safety alert: harmful or abusive intent detected{suffix}"))
        elif alert.get("required"):
            steps.append(("warn", "Safety screening unavailable; manual review required"))
        steps.append(("warn" if entry["mailbox"] in {"human_review", "security_review"} else "ok",
                      f"{label_of(entry['mailbox'])} · {label_of(entry['state'])}"))
    return steps


counts = {key: len(members(key)) for key in MENU}

with st.sidebar:
    st.image(str(LOGO_PATH), width="stretch")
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
    ("Inbox", kpis["inbox"], f"{kpis['inbox'] - kpis['processed']} not processed yet", "#0078D4"),
    ("Human review ⚠", kpis["human_review"], f"🔴 {rc['high']} · 🟡 {rc['medium']} · 🟢 {rc['low']}", "#FFB900"),
    ("Drafts awaiting approval", kpis["drafts_awaiting_approval"], "follow-up emails", "#5C2D91"),
    ("Avg processing time", f"{avg:.0f}s" if avg is not None else "—", "per email, all agents", "#0078D4"),
    ("Automation rate", f"{automation:.0%}" if automation is not None else "—", "routed without a human", "#107C10"),
]
for col, (label, num, sub, color) in zip(st.columns(5), cards):
    col.markdown(f'<div class="kpi" style="--c:{color}"><div class="lbl">{label}</div>'
                 f'<div class="num">{num}</div><div class="sub">{sub}</div></div>', unsafe_allow_html=True)

if ss.notice:
    st.success(ss.notice)
    ss.notice = None

def render_evaluation():
    st.markdown("### Model evaluation")
    st.caption("Scores the routing against labelled emails (F1 per field). Runs in an isolated process: "
               "it does not touch the queue, outbox or database shown in the other tabs.")
    labels = {"heldout": "Held-out test", "tuning": "Tuning set"}
    split = st.radio("Dataset", list(labels), format_func=labels.get, horizontal=True, key="eval_split")
    if split == "heldout":
        st.warning("Run the held-out set only on a frozen version. If you tune after seeing its errors, "
                   "the number stops being trustworthy.")
    job_id = ss.get("eval_job")
    job = None
    if job_id:
        job_resp = api("GET", f"/evaluation/job/{job_id}")
        job = job_resp.json() if job_resp.ok else None
        if not job:
            ss.eval_job = None
    running = bool(job and job["status"] == "running")
    c_run, c_workers = st.columns([1, 1])
    workers = c_workers.number_input("Parallel workers", 1, 6, 4, disabled=running)
    if c_run.button(f"▶ Run {labels[split].lower()}", disabled=running, type="primary"):
        resp = api("POST", "/evaluation/run", params={"split": split, "workers": workers})
        if resp.ok:
            ss.eval_job = resp.json()["id"]
            st.rerun()
        st.error(resp.json().get("detail", "Could not start the run"))
    if job and job["status"] == "running":
        st.progress(job["done"] / job["total"] if job["total"] else 0.0,
                    text=f"Evaluating {job['split']}: {job['done']}/{job['total']} emails · {job['elapsed_s']:.0f}s")
        time.sleep(3)
        st.rerun()
    if job and job["status"] == "failed":
        st.error("Evaluation run failed.")
        st.code(job.get("error") or "")

    resp = api("GET", "/evaluation/runs", params={"split": split})
    if not resp.ok:
        st.error("The backend does not serve /evaluation/runs. Restart the backend (uvicorn) so it loads the "
                 "new code.")
        return
    runs = resp.json()
    if not runs:
        st.info("No runs yet for this dataset.")
        return
    names = [r["name"] for r in runs]
    chosen = st.selectbox("Run", names, format_func=lambda n: next(
        f"{r['created_at'][:19].replace('T', ' ')} · {r['n']} emails" for r in runs if r["name"] == n))
    run = api("GET", f"/evaluation/runs/{chosen}").json()
    ev, manifest = run["eval"], run["manifest"]
    index = names.index(chosen)
    prev = runs[index + 1] if index + 1 < len(runs) else None
    cur = runs[index]

    def delta(key):
        return None if not prev else round(cur[key] - prev[key], 3)

    st.markdown(f"#### {labels[split]} · {ev['n']} emails · Run {manifest['created_at'][:16].replace('T', ' ')}")
    st.caption(f"prompt {manifest.get('prompt_version')} · commit {str(manifest.get('git_commit'))[:8]}"
               f"{' (uncommitted changes)' if manifest.get('git_dirty') else ''}")
    hc, ident = ev["high_critical"], ev["identity"]
    kpis = [("Department macro-F1", cur["department_macro_f1"], delta("department_macro_f1")),
            ("Action soft-F1", cur["action_soft_f1"], delta("action_soft_f1")),
            ("Priority macro-F1", cur["priority_macro_f1"], delta("priority_macro_f1")),
            ("Spam F1", cur["spam_f1"], delta("spam_f1"))]
    for col, (name, value, d) in zip(st.columns(4), kpis):
        col.metric(name, f"{value:.2f}", None if d is None else f"{d:+.2f} vs previous run")
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("High/Critical recall", f"{hc['recall']:.2f}", f"{hc['caught']}/{hc['n']} caught", delta_color="off")
    k2.metric("Identity verification", f"{ident['rate']:.0%}", f"{ident['correct']}/{ident['n']}", delta_color="off")
    k3.metric("Exact match (all labels)", f"{ev['overall']['exact_match']:.0%}")
    pr = ev["priority_rationale"]
    k4.metric("Priority rationale present", f"{pr['rate']:.0%}" if pr["n"] else "—",
              f"{pr['with_rationale']}/{pr['n']} High/Critical predictions", delta_color="off")
    if cur["priority_macro_f1"] < 0.75:
        st.caption("Priority is the weak spot." if cur["priority_macro_f1"] == min(
            cur["department_macro_f1"], cur["action_soft_f1"], cur["priority_macro_f1"]) else "")
    st.caption("Action soft-F1: a predicted action counts as correct when it is in acceptable_actions. "
               "Risk is a proxy derived from mailbox, security status and priority (the agents emit no risk level).")

    st.markdown("**Score card**")
    card = pd.DataFrame(ev["scorecard"]).rename(columns=str.capitalize)
    card["Score"] = card["Score"].map(lambda s: f"{s:.2f}" if isinstance(s, float) else str(s))
    st.dataframe(card, hide_index=True, width="stretch")

    st.markdown("**Per class**")
    for key, title in (("department", "Department"), ("action", "Action (soft)"), ("priority", "Priority"),
                       ("risk", "Risk (proxy)")):
        with st.expander(f"{title} · macro-F1 {ev[key]['macro_f1']:.2f} · weighted {ev[key]['weighted_f1']:.2f}",
                         expanded=key == "department"):
            frame = pd.DataFrame(ev[key]["classes"]).rename(columns={
                "label": title, "n": "n", "precision": "P", "recall": "R", "f1": "F1"})
            st.dataframe(frame[[title, "n", "P", "R", "F1"]], hide_index=True, width="stretch")
            conf = ev[key]["confusion"]
            st.caption("Confusion matrix: rows = expected, columns = predicted")
            st.dataframe(pd.DataFrame(conf["matrix"], index=conf["labels"], columns=conf["labels"]),
                         width="stretch")

    st.markdown("**Error slices**")
    slices = pd.DataFrame([{"Slice": s["label"], "Count": s["count"], "Of": s["applicable"], "Note": s["note"],
                            "Example IDs": ", ".join(s["ids"][:6])} for s in ev["slices"]])
    st.dataframe(slices, hide_index=True, width="stretch")

    with st.expander("Per-email results"):
        frame = pd.DataFrame(ev["rows"])
        only_wrong = st.checkbox("Only emails with a wrong department, action or priority", True)
        if only_wrong:
            frame = frame[~(frame.department_ok & frame.action_ok & frame.priority_ok)]
        st.dataframe(frame, hide_index=True, width="stretch")
    usage = ev.get("usage")
    if usage:
        st.caption("Run cost: " + " · ".join(f"{k.replace('_', ' ')} {v}" for k, v in usage.items()
                                             if not isinstance(v, (dict, list))))


tab_work, tab_overview, tab_eval = st.tabs(
    ["📬 Queue & decision workspace", "📊 Operations overview", "🧪 Model evaluation (admin)"])

with tab_eval:
    render_evaluation()

with tab_overview:
    f_col, w_col, e_col = st.columns([1.2, 1.1, 1.3])
    with f_col:
        with st.container(border=True, key="panel-1"):
            st.markdown("**Automation funnel**")
            st.markdown(bars([(f["step"], f["count"]) for f in summary["funnel"]], "#2563eb", 200),
                        unsafe_allow_html=True)
    with w_col:
        with st.container(border=True, key="panel-2"):
            st.markdown("**Department workload**")
            frame = pd.DataFrame(
                {"Routed": [v["routed"] for v in summary["workload"].values()],
                 "Awaiting review": [v["awaiting_review"] for v in summary["workload"].values()]},
                index=list(summary["workload"]))
            st.bar_chart(frame, height=230, color=["#16a34a", "#d97706"])
    with e_col:
        with st.container(border=True, key="panel-3"):
            st.markdown("**Why emails are in human review**")
            st.markdown(bars([(x["label"], x["count"]) for x in summary["exceptions"]], "#d97706", 150)
                        or "_Nothing in review._", unsafe_allow_html=True)
            if summary["top_missing_information"]:
                st.markdown("**Most often missing**")
                st.markdown(bars([(x["item"], x["count"]) for x in summary["top_missing_information"]],
                                 "#6d28d9", 120), unsafe_allow_html=True)
    with st.container(border=True, key="panel-4"):
        st.markdown("**Human review by risk** — High: security, identity or urgent priority · "
                    "Medium: low confidence or missing information · Low: routine check")
        for col, tier in zip(st.columns(3), ("high", "medium", "low")):
            col.metric(f"{RISK[tier][0]} {RISK[tier][1]}", rc[tier])

with tab_work:
    queue_col, work_col = st.columns([1, 2.4])

    with queue_col:
        with st.container(border=True, key="panel-5"):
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
            if ss.folder == "inbox":
                with st.expander("⚡ Run full set (batch)"):
                    n_workers = st.number_input("Workers", 1, 6, 4, key="batch-workers")
                    if st.button("Start batch run (resets database)", key="batch-start", width="stretch"):
                        ss.batch_id = api("POST", "/batch/run", params={"workers": n_workers, "reset": True}).json()["id"]
                    if ss.get("batch_id"):
                        job = api("GET", f"/batch/{ss.batch_id}").json()
                        st.progress(job["done"] / max(1, job["total"]),
                                    text=f"{job['done']}/{job['total']} done · {job['failed']} failed · {job['elapsed_s']}s")
                        st.dataframe(job["rows"], hide_index=True, width="stretch")
                        if job["status"] == "running":
                            time.sleep(3)
                            st.rerun()
                        elif job.get("report"):
                            st.success("Finished. Report: " + job["report"]["xlsx"])
            inbox_emails = emails
            pending = inbox_emails if reset else [e for e in inbox_emails if e["message_id"] not in queue]
            if ss.folder == "inbox" and st.button(f"▶ Process all ({len(pending)})", disabled=not pending,
                                                  key="process-all", width="stretch"):
                bar = st.progress(0.0, text="Starting …")
                failures = []
                ss.process_all_failures = []
                if reset:
                    ss.results.clear()
                for n, e in enumerate(pending, 1):
                    bar.progress((n - 1) / len(pending), text=f"Processing {n}/{len(pending)}: {e['subject'][:40]}")
                    resp = run_email(e["id"], reset and n == 1)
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
                        alert = (entry.get("routing") or {}).get("safety_alert") or {}
                        signal = security_signal(entry)
                        icon = (
                            "🔒" if ss.folder == "security_review"
                            else "⚠️" if alert.get("active") or signal["active"]
                            else RISK[risk["tier"]][0] if risk else "📧"
                        )
                        first, second = sender, e["subject"]
                        if ss.folder != "inbox":
                            second += f" · {label_of(entry['state'])}"
                        if ss.folder == "security_review":
                            reason = (
                                "Backend security signal detected" if signal["active"]
                                else "Security check unavailable" if signal["unavailable"]
                                else "Security review required"
                            )
                            second += f" · {reason}"
                    if st.button(f"{icon} {first} · {fmt_dt(e.get('received_at'))}\n\n{second}",
                                 key=f"pick-{e['id']}", width="stretch",
                                 type="primary" if e["id"] == ss.selected else "secondary"):
                        ss.selected = e["id"]
                        st.rerun()

    email = by_id[ss.selected]
    run = run_for(ss.selected)
    entry = queue.get(email["message_id"])
    decision = (run or {}).get("decision")
    detail_info = None
    detail_status = None
    if entry:
        detail_resp = api("GET", f"/queue/{entry['message_id']}")
        detail_status = detail_resp.status_code
        if detail_resp.ok:
            detail_info = detail_resp.json()
    review_context = (detail_info or {}).get("review_context")

    with work_col:
        with st.container(border=True, key="panel-6"):
            st.markdown(f"### {email['subject']}")
            st.caption(f"👤 {email['from']} · 🕒 {fmt_dt(email.get('received_at'))} · 🆔 {email['id']}")

        signal = security_signal(entry)
        if signal["active"]:
            reasons = ", ".join(
                REASON_LABEL.get(reason, label_of(reason)) for reason in signal["reasons"]
            )
            status = f" (status: {label_of(signal['status'])})" if signal["status"] else ""
            detail = f" Backend reason: {reasons}." if reasons else ""
            if signal["events"]:
                detail += f" {len(signal['events'])} backend security event(s) reported."
            st.error(f"🔒 Backend security signal detected{status}.{detail}")
        elif signal["unavailable"]:
            reasons = ", ".join(
                REASON_LABEL.get(reason, label_of(reason)) for reason in signal["reasons"]
            )
            detail = f" Backend reason: {reasons}." if reasons else ""
            st.warning(f"🔒 Backend security check unavailable; manual review is required.{detail}")
        elif is_security_review_item(email):
            st.warning("🔒 Security review required by backend routing; no active detection signal was reported.")

        alert = (entry.get("routing") or {}).get("safety_alert") if entry else None
        if alert:
            if alert.get("active"):
                st.error(alert["message"])
                categories = ", ".join(label_of(category) for category in alert.get("categories", []))
                if categories:
                    st.caption(f"Evaluator categories: {categories}. No automated action or follow-up was created.")
            elif alert.get("required"):
                st.warning(alert["message"])

        left, right = st.columns([1, 1.25])
        with left:
            with st.popover("👤 Customer, order & case details", use_container_width=True):
                if not entry:
                    st.caption("Use Process all in the Inbox to request backend-verified customer context.")
                elif detail_info is None:
                    st.warning(f"Customer and related records are unavailable (queue details returned {detail_status}).")
                elif not review_context:
                    st.warning("Customer and related records are unavailable for this queue item.")
                else:
                    identity = review_context.get("identity") or {}
                    if identity.get("status") != "verified":
                        status = identity.get("status")
                        detail = f" (status: {html.escape(str(status))})" if status else ""
                        st.warning(f"Sender identity is not verified{detail}; customer-scoped records are not shown.")
                    else:
                        st.success("Sender identity verified by the backend.")
                        customer = review_context.get("customer")
                        st.markdown("**Customer information**")
                        if customer:
                            render_customer(customer)
                        else:
                            st.info("Identity verified, but customer information is unavailable.")

                        st.markdown("**Order information**")
                        order = review_context.get("order")
                        if order:
                            render_order(order)
                        else:
                            st.caption("No customer-scoped order details are available for this email.")

                        st.markdown("**Case history**")
                        cases = review_context.get("cases")
                        if cases is None:
                            st.caption("Case history is unavailable.")
                        elif cases:
                            for case in cases:
                                render_case(case)
                        else:
                            st.caption("No customer-scoped cases were returned.")
            with st.container(border=True, key="panel-7"):
                st.markdown("**Original email**")
                with st.container(height=230, border=False):
                    st.write(email["body"])
            with st.container(border=True, key="panel-8"):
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
                with st.container(border=True, key="panel-9"):
                    st.markdown("**AI summary**")
                    st.write(summary_for_display(decision.get("decision_reason")))
                    for fact in decision.get("verified_facts", [])[:4]:
                        st.markdown(f"- {fact}")
                    st.markdown(f"**Recommended action:** {ACTION_LABEL.get(decision['action'], label_of(decision['action']))}")
                with st.container(border=True, key="panel-10"):
                    st.markdown("**Decision**")
                    prio = decision["priority"]
                    safety_alert = (entry.get("routing") or {}).get("safety_alert") if entry else None
                    review_needed = bool(
                        entry
                        and (
                            entry.get("mailbox") in {"human_review", "security_review"}
                            or is_security_review_item(email)
                            or (safety_alert and (safety_alert.get("active") or safety_alert.get("required")))
                        )
                    )
                    in_review_queue = bool(
                        entry and (
                            entry.get("mailbox") in {"human_review", "security_review"}
                            or is_security_review_item(email)
                        )
                    )
                    if in_review_queue:
                        destination = entry.get("proposed_department") or "Not assigned"
                    else:
                        destination = decision["department"]
                    tiles = [
                        ("Proposed department" if in_review_queue else "Department",
                         f"{CATEGORY_ICON.get(destination, '')} {destination}"),
                        ("Priority", f"{PRIORITY_ICON.get(prio, '')} {prio}"),
                        ("Confidence", confidence_badge(decision.get("confidence"))),
                        ("Review needed", "⚠ Yes" if review_needed else "✓ No"),
                    ]
                    for col, (label, value) in zip(st.columns(4), tiles):
                        safe_value = value if label == "Confidence" else html.escape(str(value))
                        col.markdown(f'<div class="tile"><div class="lbl">{html.escape(label)}</div>'
                                     f'<div class="val">{safe_value}</div></div>',
                                     unsafe_allow_html=True)
                    st.caption(f"🟢 ≥{HIGH_CONFIDENCE:.0%} high · 🟡 {threshold:.0%}–{HIGH_CONFIDENCE:.0%} medium · "
                               f"🔴 <{threshold:.0%} a human must review")
                    if review_needed:
                        why = ", ".join(REASON_LABEL.get(r, label_of(r)) for r in entry.get("reasons", []))
                        risk = risk_of.get(email["message_id"])
                        why_label = "Security review reason" if is_security_review_item(email) else "Why review"
                        st.markdown(f"**{why_label}:** {html.escape(why or 'not specified')}")
                        if risk:
                            st.markdown(f"**Risk:** {RISK[risk['tier']][0]} {RISK[risk['tier']][1]} — "
                                        f"{html.escape(str(risk['why']))}")
                with st.container(border=True, key="panel-11"):
                    st.markdown("**Evidence used**")
                    st.markdown("".join(
                        f'<div class="ev">{"✅" if s == "ok" else "⚠️" if s == "warn" else "❌"} <b>{html.escape(label)}</b> '
                        f'<span>{html.escape(str(detail))}</span></div>' for s, label, detail in evidence(run, decision)
                    ), unsafe_allow_html=True)

        if entry and entry["mailbox"] == "human_review":
            with st.container(border=True, key="panel-12"):
                st.markdown("### 🧑‍💼 Human review actions")
                info = detail_info or {}
                dec = info.get("decision") or {}
                gap = dec.get("gap_analysis") or {}
                if gap.get("missing_information"):
                    st.markdown("**Missing information:** " + ", ".join(gap["missing_information"]))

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
            with st.container(border=True, key="panel-13"):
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
