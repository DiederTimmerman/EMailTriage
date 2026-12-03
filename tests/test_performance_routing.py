import json
from pathlib import Path

from backend.orchestrator import get_test_case, process_email
from backend.routing import route_decision
from backend.schemas import FinalDecision
from backend.tools import load_json
from tests.conftest import RoutedLLM, classification_json, context_json, decision_json, full_flow_llm

POLICY = load_json("policies.json")


def decision(**overrides) -> FinalDecision:
    return FinalDecision.model_validate(json.loads(decision_json(**overrides)))


def test_configured_threshold_boundaries_choose_the_expected_path():
    assert route_decision(decision(confidence=0.85), POLICY)["routing_path"] == "fast_route"
    medium = route_decision(decision(confidence=0.60), POLICY)
    assert medium["mailbox"] == "human_review"
    assert medium["routing_path"] == "human_review"
    assert "medium_confidence_unresolved" in medium["reasons"]
    below = route_decision(decision(confidence=0.599), POLICY)
    assert below["mailbox"] == "human_review" and "low_confidence" in below["reasons"]


def test_medium_confidence_uses_one_approved_context_reassessment(storage):
    llm = RoutedLLM(
        classification=[classification_json()],
        context=[context_json()],
        supervisor=[
            decision_json(confidence=0.72),
            decision_json(confidence=0.91),
            decision_json(confidence=0.99),
        ],
    )

    run = process_email(get_test_case("email-040"), llm, storage)

    assert llm.calls("supervisor") == 2
    assert run["routing"]["routing_path"] == "enriched_route"
    assert run["routing"]["reassessment_attempted"] is True
    assert run["routing"]["reassessment_accepted"] is True
    assert run["decision"]["confidence"] == 0.91
    assert run["observability"]["model_calls"] == 4
    assert storage.get_queue_item("msg-040")["routing"]["workflow_status"] == "routed"


def test_medium_reassessment_that_does_not_resolve_uncertainty_stays_in_review(storage):
    llm = RoutedLLM(
        classification=[classification_json()],
        context=[context_json()],
        supervisor=[
            decision_json(confidence=0.72),
            decision_json(confidence=0.84),
            decision_json(confidence=0.99),
        ],
    )

    run = process_email(get_test_case("email-040"), llm, storage)

    assert llm.calls("supervisor") == 2
    assert run["routing"]["reassessment_attempted"] is True
    assert run["routing"]["reassessment_accepted"] is False
    assert run["routing"]["routing_path"] == "human_review"
    assert run["routing"]["workflow_status"] == "awaiting_human_review"


def test_security_risk_and_unavailable_checks_override_confident_fast_routing():
    risk = route_decision(
        decision(confidence=0.99, security_status="risk_detected", security_events=["phishing"]),
        POLICY,
    )
    assert risk["routing_path"] == "security_review"
    assert risk["workflow_status"] == "blocked"
    assert risk["mailbox"] == "human_review"

    unavailable = route_decision(decision(confidence=0.99, security_status="unavailable"), POLICY)
    assert unavailable["routing_path"] == "security_review"
    assert unavailable["mailbox"] == "human_review"
    assert "security_check_unavailable" in unavailable["reasons"]


def test_run_and_queue_expose_routing_and_per_email_observability(storage):
    run = process_email(get_test_case("email-040"), full_flow_llm(), storage)
    queue = storage.get_queue_item("msg-040")

    assert run["routing"]["department_confidence"] == 0.93
    assert run["routing"]["score_type"] == "agent_self_reported_confidence"
    assert run["routing"]["processing_purpose"] == "routing_only"
    assert run["routing"]["security_status"] == "passed"
    assert run["routing"]["workflow_status"] == "routed"
    assert queue["routing"] == run["routing"]
    assert run["observability"]["model_version"] == "simulated"
    assert run["observability"]["prompt_version"] == run["prompt_version"]
    assert run["observability"]["policy_version"] == run["policy_version"]
    assert run["observability"]["model_calls"] == 4
    assert run["observability"]["tool_calls"] == 1
    assert run["observability"]["total_latency_ms"] >= 0


def test_application_insights_event_contains_only_numeric_measurements(storage, monkeypatch):
    import backend.telemetry as telemetry

    monkeypatch.setenv(
        "APPLICATIONINSIGHTS_CONNECTION_STRING",
        "InstrumentationKey=fake-key;IngestionEndpoint=https://example.invalid/",
    )
    requests = []

    class Response:
        def raise_for_status(self):
            pass

    def post(url, **kwargs):
        requests.append((url, kwargs))
        return Response()

    monkeypatch.setattr(telemetry.requests, "post", post)
    case = get_test_case("email-040")
    process_email(case, full_flow_llm(), storage)

    assert len(requests) == 1
    url, request = requests[0]
    assert url == "https://example.invalid/v2/track"
    event = request["json"]["data"]["baseData"]
    assert event["name"] == "EmailTriageCompleted"
    measurements = event["measurements"]
    assert {
        "gate_latency_ms", "context_latency_ms", "supervisor_latency_ms", "llm_calls",
        "input_tokens", "output_tokens", "retry_count", "429_count",
    } <= measurements.keys()
    assert all(isinstance(value, (int, float)) for value in measurements.values())
    serialized = json.dumps(request["json"])
    assert case["email"]["body"] not in serialized
    assert "fake-key" not in serialized


def test_workbook_is_valid_and_contains_the_required_queries():
    path = Path(__file__).resolve().parents[1] / "docs" / "email-triage-observability.workbook.json"
    workbook = json.loads(path.read_text(encoding="utf-8"))
    queries = [item["content"].get("query", "") for item in workbook["items"]]
    all_queries = "\n".join(queries)

    assert workbook["version"] == "Notebook/1.0"
    assert "Gate_P50 = percentile(Gate, 50)" in all_queries
    assert 'TotalLLMCalls = sum(tolong(Measurements["llm_calls"]))' in all_queries
    assert 'Errors429 = sum(tolong(Measurements["429_count"]))' in all_queries
    assert '| render barchart' in all_queries
    assert "InputTokens = sum(tolong(Measurements[\"input_tokens\"]))" in all_queries
