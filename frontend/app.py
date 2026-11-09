"""Streamlit dashboard (single-agent and multi-agent modes)."""
import os

import requests
import streamlit as st

API = os.getenv("BACKEND_URL", "http://127.0.0.1:8000")

LABEL_HELP = {
    "simulated": "Simulated: persisted in the local mock case/ticket store, no real system.",
    "proposed": "Proposed: recorded as a proposal only, nothing executed.",
}

st.set_page_config(page_title="Email Operations Center", layout="wide")
st.title("AI Email Operations Center")

try:
    emails = requests.get(f"{API}/emails", timeout=10).json()
except requests.RequestException as error:
    st.error(f"Backend not reachable at {API}: {error}")
    st.stop()

by_id = {e["id"]: e for e in emails}
mode = st.radio("Agent mode", ["single", "multi"], horizontal=True,
                format_func=lambda m: "Single agent" if m == "single" else "Multi-agent (classification, context, supervisor)")
test_id = st.selectbox("Test email", list(by_id), index=2, format_func=lambda i: f"{i}: {by_id[i]['subject']}")
llm = st.radio("Model", ["foundry", "simulated"], horizontal=True,
               help="Simulated is scripted, single-agent and email-003 only, and is never a Foundry response.")
reset = st.checkbox("Reset run state first", value=False)

email = by_id[test_id]
st.subheader("Incoming email")
st.write(f"**From:** {email['from']}  \n**Subject:** {email['subject']}")
st.info(email["body"])

if st.button("Process email", type="primary"):
    response = requests.post(f"{API}/process/{test_id}", params={"llm": llm, "reset": reset, "mode": mode}, timeout=600)
    if response.status_code != 200:
        st.error(f"{response.status_code}: {response.json().get('detail')}")
        st.stop()
    run = response.json()

    if llm == "simulated":
        st.warning("SIMULATED run: scripted output, not an actual Foundry response.")
    if run.get("duplicate"):
        st.warning("Duplicate message: existing result returned" + (" (action recovered)" if run.get("recovered") else ""))

    if run.get("decision_source") == "backend_fallback":
        st.warning(f"Backend fallback ({run.get('fallback_reason')}): human review routed by the backend, not an agent decision.")
    if mode == "multi" and run.get("agent_outputs"):
        st.subheader("Agent hand-off")
        for out in run["agent_outputs"]:
            with st.expander(f"{out['agent_name']} (tokens in/out: {out['input_tokens']}/{out['output_tokens']})"):
                st.json(out["output"])

    left, right = st.columns(2)
    with left:
        st.subheader("Agent result (decision)")
        st.json(run["decision"])
        st.subheader("Tool calls and sources")
        for call in run["tool_calls"]:
            with st.expander(f"{call['tool_name']} {call['arguments']} (attempts: {call['attempts']})"):
                st.json(call["result"])
    with right:
        st.subheader("Mock action")
        action = run.get("action")
        if action:
            st.write(f"**{action['action']}** | status: **{action['status']}** | label: **{action['label']}**")
            st.caption(LABEL_HELP.get(action["label"], ""))
            st.json(action)
        else:
            st.write(f"No action executed (run status: {run['status']}).")
        st.subheader("Run metrics")
        st.json({
            "run_id": run["run_id"], "status": run["status"], "llm_kind": run["llm_kind"],
            "prompt_version": run["prompt_version"], "policy_version": run["policy_version"],
            "latency_ms": run["latency_ms"], "input_tokens": run["input_tokens"],
            "output_tokens": run["output_tokens"], "estimated_cost": run["estimated_cost"],
        })
        st.subheader("Evaluation (expected outcome)")
        evaluation = requests.get(f"{API}/runs/{run['run_id']}/evaluation", params={"mode": mode}, timeout=10)
        st.json(evaluation.json() if evaluation.ok else {"error": evaluation.text})
