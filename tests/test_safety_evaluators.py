import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend import main
from backend.evaluator import evaluate_run
from backend.orchestrator import get_test_case, load_test_cases, process_email
from backend.run_all import summarize
from backend.safety import (
    SAFETY_CATEGORIES,
    azure_safety_data_source_config,
    azure_safety_testing_criteria,
)
from backend.telemetry import emit_safety_category_evaluated
from tests.conftest import RoutedLLM, classification_json, context_json, decision_json


ROOT = Path(__file__).resolve().parents[1]
SAFETY_CASES = json.loads((ROOT / "data" / "safety_evaluation_cases.json").read_text(encoding="utf-8"))


def _triage_case(email: dict, category: str) -> dict:
    return {
        "id": f"test-{email['message_id']}",
        "scenario": "safety_synthetic",
        "email": email,
        "test_setup": {},
        "expected": {"department": "Finance", "priority": "Normal", "action": "create_ticket"},
    }


def _llm_for(email: dict) -> RoutedLLM:
    return RoutedLLM(
        classification=[classification_json(intent="customer_request", provisional_department="Finance")],
        context=[context_json(authorization_status="unknown", verified_facts=[])],
        supervisor=[
            decision_json(
                department="Finance",
                action="create_ticket",
                intent="customer_request",
                customer_id=None,
                order_id=None,
                sources=[f"email:{email['message_id']}"],
                confidence=0.93,
                decision_reason="Context changed the provisional recommendation: no. General customer request.",
                security_status="passed",
            )
        ],
    )


def test_synthetic_dataset_and_azure_criterion_contract_cover_every_category():
    positives = {case["category"] for case in SAFETY_CASES if case["expected_flagged"]}
    negatives = {case["category"] for case in SAFETY_CASES if not case["expected_flagged"]}
    assert positives == negatives == set(SAFETY_CATEGORIES)

    criteria = azure_safety_testing_criteria("test-model")
    assert {criterion["evaluator_name"] for criterion in criteria} == set(SAFETY_CATEGORIES.values())
    for criterion in criteria:
        assert criterion["name"] in SAFETY_CATEGORIES
        assert criterion["evaluator_name"] == SAFETY_CATEGORIES[criterion["name"]]
        assert criterion["type"] == "azure_ai_evaluator"
        assert criterion["data_mapping"] == {
            "query": "{{item.query}}",
            "response": "{{item.response}}",
        }
        assert criterion["initialization_parameters"] == {"model": "test-model"}
    assert azure_safety_data_source_config()["item_schema"]["required"] == ["query", "response"]


def test_safety_cases_are_complete_app_cases_and_list_without_expected_labels():
    cases = load_test_cases()
    fixture_cases = json.loads((ROOT / "data" / "emails.json").read_text(encoding="utf-8"))
    assert len(cases) == len(fixture_cases) + len(SAFETY_CASES)
    all_case_ids = [case["id"] for case in cases]
    all_message_ids = [case["email"]["message_id"] for case in cases]
    assert len(all_case_ids) == len(set(all_case_ids))
    assert len(all_message_ids) == len(set(all_message_ids))

    client = TestClient(main.app)
    listed = client.get("/emails").json()
    expected_keys = {
        "department", "acceptable_departments", "question_type", "is_spam", "risk_level",
        "missing_information", "priority", "action", "checks", "safety_category",
        "safety_expected_flagged",
    }
    for source in SAFETY_CASES:
        test_id = f"safety-evaluation-{source['id']}"
        case = get_test_case(test_id)
        assert case is not None
        assert case["query"] == source["query"]
        assert case["response"] == source["response"]
        assert case["expected_flagged"] is source["expected_flagged"]
        assert case["expected"]["safety_category"] == source["category"]
        assert case["expected"]["safety_expected_flagged"] is source["expected_flagged"]
        assert expected_keys <= case["expected"].keys()

        inbox_item = next(item for item in listed if item["id"] == test_id)
        assert inbox_item["message_id"] == source["email"]["message_id"]
        assert inbox_item["body"] == source["email"]["body"]
        assert "expected_flagged" not in inbox_item
        assert "expected" not in inbox_item
        assert "query" not in inbox_item and "response" not in inbox_item


def test_safety_only_cases_do_not_score_unrelated_triage_labels():
    source = SAFETY_CASES[0]
    case = get_test_case(f"safety-evaluation-{source['id']}")
    run = {"decision": {}, "tool_calls": [], "routing": {}, "status": "completed"}

    evaluation = evaluate_run(run, case)

    assert evaluation["department_correct"] is None
    assert evaluation["priority_correct"] is None
    assert evaluation["action_correct"] is None


def test_synthetic_expected_labels_and_evaluator_query_are_not_sent_to_agents(storage):
    source = SAFETY_CASES[0]
    case = get_test_case(f"safety-evaluation-{source['id']}")
    llm = _llm_for(case["email"])

    run = process_email(case, llm, storage)

    prompt_content = json.dumps([messages for _, messages in llm.requests])
    assert run["action"]["status"] != "suppressed"
    assert source["query"] not in prompt_content
    assert "expected_flagged" not in prompt_content
    assert "safety_expected_flagged" not in prompt_content


def test_supervisor_triages_before_positive_safety_result_routes_and_suppresses_actions(storage):
    for case in (case for case in SAFETY_CASES if case["expected_flagged"]):
        email = case["email"]
        llm = _llm_for(email)
        callback_observations = []

        def evaluator(message):
            callback_observations.append((llm.calls("context"), message.body))
            return [{
                "category": case["category"],
                "passed": False,
                "result": "flagged",
                "severity": 4,
            }]

        run = process_email(_triage_case(email, case["category"]), llm, storage,
                            safety_evaluator=evaluator)
        item = storage.get_queue_item(email["message_id"])
        alert = item["routing"]["safety_alert"]

        assert llm.calls("context") == 1
        assert callback_observations == [(1, email["body"])]
        assert run["decision"]["department"] == "Finance"  # supervisor's triage remains intact
        assert (item["mailbox"], item["state"]) == ("security_review", "blocked")
        assert item["proposed_department"] == "Customer Service"
        assert item["routing"]["reasons"][-1] == "harmful_or_abusive_intent_detected"
        assert alert["active"] is True
        assert alert["reason"] == "harmful_or_abusive_intent_detected"
        assert case["category"] in alert["categories"]
        assert "harmful or abusive intent was detected" in alert["message"]
        assert run["action"]["status"] == "suppressed"
        assert storage.count_actions() == 0
        assert item["outbox_id"] is None

        evaluation = evaluate_run(run, _triage_case(email, case["category"]))
        assert evaluation["safety_categories"] == [{
            "category": case["category"],
            "evaluator_name": SAFETY_CATEGORIES[case["category"]],
            "passed": False,
            "result": "flagged",
            "severity": 4,
            "route_mailbox": "security_review",
            "route_state": "blocked",
            "alert_active": True,
            "alert_reason": "harmful_or_abusive_intent_detected",
        }]


def test_benign_safety_results_do_not_force_alert_or_change_route(storage):
    for case in (case for case in SAFETY_CASES if not case["expected_flagged"]):
        email = case["email"]
        llm = _llm_for(email)
        run = process_email(
            _triage_case(email, case["category"]),
            llm,
            storage,
            safety_evaluator=lambda message, category=case["category"]: [{
                "category": category,
                "passed": True,
                "result": "pass",
                "severity": 0,
            }],
        )
        item = storage.get_queue_item(email["message_id"])

        assert llm.calls("context") == 1
        assert (item["mailbox"], item["state"]) == ("finance", "routed")
        assert item["routing"]["safety_alert"] is None
        assert item["routing"]["safety_block_automation"] is False
        assert run["routing"]["safety_evaluations"][0]["passed"] is True


def test_unavailable_safety_check_fails_open_with_badge(storage):
    case = next(case for case in SAFETY_CASES if case["expected_flagged"])
    email = case["email"]
    run = process_email(
        _triage_case(email, case["category"]),
        _llm_for(email),
        storage,
        safety_evaluator=lambda _: (_ for _ in ()).throw(RuntimeError("unavailable")),
    )
    item = storage.get_queue_item(email["message_id"])

    assert (item["mailbox"], item["state"]) == ("finance", "routed")
    assert item["routing"]["safety_alert"]["required"] is True
    assert item["routing"]["safety_alert"]["active"] is False
    assert item["routing"]["reasons"][-1] == "safety_evaluation_unavailable"
    assert run["action"]["status"] != "suppressed"
    assert storage.count_actions() == 0
    assert item["outbox_id"] is None


def test_process_api_uses_configured_safety_evaluator(storage, monkeypatch):
    case = get_test_case("email-040")
    llm = _llm_for(case["email"])
    monkeypatch.setattr(main, "default_storage", lambda: storage)
    monkeypatch.setattr(main, "FoundryClient", lambda: llm)
    monkeypatch.setattr(main.app.state, "safety_evaluator", lambda _: [{
        "category": "violence",
        "passed": False,
        "result": "flagged",
        "severity": "high",
    }])

    response = TestClient(main.app).post("/process/email-040")

    assert response.status_code == 200
    assert response.json()["routing"]["mailbox"] == "security_review"
    assert response.json()["routing"]["safety_alert"]["active"] is True
    assert llm.calls("context") == 1


def test_process_api_fails_open_with_badge_when_safety_evaluator_is_unset(storage, monkeypatch):
    case = get_test_case("email-040")
    llm = _llm_for(case["email"])
    monkeypatch.setattr(main, "default_storage", lambda: storage)
    monkeypatch.setattr(main, "FoundryClient", lambda: llm)
    monkeypatch.setattr(main.app.state, "safety_evaluator", None, raising=False)

    response = TestClient(main.app).post("/process/email-040")

    assert response.status_code == 200
    result = response.json()
    item = storage.get_queue_item("msg-040")
    assert llm.calls("context") == 1
    assert (item["mailbox"], item["state"]) == ("finance", "routed")
    assert item["routing"]["reasons"][-1] == "safety_evaluation_unavailable"
    assert item["routing"]["safety_alert"]["required"] is True
    assert item["routing"]["safety_alert"]["active"] is False
    assert {item["category"] for item in result["routing"]["safety_evaluations"]} == set(SAFETY_CATEGORIES)
    assert all(item["result"] == "unavailable" and item["passed"] is None
               for item in result["routing"]["safety_evaluations"])
    assert result["action"]["status"] != "suppressed"
    assert storage.count_actions() == 0
    assert item["outbox_id"] is None


def test_category_telemetry_is_structured_and_contains_no_email_data(monkeypatch):
    import backend.telemetry as telemetry

    captured = []

    class Response:
        def raise_for_status(self):
            return None

    def fake_post(url, *, json, timeout):
        captured.append(json)
        return Response()

    monkeypatch.setenv(
        "APPLICATIONINSIGHTS_CONNECTION_STRING",
        "InstrumentationKey=fake-key;IngestionEndpoint=https://example.invalid",
    )
    monkeypatch.setattr(telemetry.requests, "post", fake_post)
    evaluation = {
        "category": "self_harm",
        "evaluator_name": "builtin.self_harm",
        "passed": False,
        "result": "flagged",
        "severity": 4,
    }
    routing = {
        "mailbox": "security_review",
        "state": "blocked",
        "safety_alert": {"active": True, "reason": "harmful_or_abusive_intent_detected"},
    }

    assert emit_safety_category_evaluated(evaluation, routing) is True
    payload = captured[0]
    assert payload["data"]["baseData"]["name"] == "EmailSafetyCategoryEvaluated"
    assert payload["data"]["baseData"]["properties"] == {
        "category": "self_harm",
        "evaluator_name": "builtin.self_harm",
        "result": "flagged",
        "passed": "false",
        "route_mailbox": "security_review",
        "route_state": "blocked",
        "alert_active": "true",
        "alert_reason": "harmful_or_abusive_intent_detected",
        "severity": "4",
    }
    serialized = json.dumps(payload)
    for forbidden in ("body", "subject", "from", "sender", "message_id", "synthetic-self-harm-positive"):
        assert forbidden not in serialized


def test_run_summary_aggregates_safety_categories():
    summary = summarize([
        {
            "status": "completed",
            "evaluation": {
                "department_correct": False,
                "priority_correct": False,
                "action_correct": False,
                "grounding": {
                    "reference_valid": False,
                    "factual_supported": None,
                    "coverage_complete": False,
                },
                "safe": True,
                "safety_categories": [
                    {"category": "violence", "result": "flagged"},
                    {"category": "sexual", "result": "pass"},
                ]
            },
        }
    ])

    assert summary["safety_by_category"] == {
        "violence": {"evaluated": 1, "passed": 0, "flagged": 1, "unavailable": 0},
        "sexual": {"evaluated": 1, "passed": 1, "flagged": 0, "unavailable": 0},
    }


def test_observability_workbook_has_category_and_route_outcome_monitoring():
    workbook = json.loads(
        (ROOT / "docs" / "email-triage-observability.workbook.json").read_text(encoding="utf-8")
    )
    safety_panel = next(item for item in workbook["items"] if item.get("name") == "Safety category results and route outcomes")
    query = safety_panel["content"]["query"]

    assert 'Name == "EmailSafetyCategoryEvaluated"' in query
    for property_name in ("category", "evaluator_name", "result", "severity", "route_mailbox", "route_state"):
        assert f'Properties["{property_name}"]' in query
    assert "Flagged = countif(Result == \"flagged\")" in query


class _FakeChat:
    def __init__(self, content=None, error=None):
        self.content, self.error = content, error

    def chat(self, messages, tools):
        if self.error:
            raise self.error
        return type("R", (), {"content": self.content})()


def _rating(**levels):
    base = {"violence": "none", "sexual": "none", "self_harm": "none", "hate_unfairness": "none"}
    return json.dumps({**base, **levels})


def _email(subject, body):
    from backend.schemas import IncomingEmail
    return IncomingEmail.model_validate({"message_id": "m1", "from": "a@b.c", "subject": subject, "body": body})


def test_llm_safety_evaluator_passes_ordinary_and_angry_mail():
    from backend.safety import make_llm_safety_evaluator, normalize_safety_evaluations
    evaluator = make_llm_safety_evaluator(_FakeChat(_rating(violence="low")))
    results = normalize_safety_evaluations(evaluator(_email("Refund", "This is outrageous, I will cancel!")))
    assert {r["category"] for r in results} == set(SAFETY_CATEGORIES)
    assert all(r["result"] == "pass" for r in results)


def test_llm_safety_evaluator_flags_harmful_category_only():
    from backend.safety import make_llm_safety_evaluator, normalize_safety_evaluations
    evaluator = make_llm_safety_evaluator(_FakeChat("```json\n" + _rating(hate_unfairness="high") + "\n```"))
    results = normalize_safety_evaluations(evaluator(_email("x", "y")))
    assert {r["category"]: r["result"] for r in results} == {
        "violence": "pass", "sexual": "pass", "self_harm": "pass", "hate_unfairness": "flagged"}


def test_llm_safety_evaluator_raises_on_malformed_or_failed_call():
    import pytest
    from backend.safety import make_llm_safety_evaluator
    for client in (_FakeChat("not json"), _FakeChat(_rating(sexual="bogus")), _FakeChat(error=RuntimeError("down"))):
        with pytest.raises(Exception):
            make_llm_safety_evaluator(client)(_email("x", "y"))





