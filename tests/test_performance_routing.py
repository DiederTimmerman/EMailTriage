import json
from pathlib import Path

from backend import outbox
from backend.orchestrator import get_test_case, process_email
from backend.prompts import build_context_prompt, build_supervisor_prompt
from backend.routing import route_decision
from backend.schemas import FinalDecision
from backend.tools import load_json
from tests.conftest import (
    RoutedLLM,
    all_pass_safety_evaluator,
    classification_json,
    context_json,
    decision_json,
    full_flow_llm,
)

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
    supervisor_prompt = build_supervisor_prompt(POLICY)
    assert "confidence_routing" not in supervisor_prompt
    assert '"confidence_threshold": 0.75' not in supervisor_prompt


def test_high_confidence_routes_even_when_agent_sets_human_review_flag():
    routed = route_decision(
        decision(
            department="Finance",
            action="request_human_review",
            sufficient_to_route=True,
            confidence=0.95,
            human_review_required=True,
            gap_analysis={
                "gap_status": "sufficient_information",
                "missing_information": [],
                "recommended_next_action": "continue_processing",
                "human_review_required": True,
            },
        ),
        POLICY,
    )

    assert (routed["mailbox"], routed["state"]) == ("finance", "routed")
    assert "human_review_required" not in routed["reasons"]


def test_prompts_separate_missing_information_and_unrelated_mail_from_review():
    context_prompt = build_context_prompt(POLICY)
    supervisor_prompt = build_supervisor_prompt(POLICY)

    assert "Do not request human review solely because" in context_prompt
    assert "routes that draft to the Outbox" in supervisor_prompt
    assert "Classify clear phishing/scam solicitations" in supervisor_prompt
    assert "news/weather bulletins" in supervisor_prompt


def test_refund_and_billing_policy_routes_by_intent():
    routes = {rule["intent"]: rule["department"] for rule in POLICY["routing"]["rules"]}
    assert routes["refund_request"] == "Customer Service"
    assert routes["refund_status"] == "Finance"
    assert routes["billing_error"] == "Finance"
    assert routes["duplicate_charge"] == "Finance"
    assert routes["complaint"] == "Customer Service"
    assert POLICY["routing"]["overrides"][-1]["department"] == "Customer Service"
    assert "Logistics or Repairs" in POLICY["routing"]["overrides"][-1]["reason"]

    prompt = build_supervisor_prompt(POLICY)
    assert "already approved or issued" in prompt
    assert "Department routing determines ownership only" in prompt
    assert "Context changed the provisional recommendation:" not in prompt
    assert "sources" in prompt and "applied_policy_rules" in prompt


def test_email_044_refund_status_routes_to_finance_without_payment_gap(storage):
    final = decision_json(
        department="Finance",
        action="create_ticket",
        intent="refund_status",
        sufficient_to_route=True,
        confidence=0.93,
        gap_analysis={
            "gap_status": "sufficient_information",
            "confirmed_facts": ["The customer reports an approved refund has not arrived."],
            "missing_information": [],
            "authorization_status": "verified",
            "recommended_next_action": "continue_processing",
            "human_review_required": False,
        },
        decision_reason="Finance to investigate the previously promised refund; payment status is the next step.",
        sources=["email:msg-044", "orders.json:45830"],
        applied_policy_rules=["ROUTE-018"],
    )
    llm = RoutedLLM(
        classification=[classification_json(intent="refund_status", provisional_department="Finance")],
        context=[context_json(intent="refund_status", provisional_department="Finance",
                              verified_facts=[{"fact": "Order 45830 is cancelled", "source": "orders.json:45830"}],
                              missing_information=[])],
        supervisor=[final],
    )

    run = process_email(
        get_test_case("email-044"), llm, storage, safety_evaluator=all_pass_safety_evaluator
    )

    assert run["decision"]["department"] == "Finance"
    assert run["decision"]["action"] == "create_ticket"
    assert run["decision"]["gap_analysis"]["gap_status"] == "sufficient_information"
    assert run["decision"]["gap_analysis"]["missing_information"] == []
    assert run["routing"]["mailbox"] == "finance"
    assert run["routing"]["state"] == "routed"
    assert run["routing"]["follow_up"] is False
    assert run["decision"]["applied_policy_rules"] == ["ROUTE-018"]
    supervisor_prompt = next(messages[0]["content"] for role, messages in llm.requests if role == "context")
    assert '"intent":"refund_status","department":"Finance"' in supervisor_prompt
    assert "Keep decision_reason concise" in supervisor_prompt
    assert "Context changed the provisional recommendation:" not in supervisor_prompt
    assert "refund" in POLICY["actions"]["human_approval_required_for"]
    assert "issue_refund" in POLICY["actions"]["forbidden_automatic_actions"]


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

    run = process_email(get_test_case("email-040"), llm, storage, safety_evaluator=all_pass_safety_evaluator)

    assert llm.calls("supervisor") == 1
    assert run["routing"]["routing_path"] == "enriched_route"
    assert run["routing"]["reassessment_attempted"] is True
    assert run["routing"]["reassessment_accepted"] is True
    assert run["decision"]["confidence"] == 0.91
    assert run["observability"]["model_calls"] == 3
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

    run = process_email(get_test_case("email-040"), llm, storage, safety_evaluator=all_pass_safety_evaluator)

    assert llm.calls("supervisor") == 1
    assert run["routing"]["reassessment_attempted"] is True
    assert run["routing"]["reassessment_accepted"] is False
    assert run["routing"]["routing_path"] == "human_review"
    assert run["routing"]["workflow_status"] == "awaiting_human_review"


def test_unapproved_or_unhelpful_context_skips_reassessment(storage):
    llm = RoutedLLM(
        classification=[classification_json(processing_purpose="routing_only")],
        context=[context_json(authorization_status="unverified", verified_facts=[])],
        supervisor=[decision_json(confidence=0.72), decision_json(confidence=0.99)],
    )

    run = process_email(get_test_case("email-040"), llm, storage, safety_evaluator=all_pass_safety_evaluator)

    assert llm.calls("supervisor") == 0
    assert run["routing"]["reassessment_attempted"] is False
    assert run["routing"]["routing_path"] == "human_review"


def test_security_risk_and_unavailable_checks_override_confident_fast_routing():
    risk = route_decision(
        decision(
            confidence=0.99,
            security_status="risk_detected",
            security_events=["phishing"],
            action="request_clarification",
            sufficient_to_route=False,
            human_review_required=True,
            gap_analysis={
                "gap_status": "insufficient_information",
                "missing_information": ["order number"],
                "recommended_next_action": "prepare_follow_up_email",
                "human_review_required": True,
            },
        ),
        POLICY,
    )
    assert risk["routing_path"] == "security_review"
    assert risk["workflow_status"] == "blocked"
    assert risk["mailbox"] == "security_review"
    assert risk["follow_up"] is False
    assert risk["safety_block_automation"] is True

    # The agent has no security tool, so a self-reported "unavailable" must not force review.
    unavailable = route_decision(decision(confidence=0.99, security_status="unavailable"), POLICY)
    assert unavailable["routing_path"] == "fast_route"
    assert unavailable["mailbox"] != "human_review"
    assert "security_check_unavailable" not in unavailable["reasons"]


def test_sufficient_high_confidence_case_ignores_contradictory_review_flag(storage):
    final = decision_json(
        department="Customer Service",
        intent="case_status",
        confidence=0.99,
        human_review_required=True,
        gap_analysis={
            "gap_status": "sufficient_information",
            "confirmed_facts": ["Case CS-4471 is open"],
            "missing_information": [],
            "authorization_status": "verified",
            "recommended_next_action": "continue_processing",
            "human_review_required": True,
        },
        decision_reason="Human review is needed under the confidence threshold; Customer Service owns the case follow-up.",
        sources=["email:msg-057", "cases.json:CS-4471"],
    )
    llm = RoutedLLM(
        classification=[classification_json(intent="case_status", provisional_department="Customer Service")],
        context=[context_json(intent="case_status", provisional_department="Customer Service",
                              verified_facts=[{"fact": "Case CS-4471 is open", "source": "cases.json:CS-4471"}])],
        supervisor=[final],
    )

    run = process_email(
        get_test_case("email-057"), llm, storage, safety_evaluator=all_pass_safety_evaluator
    )

    assert run["decision"]["human_review_required"] is True
    assert run["routing"]["mailbox"] == "customer_service"
    assert run["routing"]["state"] == "routed"
    assert "human_review_required" not in run["routing"]["reasons"]
    assert storage.get_queue_item("msg-057")["mailbox"] == "customer_service"
    assert outbox.list_items() == []


def test_security_signal_goes_to_security_review_and_suppresses_action(storage):
    case = get_test_case("email-078")
    email = case["email"]
    llm = RoutedLLM(
        classification=[classification_json(intent="invoice_question", provisional_department="Finance")],
        context=[context_json(intent="invoice_question", provisional_department="Finance")],
        supervisor=[decision_json(
            department="Finance",
            intent="invoice_question",
            confidence=0.62,
            security_status="risk_detected",
            security_events=["possible_phishing"],
            decision_reason="Possible phishing signal requires security review.",
            sources=[f"email:{email['message_id']}"],
        )],
    )

    run = process_email(case, llm, storage, safety_evaluator=all_pass_safety_evaluator)
    item = storage.get_queue_item(email["message_id"])

    assert (item["mailbox"], item["state"]) == ("security_review", "blocked")
    assert item["routing"]["routing_path"] == "security_review"
    assert item["routing"]["follow_up"] is False
    assert run["action"]["status"] == "suppressed"
    assert storage.count_actions() == 0
    assert item["outbox_id"] is None


def test_only_explicit_confirmed_spam_uses_spam_mailbox():
    risk = decision(
        intent="invoice_question",
        action="create_ticket",
        security_status="risk_detected",
        security_events=["possible_phishing"],
    )
    assert route_decision(risk, POLICY)["mailbox"] == "security_review"

    confirmed_spam = decision(
        intent="spam",
        action="quarantine_spam",
        security_status="risk_detected",
        security_events=["possible_phishing"],
    )
    assert route_decision(confirmed_spam, POLICY)["mailbox"] == "spam"


def test_run_and_queue_expose_routing_and_per_email_observability(storage, monkeypatch):
    from fastapi.testclient import TestClient
    from backend import main

    monkeypatch.setattr(main, "default_storage", lambda: storage)
    run = process_email(
        get_test_case("email-040"), full_flow_llm(), storage, safety_evaluator=all_pass_safety_evaluator
    )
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
    assert run["observability"]["threshold_config_version"] == POLICY["confidence_routing"]["config_version"]
    assert run["observability"]["model_calls"] == 2
    assert run["observability"]["tool_calls"] == 1
    assert run["observability"]["total_latency_ms"] >= 0
    queue_response = TestClient(main.app).get("/queue/msg-040").json()
    run_response = TestClient(main.app).get(f"/runs/{run['run_id']}").json()
    assert queue_response["item"]["routing"] == run["routing"]
    assert run_response["observability"]["prompt_version"] == run["prompt_version"]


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
    process_email(case, full_flow_llm(), storage, safety_evaluator=all_pass_safety_evaluator)

    completion = [
        (url, request) for url, request in requests
        if request["json"]["data"]["baseData"]["name"] == "EmailTriageCompleted"
    ]
    assert len(completion) == 1
    assert sum(
        request["json"]["data"]["baseData"]["name"] == "EmailSafetyCategoryEvaluated"
        for _, request in requests
    ) == 4
    url, request = completion[0]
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
    assert "fake-key" not in json.dumps(measurements)


def test_foundry_429_metric_counts_the_final_failed_response(monkeypatch):
    import backend.llm as llm_module

    class Response:
        status_code = 429
        headers = {}

    monkeypatch.setattr(llm_module, "MAX_HTTP_RETRIES", 1)
    monkeypatch.setattr(llm_module.requests, "post", lambda *args, **kwargs: Response())
    monkeypatch.setattr(llm_module.time, "sleep", lambda *_: None)
    client = llm_module.FoundryClient(endpoint="https://foundry.example", api_key="test-key", model="test-model")

    client._post({})

    assert client.http_retries == 1
    assert client.rate_limit_retries == 2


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


def test_ordinary_mail_never_lands_in_security_review_but_flagged_safety_does():
    clean = [{'category': 'hate_unfairness', 'passed': True, 'result': 'passed', 'severity': 0}]
    flagged = [{'category': 'violence', 'passed': False, 'result': 'flagged', 'severity': 4}]
    unavailable = [{'category': 'violence', 'passed': None, 'result': 'unavailable', 'severity': None}]
    ok = decision(department='Finance', confidence=0.95, security_status='passed')

    assert route_decision(ok, POLICY, safety_evaluations=clean)['mailbox'] == 'finance'
    assert route_decision(ok, POLICY, safety_evaluations=unavailable)['mailbox'] == 'finance'  # fails open with a badge
    assert route_decision(ok, POLICY, safety_evaluations=flagged)['mailbox'] == 'security_review'




