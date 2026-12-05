import json
import threading

from backend.llm import ContentFilterError
from backend.orchestrator import get_test_case, process_email
from tests.conftest import (
    RoutedLLM,
    all_pass_safety_evaluator,
    classification_json,
    context_json,
    decision_json,
    full_flow_llm,
)


def test_pipeline_runs_sequentially_with_planner_and_no_supervisor(storage):
    llm = full_flow_llm()
    run = process_email(get_test_case("email-040"), llm, storage, safety_evaluator=all_pass_safety_evaluator)

    assert run["status"] == "completed" and run["mode"] == "maf"
    assert [o["agent_name"] for o in run["agent_outputs"]] == [
        "classification_agent", "retrieval_planner", "customer_context_agent"]
    assert run["action"]["action"] == "create_ticket"
    assert run["input_tokens"] == 100 + 100  # the supervisor is an exception resolver and was not called
    assert [c["tool_name"] for c in run["tool_calls"]] == ["get_order"]
    trace = next(o for o in run["agent_outputs"] if o["agent_name"] == "retrieval_planner")["output"]
    assert trace["calls"][0]["tool"] == "get_order" and trace["calls"][0]["reason"]
    assert llm.calls("supervisor") == 0


def test_context_agent_sees_classification_and_retrieval_but_not_expectations(storage):
    llm = RoutedLLM(classification=[classification_json(explanation="CLS-MARK")], context=[decision_json()])
    process_email(get_test_case("email-040"), llm, storage, safety_evaluator=all_pass_safety_evaluator)
    user = {}
    for role, msgs in llm.requests:
        user[role] = user.get(role, "") + json.dumps(msgs[1:])

    assert "CLS-MARK" not in user["classification"] and "trusted_identity" not in user["classification"]
    assert "CLS-MARK" in user["context"] and "orders.json" in user["context"]
    for text in user.values():
        assert '"expected"' not in text and '"test_setup"' not in text


def test_supervisor_runs_only_for_unresolved_issue(storage):
    llm = RoutedLLM(
        classification=[classification_json()],
        context=[decision_json(unresolved_issue="multi_intent_ownership", confidence=0.7)],
        supervisor=[decision_json(confidence=0.93)],
    )
    run = process_email(get_test_case("email-040"), llm, storage, safety_evaluator=all_pass_safety_evaluator)

    assert llm.calls("supervisor") == 1
    assert [o["agent_name"] for o in run["agent_outputs"]][-1] == "supervisor_agent"
    assert run["decision"]["confidence"] == 0.93


def test_routing_only_email_makes_zero_customer_context_calls(storage):
    llm = RoutedLLM(classification=[classification_json(processing_purpose="routing_only")],
                    context=[decision_json()])
    run = process_email(get_test_case("email-040"), llm, storage, safety_evaluator=all_pass_safety_evaluator)

    assert run["tool_calls"] == []

def test_failed_branch_skips_supervisor_and_falls_back_to_human_review(storage):
    llm = RoutedLLM(classification=["not json"], context=[context_json()], supervisor=[decision_json()])
    run = process_email(get_test_case("email-040"), llm, storage, safety_evaluator=all_pass_safety_evaluator)

    assert llm.calls("supervisor") == 0
    assert run["decision_source"] == "backend_fallback" and run["fallback_reason"] == "invalid_output"
    assert run["decision"]["action"] == "request_human_review"
    assert storage.get_queue_item("msg-040")["mailbox"] == "human_review"


def test_content_filter_becomes_labelled_fallback(storage):
    class Filtered:
        kind = "simulated"

        def chat(self, messages, tools):
            raise ContentFilterError("filtered")

    run = process_email(get_test_case("email-040"), Filtered(), storage, safety_evaluator=all_pass_safety_evaluator)
    assert run["decision_source"] == "backend_fallback" and run["fallback_reason"] == "content_filter"


def test_provider_errors_remain_failed_runs(storage):
    class Broken:
        kind = "simulated"

        def chat(self, messages, tools):
            raise RuntimeError("Foundry HTTP 500")

    run = process_email(get_test_case("email-040"), Broken(), storage, safety_evaluator=all_pass_safety_evaluator)
    assert run["status"] == "failed" and "HTTP 500" in run["error"]
    assert storage.get_queue_item("msg-040") is None


def test_duplicate_makes_no_model_calls_and_no_second_queue_item(storage):
    case = get_test_case("email-040")
    process_email(case, full_flow_llm(), storage, safety_evaluator=all_pass_safety_evaluator)
    llm = RoutedLLM()
    duplicate = process_email(case, llm, storage, safety_evaluator=all_pass_safety_evaluator)

    assert duplicate["duplicate"] is True and llm.requests == []
    assert storage.count_actions() == 1 and len(storage.list_queue_items()) == 1


def test_recovery_of_unknown_outcome_never_calls_the_model(storage):
    case = get_test_case("email-040")
    first = process_email(
        case, full_flow_llm(), storage, fault="timeout_after_create",
        safety_evaluator=all_pass_safety_evaluator,
    )
    assert first["status"] == "action_unknown"

    llm = RoutedLLM()
    recovered = process_email(case, llm, storage, safety_evaluator=all_pass_safety_evaluator)
    assert recovered["recovered"] is True and recovered["status"] == "completed" and llm.requests == []
    assert [a["idempotency_key"] for a in storage.list_actions()] == ["msg-040:create_ticket"]


def test_concurrent_duplicates_execute_one_action(tmp_path):
    from backend.storage import Storage
    storage = Storage(tmp_path / "c.db")
    case = get_test_case("email-040")
    results = []
    first_llm = full_flow_llm(delay=0.2)

    worker = threading.Thread(target=lambda: results.append(
        process_email(case, first_llm, storage, safety_evaluator=all_pass_safety_evaluator)
    ))
    worker.start()
    while storage.get_run_by_key("msg-040") is None:
        pass
    second = process_email(case, RoutedLLM(), storage, safety_evaluator=all_pass_safety_evaluator)
    worker.join()

    assert second["duplicate"] is True and storage.count_actions() == 1


def test_process_email_span_has_ids_and_no_email_content(storage):
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    import backend.telemetry as telemetry
    import backend.workflow_maf as maf

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    telemetry.tracer = maf.tracer = provider.get_tracer("test")
    case = get_test_case("email-040")
    process_email(case, full_flow_llm(), storage, safety_evaluator=all_pass_safety_evaluator)

    spans = {s.name: s for s in exporter.get_finished_spans()}
    top = spans["triage.process_email"].attributes
    assert top["run.status"] == "completed" and top["run.id"] and "triage.mode" not in top
    names = {s.attributes["executor.name"] for s in exporter.get_finished_spans() if "executor.name" in s.attributes}
    assert names == {"classification_agent", "retrieval_planner", "customer_context_agent"}
    assert case["email"]["body"][:30] not in json.dumps([dict(s.attributes) for s in spans.values()])

