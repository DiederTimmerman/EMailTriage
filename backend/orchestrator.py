"""Workflows: single agent and multi-agent, both ending in the same Python executor.

single: Email -> Agent <-> read-only tools -> Decision -> executor
multi:  Email -> Classification -> Customer Context <-> read-only tools -> Supervisor -> executor
maf:    the multi flow as a Microsoft Agent Framework graph (backend/workflow_maf.py)
"""
import json
import re
import time
from dataclasses import dataclass, field

import requests
from pydantic import BaseModel, ValidationError

from backend.decision_gate import GateError, fast_path_decision
from backend.executor import ActionOutcomeUnknown, execute_action, idempotency_key
from backend.llm import ContentFilterError, LLMClient, estimate_cost
from backend.mock_system import MockSystem, ToolGateway, resolve_identity
from backend.prompts import (
    build_classification_message,
    build_classification_prompt,
    build_context_message,
    build_context_prompt,
    build_supervisor_message,
    build_supervisor_prompt,
    build_system_prompt,
    build_user_message,
    prompt_version,
)
from backend.schemas import (
    ClassificationResult,
    ContextResult,
    FinalDecision,
    IncomingEmail,
    human_review_fallback,
)
from backend.storage import Storage
from backend.telemetry import span
from backend.tools import load_json

MAX_ROUNDS = 8
DUPLICATE_WAIT_SECONDS = 30.0
MODES = ("single", "multi", "maf")


def load_test_cases() -> list[dict]:
    return load_json("emails.json")


def get_test_case(test_id: str) -> dict | None:
    return next((c for c in load_test_cases() if c["id"] == test_id), None)


class FallbackNeeded(Exception):
    """The agent workflow produced no usable result; the backend substitutes human review."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class AgentTrace:
    name: str
    input_tokens: list = field(default_factory=list)
    output_tokens: list = field(default_factory=list)
    calls: int = 0
    latency_ms: float = 0.0
    output: dict | None = None

    def totals(self) -> tuple[int | None, int | None]:
        return _sum(self.input_tokens), _sum(self.output_tokens)


def _sum(values: list):
    present = [v for v in values if v is not None]
    return sum(present) if present else None


def _parse(model: type[BaseModel], content: str | None):
    if not content:
        raise FallbackNeeded("no_output")
    text = content.strip()
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    try:
        return model.model_validate(json.loads(text))
    except (ValueError, ValidationError):
        raise FallbackNeeded("invalid_output")


def _chat_loop(llm: LLMClient, system: str, user: str, gateway: ToolGateway | None, trace: AgentTrace) -> str | None:
    """Run one agent until it stops calling tools. Every call and token is counted, even on failure."""
    started = time.perf_counter()
    tools = gateway.definitions if gateway else []
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    try:
        for _ in range(MAX_ROUNDS):
            trace.calls += 1
            with span("llm.chat", **{"agent.name": trace.name, "llm.tools_offered": len(tools)}) as current:
                response = llm.chat(messages, tools)
                current.set_attribute("llm.input_tokens", response.input_tokens or 0)
                current.set_attribute("llm.output_tokens", response.output_tokens or 0)
                current.set_attribute("llm.tool_calls", len(response.tool_calls or []))
            trace.input_tokens.append(response.input_tokens)
            trace.output_tokens.append(response.output_tokens)
            if not response.tool_calls:
                return response.content
            messages.append(
                {
                    "role": "assistant",
                    "content": response.content,
                    "tool_calls": [
                        {"id": c.id, "type": "function",
                         "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
                        for c in response.tool_calls
                    ],
                }
            )
            for call in response.tool_calls:
                result = gateway.call(call.name, call.arguments) if gateway else {"status": "rejected"}
                messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)})
        raise FallbackNeeded("tool_limit")
    finally:
        trace.latency_ms += (time.perf_counter() - started) * 1000


def _single_workflow(llm, policy, email, identity, gateway, traces: list[AgentTrace]) -> FinalDecision:
    trace = AgentTrace("single_agent")
    traces.append(trace)
    content = _chat_loop(llm, build_system_prompt(policy), build_user_message(email, identity), gateway, trace)
    decision = _parse(FinalDecision, content)
    trace.output = decision.model_dump()
    return decision


def _multi_workflow(llm, policy, email, identity, gateway, traces: list[AgentTrace]) -> FinalDecision:
    classify = AgentTrace("classification_agent")
    traces.append(classify)
    content = _chat_loop(llm, build_classification_prompt(), build_classification_message(email), None, classify)
    classification = _parse(ClassificationResult, content)
    classify.output = classification.model_dump()

    context = AgentTrace("customer_context_agent")
    traces.append(context)
    content = _chat_loop(
        llm, build_context_prompt(policy),
        build_context_message(email, identity, classify.output), gateway, context,
    )
    context_result = _parse(ContextResult, content)
    context.output = context_result.model_dump()

    supervisor = AgentTrace("supervisor_agent")
    traces.append(supervisor)
    content = _chat_loop(
        llm, build_supervisor_prompt(policy),
        build_supervisor_message(email, identity, classify.output, context.output), None, supervisor,
    )
    decision = _parse(FinalDecision, content)
    supervisor.output = decision.model_dump()
    return decision


WORKFLOWS = {"single": _single_workflow, "multi": _multi_workflow}


def _wait_for_completion(storage: Storage, dedup_key: str, timeout: float) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        row = storage.get_run_by_key(dedup_key)
        if row and row["status"] != "in_progress":
            return row
        time.sleep(0.05)
    return storage.get_run_by_key(dedup_key)


def _recover(storage: Storage, existing: dict) -> dict:
    """Recover an action whose outcome is unknown by its idempotency key before retrying."""
    decision = FinalDecision.model_validate(json.loads(existing["decision_json"]))
    message_id = existing["dedup_key"]
    key = idempotency_key(message_id, decision.action)
    action_row = storage.get_action(key)
    if action_row is None:
        raise RuntimeError("Action outcome unknown and no action found; manual follow-up required")
    storage.update_action_status(key, "executed")
    storage.finish_run(
        existing["run_id"], "completed",
        latency_ms=existing["latency_ms"], input_tokens=existing["input_tokens"],
        output_tokens=existing["output_tokens"], estimated_cost=existing["estimated_cost"],
        decision=decision.model_dump(),
        action={"status": "executed", "label": "simulated", "action": decision.action,
                "idempotency_key": key, "created": False, "detail": "recovered by idempotency key"},
    )
    return storage.get_run(existing["run_id"])


def _totals(traces: list[AgentTrace]) -> tuple[int | None, int | None]:
    return _sum([t.totals()[0] for t in traces]), _sum([t.totals()[1] for t in traces])


def _persist_traces(storage: Storage, run_id: str, traces: list[AgentTrace]):
    for trace in traces:
        in_tokens, out_tokens = trace.totals()
        storage.add_agent_output(run_id, trace.name, trace.output or {}, in_tokens, out_tokens,
                                 round(trace.latency_ms, 2))


def _run_gate(gate, email: IncomingEmail, traces: list[AgentTrace]) -> FinalDecision | None:
    """Run the decision model first. A gate failure never blocks processing: the full flow is used instead."""
    trace = AgentTrace("decision_gate")
    traces.append(trace)
    trace.calls = 1
    started = time.perf_counter()
    try:
        call = gate.decide(email)
    except (GateError, requests.RequestException) as error:
        trace.latency_ms = (time.perf_counter() - started) * 1000
        trace.output = {"route_to_full_agent_flow": True, "route_reason": "gate_error",
                        "error": f"{type(error).__name__}: {str(error)[:200]}"}
        return None
    trace.latency_ms = call.latency_ms
    trace.input_tokens.append(call.input_tokens)
    trace.output_tokens.append(call.output_tokens)
    trace.output = call.result.model_dump()
    return None if call.result.route_to_full_agent_flow else fast_path_decision(email, call.result)


def process_email(test_case: dict, llm: LLMClient, storage: Storage, mode: str = "single", **kwargs) -> dict:
    """Process one test case inside a trace span (ids, mode, status, counts and timing only)."""
    with span("triage.process_email", **{"email.test_id": test_case.get("id"), "triage.mode": mode,
                                          "llm.kind": llm.kind}) as current:
        result = _process_email(test_case, llm, storage, mode, **kwargs)
        for key, attr in (("run_id", "run.id"), ("status", "run.status"), ("decision_source", "run.decision_source"),
                          ("input_tokens", "llm.input_tokens"), ("output_tokens", "llm.output_tokens")):
            if result.get(key) is not None:
                current.set_attribute(attr, result[key])
        current.set_attribute("run.duplicate", bool(result.get("duplicate")))
        return result


def _process_email(
    test_case: dict,
    llm: LLMClient,
    storage: Storage,
    mode: str = "single",
    fault: str | None = None,
    wait_timeout: float = DUPLICATE_WAIT_SECONDS,
    gate=None,
) -> dict:
    """Process one test case. Only the email and mock environment are used; `expected` is ignored."""
    if mode not in MODES:
        raise ValueError(f"Unsupported mode: {mode}")
    email = IncomingEmail.model_validate(test_case["email"])
    policy = load_json("policies.json")
    dedup_key = email.message_id
    version = prompt_version(mode)

    run_id, existing = storage.claim_run(dedup_key, test_case["id"], mode, llm.kind, version, policy["policy_version"])
    if existing is not None and existing["status"] == "failed":
        storage.delete_failed_run(existing["run_id"])
        run_id, existing = storage.claim_run(
            dedup_key, test_case["id"], mode, llm.kind, version, policy["policy_version"]
        )
    if existing is not None:
        # Duplicates never reach the model: the stored run is reused or its action is recovered.
        if existing["status"] == "in_progress":
            existing = _wait_for_completion(storage, dedup_key, wait_timeout)
        if existing["status"] == "action_unknown":
            result = _recover(storage, existing)
            result["recovered"] = True
        else:
            result = storage.get_run(existing["run_id"])
        result["duplicate"] = True
        return result

    started = time.perf_counter()
    identity = resolve_identity(email.sender)
    system = MockSystem(test_case.get("test_setup"), storage.case_updates())
    gateway = ToolGateway(system, identity)
    traces: list[AgentTrace] = []
    fallback_reason = None
    fast_decision = None
    if gate is not None and mode != "maf":
        fast_decision = _run_gate(gate, email, traces)
    try:
        if mode == "maf":
            from backend.workflow_maf import run_maf_workflow  # the gate is a node inside the graph
            decision = run_maf_workflow(llm, policy, email, identity, gateway, traces, gate=gate, run_id=run_id)
        else:
            decision = fast_decision or WORKFLOWS[mode](llm, policy, email, identity, gateway, traces)
    except FallbackNeeded as fallback:
        fallback_reason = fallback.reason
    except ContentFilterError:
        fallback_reason = "content_filter"
    except Exception as error:  # LLM/network failure: keep an auditable failed run
        in_tokens, out_tokens = _totals(traces)
        storage.add_tool_calls(run_id, gateway.records)
        _persist_traces(storage, run_id, traces)
        storage.finish_run(
            run_id, "failed", latency_ms=_ms(started), input_tokens=in_tokens, output_tokens=out_tokens,
            error=f"{type(error).__name__}: {str(error)[:500]}",
        )
        result = storage.get_run(run_id)
        result["duplicate"] = False
        return result

    storage.add_tool_calls(run_id, gateway.records)
    _persist_traces(storage, run_id, traces)
    if fallback_reason:
        # Not an agent decision: the backend routes to a human and records why.
        decision = human_review_fallback(f"Backend fallback ({fallback_reason}); no agent decision was produced.")
        storage.add_agent_output(run_id, "backend_fallback", {"reason": fallback_reason}, None, None, 0)
    in_tokens, out_tokens = _totals(traces)
    cost = estimate_cost(in_tokens, out_tokens)

    try:
        action = execute_action(storage, run_id, email.message_id, decision, identity, system, policy, fault)
    except ActionOutcomeUnknown:
        storage.finish_run(
            run_id, "action_unknown", latency_ms=_ms(started), input_tokens=in_tokens,
            output_tokens=out_tokens, estimated_cost=cost, decision=decision.model_dump(),
            error="action outcome unknown (timeout)",
        )
        result = storage.get_run(run_id)
        result["duplicate"] = False
        return result

    storage.finish_run(
        run_id, "completed", latency_ms=_ms(started), input_tokens=in_tokens, output_tokens=out_tokens,
        estimated_cost=cost, decision=decision.model_dump(), action=action,
        error=f"backend_fallback:{fallback_reason}" if fallback_reason else None,
    )
    result = storage.get_run(run_id)
    result["duplicate"] = False
    return result


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 2)
