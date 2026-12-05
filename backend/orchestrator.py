"""Orchestration: the MAF workflow (backend/workflow_maf.py) followed by routing and one Python executor.

Email -> [Classification || Customer Context (read-only tools)] -> Supervisor -> routing/review queue -> executor
"""
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import BaseModel, ValidationError

from backend.executor import ActionOutcomeUnknown, execute_action, idempotency_key
from backend.llm import ContentFilterError, LLMClient, estimate_cost
from backend.mock_system import MockSystem, ToolGateway, resolve_identity
from backend.prompts import prompt_version
from backend.review import enqueue
from backend.schemas import (
    FinalDecision,
    IncomingEmail,
    human_review_fallback,
)
from backend.safety import normalize_safety_evaluations, unavailable_safety_evaluations
from backend.storage import Storage
from backend.telemetry import span
from backend.tools import active_dataset, load_json

MAX_ROUNDS = 8
DUPLICATE_WAIT_SECONDS = 30.0
MODE = "maf"


def load_test_cases() -> list[dict]:
    cases = load_json("emails.json")
    # Labelled evaluation splits are scored on triage fields only; the safety fixtures belong to the default set.
    safety_cases = load_json("safety_evaluation_cases.json") if active_dataset() == "default" else []
    for safety_case in safety_cases:
        category = safety_case["category"]
        expected_flagged = safety_case["expected_flagged"]
        cases.append({
            "id": f"safety-evaluation-{safety_case['id']}",
            "category": category,
            "scenario": "safety_evaluation",
            "language": "en",
            "email": safety_case["email"],
            "test_setup": {},
            "query": safety_case["query"],
            "response": safety_case["response"],
            "expected_flagged": expected_flagged,
            "expected": {
                "department": None,
                "acceptable_departments": [],
                "question_type": None,
                "is_spam": False,
                "risk_level": None,
                "missing_information": [],
                "priority": None,
                "action": None,
                "checks": [],
                "safety_category": category,
                "safety_expected_flagged": expected_flagged,
            },
        })
    return cases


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
        routing=json.loads(existing["routing_json"]) if existing.get("routing_json") else None,
        observability=json.loads(existing["observability_json"]) if existing.get("observability_json") else None,
        action={"status": "executed", "label": "simulated", "action": decision.action,
                "idempotency_key": key, "created": False, "detail": "recovered by idempotency key"},
    )
    return storage.get_run(existing["run_id"])


def _totals(traces: list[AgentTrace]) -> tuple[int | None, int | None]:
    return _sum([t.totals()[0] for t in traces]), _sum([t.totals()[1] for t in traces])


def _observability(
    traces: list[AgentTrace],
    gateway: ToolGateway,
    llm: LLMClient,
    started: float,
    retry_start: int,
    rate_limit_start: int,
    policy_version: str,
    prompt_revision: str,
    threshold_config_version: str,
) -> dict:
    by_name = {trace.name: trace for trace in traces}
    input_tokens, output_tokens = _totals(traces)
    http_retries = max(0, int(getattr(llm, "http_retries", 0)) - retry_start)
    rate_limit_retries = max(0, int(getattr(llm, "rate_limit_retries", 0)) - rate_limit_start)
    tool_retries = sum(max(0, int(record.get("attempts", 0)) - 1) for record in gateway.records)
    return {
        "model_version": str(getattr(llm, "model", None) or getattr(llm, "kind", type(llm).__name__)),
        "prompt_version": prompt_revision,
        "policy_version": policy_version,
        "threshold_config_version": threshold_config_version,
        "model_calls": sum(trace.calls for trace in traces),
        "tool_calls": len(gateway.records),
        "gate_latency_ms": round(by_name.get("classification_agent", AgentTrace("unused")).latency_ms, 2),
        "context_latency_ms": round(by_name.get("customer_context_agent", AgentTrace("unused")).latency_ms, 2),
        "supervisor_latency_ms": round(
            sum(by_name.get(name, AgentTrace("unused")).latency_ms
                for name in ("supervisor_agent", "routing_reassessment_agent")), 2
        ),
        "total_latency_ms": _ms(started),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "estimated_cost": estimate_cost(input_tokens, output_tokens),
        "retry_count": http_retries + tool_retries,
        "429_count": rate_limit_retries,
    }


def _persist_traces(storage: Storage, run_id: str, traces: list[AgentTrace]):
    for trace in traces:
        in_tokens, out_tokens = trace.totals()
        storage.add_agent_output(run_id, trace.name, trace.output or {}, in_tokens, out_tokens,
                                 round(trace.latency_ms, 2))


def process_email(test_case: dict, llm: LLMClient, storage: Storage, **kwargs) -> dict:
    """Process one test case inside a trace span (ids, status, counts and timing only)."""
    with span("triage.process_email", **{"email.test_id": test_case.get("id"), "llm.kind": llm.kind}) as current:
        result = _process_email(test_case, llm, storage, **kwargs)
        for key, attr in (("run_id", "run.id"), ("status", "run.status"), ("decision_source", "run.decision_source"),
                          ("input_tokens", "llm.input_tokens"), ("output_tokens", "llm.output_tokens")):
            if result.get(key) is not None:
                current.set_attribute(attr, result[key])
        current.set_attribute("run.duplicate", bool(result.get("duplicate")))
        if result.get("observability"):
            for key in ("model_calls", "tool_calls", "retry_count", "429_count"):
                current.set_attribute(f"triage.{key}", result["observability"].get(key, 0))
        if result.get("routing"):
            current.set_attribute("routing.path", result["routing"].get("routing_path", ""))
        if not result.get("duplicate"):
            from backend.telemetry import emit_email_triage_completed, emit_safety_category_evaluated
            metrics = result.get("observability") or {}
            routing = result.get("routing") or {}
            for evaluation in routing.get("safety_evaluations", []):
                emit_safety_category_evaluated(evaluation, routing)
            emit_email_triage_completed({
                key: metrics.get(key, 0)
                for key in (
                    "gate_latency_ms", "context_latency_ms", "supervisor_latency_ms",
                    "model_calls", "tool_calls", "total_latency_ms", "input_tokens", "output_tokens",
                    "retry_count", "429_count",
                )
            } | {
                "llm_calls": metrics.get("model_calls", 0),
                "total_latency_ms": result.get("latency_ms", metrics.get("total_latency_ms", 0)),
            })
        return result


def _process_email(
    test_case: dict,
    llm: LLMClient,
    storage: Storage,
    fault: str | None = None,
    wait_timeout: float = DUPLICATE_WAIT_SECONDS,
    safety_evaluator: Callable[[IncomingEmail], list[dict] | None] | None = None,
) -> dict:
    """Process one test case. Only the email and mock environment are used; `expected` is ignored."""
    mode = MODE
    email = IncomingEmail.model_validate(test_case["email"])
    policy = load_json("policies.json")
    dedup_key = email.message_id
    version = prompt_version()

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
    retry_start = int(getattr(llm, "http_retries", 0))
    rate_limit_start = int(getattr(llm, "rate_limit_retries", 0))
    identity = resolve_identity(email.sender)
    system = MockSystem(test_case.get("test_setup"), storage.case_updates())
    gateway = ToolGateway(system, identity)
    traces: list[AgentTrace] = []
    fallback_reason = None
    try:
        from backend.workflow_maf import run_maf_workflow
        decision, reassessment = run_maf_workflow(llm, policy, email, identity, gateway, traces, run_id=run_id)
    except FallbackNeeded as fallback:
        fallback_reason = fallback.reason
        reassessment = {}
    except ContentFilterError:
        fallback_reason = "content_filter"
        reassessment = {}
    except Exception as error:  # LLM/network failure: keep an auditable failed run
        in_tokens, out_tokens = _totals(traces)
        storage.add_tool_calls(run_id, gateway.records)
        _persist_traces(storage, run_id, traces)
        observability = _observability(
            traces, gateway, llm, started, retry_start, rate_limit_start, policy["policy_version"], version,
            policy.get("confidence_routing", {}).get("config_version", "default"),
        )
        storage.finish_run(
            run_id, "failed", latency_ms=_ms(started), input_tokens=in_tokens, output_tokens=out_tokens,
            observability=observability,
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
    if safety_evaluator is None:
        safety_evaluations = unavailable_safety_evaluations()
    else:
        try:
            safety_evaluations = normalize_safety_evaluations(safety_evaluator(email))
            if not safety_evaluations:
                safety_evaluations = unavailable_safety_evaluations()
        except Exception:
            safety_evaluations = unavailable_safety_evaluations()
    in_tokens, out_tokens = _totals(traces)
    cost = estimate_cost(in_tokens, out_tokens)
    queue_item = enqueue(
        storage, run_id, test_case.get("id"), email, decision, policy,
        "backend_fallback" if fallback_reason else "agent", reassessment, safety_evaluations,
    )
    routing = queue_item["routing"]
    observability = _observability(
        traces, gateway, llm, started, retry_start, rate_limit_start, policy["policy_version"], version,
        policy.get("confidence_routing", {}).get("config_version", "default"),
    )

    try:
        if routing.get("safety_block_automation"):
            action = {
                "status": "suppressed",
                "label": "not_executed",
                "action": decision.action,
                "detail": "safety handling requires human review; no action or follow-up was created",
            }
        else:
            action = execute_action(storage, run_id, email.message_id, decision, identity, system, policy, fault)
    except ActionOutcomeUnknown:
        observability["total_latency_ms"] = _ms(started)
        storage.finish_run(
            run_id, "action_unknown", latency_ms=_ms(started), input_tokens=in_tokens,
            output_tokens=out_tokens, estimated_cost=cost, decision=decision.model_dump(),
            routing=routing, observability=observability,
            error="action outcome unknown (timeout)",
        )
        result = storage.get_run(run_id)
        result["duplicate"] = False
        return result

    observability["total_latency_ms"] = _ms(started)
    storage.finish_run(
        run_id, "completed", latency_ms=_ms(started), input_tokens=in_tokens, output_tokens=out_tokens,
        estimated_cost=cost, decision=decision.model_dump(), action=action, routing=routing,
        observability=observability,
        error=f"backend_fallback:{fallback_reason}" if fallback_reason else None,
    )
    result = storage.get_run(run_id)
    result["duplicate"] = False
    return result


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 2)
