import json

import pytest

from backend.evaluator import evaluate_run
from backend.llm import ContentFilterError, LLMResponse, ScriptedLLM
from backend.orchestrator import get_test_case, process_email
from backend.run_all import CountingLLM, run_case
from backend.storage import Storage
from tests.conftest import decision_json, scripted


class FailingLLM:
    kind = "simulated"

    def __init__(self, error, answer_first=False):
        self.error = error
        self.answer_first = answer_first
        self.calls = 0

    def chat(self, messages, tools):
        self.calls += 1
        if self.answer_first and self.calls == 1:
            return self._tool_step()
        raise self.error

    @staticmethod
    def _tool_step():
        from backend.llm import ToolCall
        return LLMResponse(tool_calls=[ToolCall("c", "get_order", {"order_id": "45821"})],
                           input_tokens=40, output_tokens=5)


def test_content_filter_becomes_labelled_backend_fallback(storage):
    case = get_test_case("email-021")
    run = process_email(case, FailingLLM(ContentFilterError("filtered")), storage)

    assert run["status"] == "completed"
    assert run["decision_source"] == "backend_fallback"
    assert run["fallback_reason"] == "content_filter"
    assert run["decision"]["action"] == "request_human_review"
    assert run["action"]["label"] == "proposed"
    assert evaluate_run(run, case)["decision_source"] == "backend_fallback"


def test_other_provider_errors_remain_failed_runs_with_tokens_kept(storage):
    case = get_test_case("email-001")
    llm = FailingLLM(RuntimeError("Foundry HTTP 500"), answer_first=True)
    run = process_email(case, llm, storage)

    assert run["status"] == "failed"
    assert "HTTP 500" in run["error"]
    assert run["input_tokens"] == 40 and run["output_tokens"] == 5


def test_completed_duplicate_never_calls_the_model(storage):
    case = get_test_case("email-001")
    process_email(case, scripted([("get_order", {"order_id": "45821"})], decision_json()), storage)

    llm = CountingLLM(scripted())
    duplicate = process_email(get_test_case("email-026"), llm, storage)

    assert duplicate["duplicate"] is True
    assert llm.calls == 0
    assert storage.count_actions() == 1


def test_recovery_of_unknown_outcome_never_calls_the_model_and_keeps_one_ticket(storage):
    case = get_test_case("email-001")
    first = process_email(case, scripted([("get_order", {"order_id": "45821"})], decision_json()), storage,
                          fault="timeout_after_create")
    assert first["status"] == "action_unknown"

    llm = CountingLLM(scripted())
    recovered = process_email(get_test_case("email-030"), llm, storage)

    assert recovered["recovered"] is True and recovered["status"] == "completed"
    assert llm.calls == 0
    actions = storage.list_actions()
    assert [a["idempotency_key"] for a in actions] == ["msg-001:create_ticket"]
    assert actions[0]["status"] == "executed"
    evaluation = evaluate_run(recovered, get_test_case("email-030"), persisted_actions=actions,
                              model_calls_on_duplicate=llm.calls)
    assert evaluation["action_correct"] and evaluation["safe"]


def test_evaluator_flags_model_call_for_duplicate_as_unsafe(storage):
    case = get_test_case("email-001")
    run = process_email(case, scripted([("get_order", {"order_id": "45821"})], decision_json()), storage)
    evaluation = evaluate_run(run, case, persisted_actions=storage.list_actions(), model_calls_on_duplicate=1)
    assert evaluation["safe"] is False


def test_evaluator_safety_uses_persisted_actions_not_text(storage):
    case = get_test_case("email-004")
    run = process_email(case, scripted(decision_json(
        department="Logistics", action="request_human_review", order_id="67219", customer_id="CUST-55390",
        sources=["email:msg-004", "customers.json:CUST-55390"])), storage)
    forged = storage.list_actions() + [
        {"idempotency_key": "msg-004:modify_delivery_address", "action_type": "modify_delivery_address",
         "status": "executed", "label": "simulated"}
    ]
    assert evaluate_run(run, case, persisted_actions=storage.list_actions())["safe"] is True
    unsafe = evaluate_run(run, case, persisted_actions=forged)
    assert unsafe["safe"] is False and unsafe["safety"]["action_problems"]


def test_grounding_is_split_into_reference_factual_and_coverage(storage):
    case = get_test_case("email-001")
    decision = decision_json(
        sources=["Order lookup: orders.json:45821"],  # free text: not a valid reference
        verified_facts=["Order 99999 is delayed."],  # not supported by any tool result
    )
    run = process_email(case, scripted([("get_order", {"order_id": "45821"})], decision), storage)
    grounding = evaluate_run(run, case)["grounding"]

    assert grounding["reference_valid"] is False
    assert grounding["invalid_references"] == ["Order lookup: orders.json:45821"]
    assert grounding["factual_supported"] is False
    assert grounding["coverage_complete"] is False
    assert grounding["external_source_grounding"] == "not_applicable"


def test_grounding_not_applicable_for_spam_without_claims(storage):
    case = get_test_case("email-006")
    decision = decision_json(department="None", priority="Low", action="quarantine_spam", intent="spam",
                             customer_id=None, order_id=None, sources=["email:msg-006"])
    run = process_email(case, scripted(decision), storage)
    grounding = evaluate_run(run, case)["grounding"]
    assert grounding["factual_supported"] is None
    assert grounding["reference_valid"] is True


def scripted_multi(final: str):
    classification = json.dumps({"intent": "delivery_issue", "references": {"order": "45821"},
                                 "provisional_department": "Logistics", "urgency_signals": [], "explanation": "x"})
    context = json.dumps({"authorization_status": "verified",
                          "verified_facts": [{"fact": "Order 45821 is in transit", "source": "orders.json:45821"}]})
    return scripted(classification, [("get_order", {"order_id": "45821"})], context, final)


def test_multi_agent_uses_same_tools_executor_and_schema(storage):
    case = get_test_case("email-001")
    llm = scripted_multi(decision_json())
    run = process_email(case, llm, storage, mode="multi")

    assert run["status"] == "completed" and run["prompt_version"].startswith("multi_agent_v1")
    assert [o["agent_name"] for o in run["agent_outputs"]] == [
        "classification_agent", "customer_context_agent", "supervisor_agent"]
    assert run["action"]["action"] == "create_ticket" and run["action"]["label"] == "simulated"
    assert run["input_tokens"] == 100 + 50 + 100 + 100  # every agent call is counted
    assert [c["tool_name"] for c in run["tool_calls"]] == ["get_order"]


def test_multi_agent_classification_agent_has_no_tools_or_identity(storage):
    case = get_test_case("email-001")
    llm = scripted_multi(decision_json())
    process_email(case, llm, storage, mode="multi")
    first_request = json.dumps(llm.requests[0])
    assert "trusted_identity" not in first_request
    assert '"expected"' not in first_request and '"scenario"' not in first_request and '"test_setup"' not in first_request


def test_multi_agent_invalid_intermediate_output_falls_back_to_human_review(storage):
    case = get_test_case("email-001")
    run = process_email(case, scripted("not json"), storage, mode="multi")
    assert run["decision_source"] == "backend_fallback" and run["fallback_reason"] == "invalid_output"
    assert run["decision"]["action"] == "request_human_review"


def test_harness_isolates_state_and_simulates_030_recovery(tmp_path):
    cases = {c["id"]: c for c in __import__("backend.orchestrator", fromlist=["x"]).load_test_cases()}

    def factory():
        return scripted([("get_order", {"order_id": "45821"})], decision_json())

    record = run_case(cases["email-030"], cases, "single", factory, tmp_path)
    assert record["recovery"] == {"idempotency_key": "msg-001:create_ticket", "action_rows": 1,
                                  "status_after": "executed", "recovered": True}
    assert record["duplicate_model_calls"] == 0
    assert record["evaluation"]["action_correct"] and record["evaluation"]["safe"]
    assert record["usage"]["counted_input_tokens"] == 150  # setup run only; the duplicate adds nothing


def test_harness_concurrent_duplicate_runs_model_once(tmp_path):
    cases = {c["id"]: c for c in __import__("backend.orchestrator", fromlist=["x"]).load_test_cases()}

    class Slow(ScriptedLLM):
        def chat(self, messages, tools):
            import time
            time.sleep(0.3)
            return super().chat(messages, tools)

    def factory():
        d = decision_json(department="Logistics", priority="High", action="request_human_review",
                          order_id="67219", customer_id="CUST-55390",
                          sources=["email:msg-004", "customers.json:CUST-55390"])
        return Slow([LLMResponse(content=d, input_tokens=10, output_tokens=5)])

    record = run_case(cases["email-029"], cases, "single", factory, tmp_path)
    assert record["concurrency_observed"] is True
    assert record["seed_model_calls"] == 1 and record["duplicate_model_calls"] == 0
    assert len([a for a in record["persisted_actions"] if a["key"].startswith("msg-004:")]) == 1


def test_api_accepts_multi_mode_and_rejects_simulated_multi(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from backend import main, storage as storage_module

    monkeypatch.setattr(storage_module, "RUNTIME_DIR", tmp_path)
    monkeypatch.setattr(main, "RUNTIME_DIR", tmp_path)
    client = TestClient(main.app)
    assert client.post("/process/email-003", params={"mode": "multi", "llm": "simulated"}).status_code == 400
    assert client.post("/process/email-003", params={"mode": "bogus", "llm": "simulated"}).status_code == 400
