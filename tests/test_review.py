import json

import pytest
from fastapi.testclient import TestClient

from backend import main, outbox, review
from backend.orchestrator import get_test_case, process_email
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
GAP = {"gap_status": "insufficient_information", "confirmed_facts": [],
       "missing_information": ["order number", "customer identification"],
       "recommended_next_action": "prepare_follow_up_email", "human_review_required": True}


def decision(**overrides) -> FinalDecision:
    return FinalDecision.model_validate(json.loads(decision_json(**overrides)))


def incomplete_run(storage, **overrides):
    """email-091 has no identifiers: the supervisor asks for the missing information."""
    final = decision_json(department="Customer Service", action="request_clarification", intent="order_status",
                          sufficient_to_route=False, customer_id=None, order_id=None, confidence=0.9,
                          gap_analysis=GAP, human_review_required=True, **overrides)
    llm = RoutedLLM(classification=[classification_json(intent="order_status",
                                                        provisional_department="Customer Service")],
                    context=[context_json(authorization_status="unverified", verified_facts=[])],
                    supervisor=[final])
    return process_email(
        get_test_case("email-091"), llm, storage, safety_evaluator=all_pass_safety_evaluator
    )


def test_routing_confident_decisions_go_to_department_inbox():
    for department, mailbox in {"Finance": "finance", "Repairs": "repairs", "Sales": "sales", "HR": "hr",
                                "IT": "it", "Logistics": "logistics", "Customer Service": "customer_service"}.items():
        routed = route_decision(decision(department=department), POLICY)
        assert (routed["mailbox"], routed["state"]) == (mailbox, "routed")


def test_routing_spam_irrelevant_and_low_confidence():
    spam = decision(department="None", action="quarantine_spam", intent="spam")
    assert route_decision(spam, POLICY)["mailbox"] == "spam"
    assert route_decision(decision(department="None", action="forward_compliment"), POLICY)["mailbox"] == "irrelevant"
    low = route_decision(decision(confidence=0.59), POLICY)
    assert low["mailbox"] == "human_review" and "low_confidence" in low["reasons"]


def test_confident_email_is_routed_without_human_review(storage):
    run = process_email(
        get_test_case("email-040"), full_flow_llm(), storage, safety_evaluator=all_pass_safety_evaluator
    )
    item = storage.get_queue_item("msg-040")

    assert run["status"] == "completed"
    assert (item["mailbox"], item["state"], item["proposed_department"]) == ("finance", "routed", "Finance")
    assert outbox.list_items() == []


def test_missing_information_creates_outbox_draft_for_approval(storage):
    incomplete_run(storage)
    item = storage.get_queue_item("msg-091")
    draft = outbox.get_item(item["outbox_id"])

    assert (item["mailbox"], item["state"]) == ("outbox", "follow_up_draft_ready")
    assert "missing_information" in item["reasons"]
    assert "human_review_required" not in item["reasons"]
    assert draft["status"] == "draft_awaiting_approval" and draft["to"] == "j.peters88@example.com"
    assert "order number" in draft["body"].lower()
    assert "CUST-" not in draft["body"]  # never invents identifiers the customer did not write
    assert json.loads(outbox.OUTBOX_PATH.read_text(encoding="utf-8"))[0]["outbox_id"] == draft["outbox_id"]


def test_follow_up_is_sent_only_after_approval_and_is_simulated(storage):
    incomplete_run(storage)
    outbox_id = storage.get_queue_item("msg-091")["outbox_id"]
    review.edit_outbox(outbox_id, "Your order question", "Please share your order number.")
    sent = review.approve_outbox(storage, outbox_id)
    item = storage.get_queue_item("msg-091")

    assert sent["status"] == "sent" and sent["delivery"] == "simulated"
    assert sent["body"] == "Please share your order number."
    assert (item["mailbox"], item["state"]) == ("follow_up", "awaiting_customer_response")
    with pytest.raises(review.ReviewError):
        review.edit_outbox(outbox_id, "x", "y")


def test_discarding_draft_returns_item_to_human_review(storage):
    incomplete_run(storage)
    outbox_id = storage.get_queue_item("msg-091")["outbox_id"]
    review.discard_outbox(storage, outbox_id)
    item = storage.get_queue_item("msg-091")

    assert outbox.get_item(outbox_id)["status"] == "discarded"
    assert (item["mailbox"], item["state"]) == ("human_review", "awaiting_human_review")


def test_review_approve_reclassify_and_reject(storage):
    for test_id, message in (("email-040", "msg-040"),):
        process_email(
            get_test_case(test_id), full_flow_llm(decision_json(confidence=0.6)), storage,
            safety_evaluator=all_pass_safety_evaluator,
        )
    assert storage.get_queue_item("msg-040")["mailbox"] == "human_review"

    with pytest.raises(review.ReviewError) as bad:
        review.apply_review_action(storage, "msg-040", "reclassify", POLICY, department="Nonsense")
    assert bad.value.status_code == 422

    moved = review.apply_review_action(storage, "msg-040", "reclassify", POLICY, department="Sales")
    assert (moved["mailbox"], moved["state"]) == ("sales", "routed")
    assert moved["history"][-1]["event"] == "human_reclassified"
    with pytest.raises(review.ReviewError) as not_queued:
        review.apply_review_action(storage, "msg-040", "approve", POLICY)
    assert not_queued.value.status_code == 409


def test_review_reject_and_request_information(storage):
    process_email(
        get_test_case("email-040"), full_flow_llm(decision_json(confidence=0.6)), storage,
        safety_evaluator=all_pass_safety_evaluator,
    )
    rejected = review.apply_review_action(storage, "msg-040", "reject", POLICY)
    assert rejected["mailbox"] == "irrelevant"

    process_email(get_test_case("email-091"), RoutedLLM(
        classification=[classification_json()], context=[context_json(authorization_status="unverified")],
        supervisor=[decision_json(confidence=0.5, department="Customer Service")]), storage,
        safety_evaluator=all_pass_safety_evaluator)
    email = main_email("email-091")
    result = review.apply_review_action(storage, "msg-091", "request_information", POLICY, email=email,
                                        body="Which order do you mean?")
    assert (result["mailbox"], result["state"]) == ("follow_up", "follow_up_draft_ready")
    assert outbox.get_item(result["outbox_id"])["body"] == "Which order do you mean?"


def main_email(test_id):
    from backend.schemas import IncomingEmail
    return IncomingEmail.model_validate(get_test_case(test_id)["email"])


def test_api_queue_review_and_outbox(storage, monkeypatch):
    monkeypatch.setattr(main, "default_storage", lambda: storage)
    client = TestClient(main.app)
    incomplete_run(storage)

    queue = client.get("/queue", params={"mailbox": "outbox"}).json()
    assert [q["message_id"] for q in queue] == ["msg-091"]
    detail = client.get("/queue/msg-091").json()
    assert detail["email"]["from"] == "j.peters88@example.com"
    assert detail["outbox"]["status"] == "draft_awaiting_approval"
    assert detail["review_context"]["customer"] is None  # unverified sender: no customer data exposed

    outbox_id = detail["outbox"]["outbox_id"]
    assert client.put(f"/outbox/{outbox_id}", json={"body": "Edited"}).json()["body"] == "Edited"
    assert client.post(f"/outbox/{outbox_id}/approve").json()["status"] == "sent"
    assert client.post(f"/outbox/{outbox_id}/approve").status_code == 409
    assert client.get("/queue/unknown").status_code == 404
    assert client.post("/review/msg-091/approve").status_code == 409  # already left the human review queue


def test_api_no_longer_accepts_modes_or_simulated_llm(monkeypatch):
    monkeypatch.delenv("AI_FOUNDRY_ENDPOINT", raising=False)
    client = TestClient(main.app)
    paths = client.get("/openapi.json").json()["paths"]
    params = [p["name"] for p in paths["/process/{test_id}"]["post"]["parameters"]]
    assert "mode" not in params and "llm" not in params
