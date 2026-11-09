"""Single-agent workflow: Email -> Agent <-> read-only tools -> Decision -> Python executor."""
import json
import re
import time

from pydantic import ValidationError

from backend.executor import ActionOutcomeUnknown, execute_action, idempotency_key
from backend.llm import LLMClient, estimate_cost
from backend.mock_system import MockSystem, ToolGateway, resolve_identity
from backend.prompts import SINGLE_AGENT_VERSION, build_system_prompt, build_user_message
from backend.schemas import FinalDecision, IncomingEmail, human_review_fallback
from backend.storage import Storage
from backend.tools import load_json

MAX_ROUNDS = 8
DUPLICATE_WAIT_SECONDS = 30.0


def load_test_cases() -> list[dict]:
    return load_json("emails.json")


def get_test_case(test_id: str) -> dict | None:
    return next((c for c in load_test_cases() if c["id"] == test_id), None)


def _parse_decision(content: str | None) -> FinalDecision:
    if not content:
        return human_review_fallback("Model returned no decision.")
    text = content.strip()
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    try:
        return FinalDecision.model_validate(json.loads(text))
    except (ValueError, ValidationError):
        return human_review_fallback("Model output did not match the decision schema.")


def _sum(values: list):
    present = [v for v in values if v is not None]
    return sum(present) if present else None


def _run_agent(llm: LLMClient, system_prompt: str, user_message: str, gateway: ToolGateway):
    messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_message}]
    input_tokens, output_tokens = [], []
    for _ in range(MAX_ROUNDS):
        response = llm.chat(messages, gateway.definitions)
        input_tokens.append(response.input_tokens)
        output_tokens.append(response.output_tokens)
        if not response.tool_calls:
            return _parse_decision(response.content), _sum(input_tokens), _sum(output_tokens)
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
            result = gateway.call(call.name, call.arguments)
            messages.append({"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)})
    return human_review_fallback("Tool-call limit reached without a decision."), _sum(input_tokens), _sum(output_tokens)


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


def process_email(
    test_case: dict,
    llm: LLMClient,
    storage: Storage,
    mode: str = "single",
    fault: str | None = None,
    wait_timeout: float = DUPLICATE_WAIT_SECONDS,
) -> dict:
    """Process one test case. Only the email and mock environment are used; `expected` is ignored."""
    email = IncomingEmail.model_validate(test_case["email"])
    policy = load_json("policies.json")
    dedup_key = email.message_id

    run_id, existing = storage.claim_run(
        dedup_key, test_case["id"], mode, llm.kind, SINGLE_AGENT_VERSION, policy["policy_version"]
    )
    if existing is not None and existing["status"] == "failed":
        storage.delete_failed_run(existing["run_id"])
        run_id, existing = storage.claim_run(
            dedup_key, test_case["id"], mode, llm.kind, SINGLE_AGENT_VERSION, policy["policy_version"]
        )
    if existing is not None:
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
    try:
        decision, in_tokens, out_tokens = _run_agent(
            llm, build_system_prompt(policy), build_user_message(email, identity), gateway
        )
    except Exception as error:  # LLM/network failure: keep an auditable failed run
        storage.add_tool_calls(run_id, gateway.records)
        storage.finish_run(run_id, "failed", latency_ms=_ms(started), error=f"{type(error).__name__}: {str(error)[:500]}")
        result = storage.get_run(run_id)
        result["duplicate"] = False
        return result

    storage.add_tool_calls(run_id, gateway.records)
    agent_latency = _ms(started)
    storage.add_agent_output(run_id, "single_agent", decision.model_dump(), in_tokens, out_tokens, agent_latency)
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
    )
    result = storage.get_run(run_id)
    result["duplicate"] = False
    return result


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 2)
