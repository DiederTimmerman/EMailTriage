import json

from backend.decision_gate import ScriptedGate
from backend.orchestrator import get_test_case, process_email
from tests.test_audit import scripted_multi
from tests.test_gate import NoCallLLM, answers
from tests.conftest import decision_json, scripted


def test_maf_matches_multi_flow(storage):
    llm = scripted_multi(decision_json())
    run = process_email(get_test_case("email-001"), llm, storage, mode="maf")

    assert run["status"] == "completed" and run["mode"] == "maf"
    assert [o["agent_name"] for o in run["agent_outputs"]] == [
        "classification_agent", "customer_context_agent", "supervisor_agent"]
    assert run["action"]["action"] == "create_ticket"
    assert run["input_tokens"] == 100 + 50 + 100 + 100
    assert [c["tool_name"] for c in run["tool_calls"]] == ["get_order"]


def test_maf_invalid_output_falls_back_to_human_review(storage):
    run = process_email(get_test_case("email-001"), scripted("not json"), storage, mode="maf")
    assert run["decision_source"] == "backend_fallback" and run["fallback_reason"] == "invalid_output"
    assert run["decision"]["action"] == "request_human_review"


def test_maf_gate_fast_path_skips_agents(storage):
    gate = ScriptedGate([answers("None", "Low", spam=0.99)])
    run = process_email(get_test_case("email-006"), NoCallLLM([]), storage, mode="maf", gate=gate)
    assert run["decision"]["action"] == "quarantine_spam"
    assert [o["agent_name"] for o in run["agent_outputs"]] == ["decision_gate"]


def test_maf_duplicate_makes_no_model_calls(storage):
    process_email(get_test_case("email-001"), scripted_multi(decision_json()), storage, mode="maf")
    duplicate = process_email(get_test_case("email-026"), NoCallLLM([]), storage, mode="maf")
    assert duplicate["duplicate"] is True


def test_process_email_span_has_ids_and_no_email_content(storage):
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    import backend.telemetry as telemetry

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    telemetry.tracer = provider.get_tracer("test")
    case = get_test_case("email-001")
    process_email(case, scripted_multi(decision_json()), storage, mode="multi")

    spans = {s.name: s for s in exporter.get_finished_spans()}
    top = spans["triage.process_email"].attributes
    assert top["triage.mode"] == "multi" and top["run.status"] == "completed" and top["run.id"]
    assert sum(1 for s in exporter.get_finished_spans() if s.name == "llm.chat") == 4
    assert case["email"]["body"][:30] not in json.dumps([dict(s.attributes) for s in spans.values()])


def test_maf_spans_have_no_email_content(storage):
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    import backend.workflow_maf as maf

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    maf.tracer = provider.get_tracer("test")
    case = get_test_case("email-001")
    process_email(case, scripted_multi(decision_json()), storage, mode="maf")

    spans = exporter.get_finished_spans()
    names = [s.attributes["executor.name"] for s in spans]
    assert names == ["classification_agent", "customer_context_agent", "supervisor_agent"]
    assert case["email"]["body"][:30] not in json.dumps([dict(s.attributes) for s in spans])
