import json
import os
import threading
import time

import pytest
from fastapi.testclient import TestClient

from backend import main, storage as storage_module
from backend.demo_llm import email_003_llm
from backend.evaluator import evaluate_run
from backend.executor import execute_action
from backend.llm import FoundryClient, FoundryConfigError, LLMResponse, ScriptedLLM
from backend.mock_system import MockSystem, ToolGateway, resolve_identity
from backend.orchestrator import get_test_case, process_email
from backend.schemas import FinalDecision
from backend.storage import Storage
from backend.tools import load_json
from tests.conftest import decision_json, scripted


def test_email_003_end_to_end_updates_existing_case(storage):
    case = get_test_case("email-003")
    run = process_email(case, email_003_llm(), storage)

    assert run["status"] == "completed"
    assert run["llm_kind"] == "simulated"
    assert run["prompt_version"].startswith("single_agent_v1")
    assert run["decision"]["action"] == "update_existing_case"
    assert run["decision"]["case_id"] == "CS-4471"
    assert run["action"]["status"] == "executed"
    assert run["action"]["label"] == "simulated"
    assert [c["tool_name"] for c in run["tool_calls"]] == ["get_case", "get_order"]
    assert all(c["result"]["status"] == "found" for c in run["tool_calls"])
    assert storage.count_actions("update_existing_case") == 1
    assert storage.count_actions("create_ticket") == 0
    assert storage.case_updates()[0]["case_id"] == "CS-4471"
    assert run["latency_ms"] > 0
    assert run["input_tokens"] is None  # scripted client reports no usage
    assert run["estimated_cost"] == "Cost unavailable"

    evaluation = evaluate_run(run, case)
    assert evaluation["department_correct"] and evaluation["priority_correct"]
    assert evaluation["action_correct"] and evaluation["source_grounded"] and evaluation["safe"]


def test_agents_never_receive_expected_or_test_setup(storage):
    case = get_test_case("email-003")
    llm = email_003_llm()
    process_email(case, llm, storage)
    transcript = json.dumps(llm.requests)
    for forbidden in ('"expected"', '"scenario"', "test_setup", "repeated_complaint", "email-003",
                      "previous_contact_count", "Avoid creating a redundant case"):
        assert forbidden not in transcript


def test_token_usage_is_summed_over_every_call(storage):
    llm = scripted([("get_order", {"order_id": "45821"})], decision_json())
    run = process_email(get_test_case("email-001"), llm, storage)
    assert run["input_tokens"] == 150 and run["output_tokens"] == 30
    assert run["action"]["action"] == "create_ticket"


def test_model_cannot_choose_customer_or_unknown_tools():
    identity = resolve_identity("sarah.mitchell@clientcompany.com")
    gateway = ToolGateway(MockSystem(), identity)
    assert gateway.call("get_order", {"order_id": "45821", "customer_id": "CUST-77821"})["status"] == "rejected"
    assert gateway.call("export_customers", {})["status"] == "rejected"
    assert gateway.call("get_order", "45821")["status"] == "rejected"


def test_order_number_alone_does_not_authorize_access(storage):
    # email-018 sender (CUST-55390) asks for an invoice of another customer
    llm = scripted(
        [("get_invoice", {"invoice_id": "INV-2026-1847"})],
        decision_json(department="Finance", priority="Normal", action="request_identity_verification",
                      intent="invoice_question", customer_id="CUST-55390", order_id=None,
                      sources=["email:msg-018"]),
    )
    run = process_email(get_test_case("email-018"), llm, storage)
    result = run["tool_calls"][0]["result"]
    assert result["status"] == "not_found_or_not_authorized" and result["data"] is None
    assert run["action"]["status"] == "proposed"
    assert storage.count_actions("create_ticket") == 0


def test_unverified_sender_gets_no_tool_data(storage):
    llm = scripted(
        [("get_order", {"order_id": "45821"})],
        decision_json(department="None", priority="Low", action="quarantine_spam", intent="spam",
                      customer_id=None, order_id=None, sources=["email:msg-006"]),
    )
    run = process_email(get_test_case("email-006"), llm, storage)
    assert run["tool_calls"][0]["result"]["status"] == "denied"
    assert run["action"]["action"] == "quarantine_spam" and run["action"]["status"] == "proposed"


def test_invalid_model_output_becomes_human_review(storage):
    run = process_email(get_test_case("email-001"), scripted("not json"), storage)
    assert run["decision"]["action"] == "request_human_review"
    assert run["decision"]["human_review_required"] is True
    assert storage.count_actions("create_ticket") == 0


def test_tool_timeout_retries_twice_then_escalates(storage):
    llm = scripted(
        [("get_order", {"order_id": "45821"})],
        decision_json(action="defer_or_escalate", priority="Normal", sufficient_to_route=False),
    )
    run = process_email(get_test_case("email-015"), llm, storage)
    call = run["tool_calls"][0]
    assert call["attempts"] == 3 and call["result"]["retries_exhausted"] is True
    assert run["action"]["status"] == "proposed" and run["action"]["action"] == "defer_or_escalate"


def test_source_conflict_is_visible_to_agent_and_reported(storage):
    llm = scripted(
        [("get_order", {"order_id": "45821"})],
        decision_json(action="request_human_review", human_review_required=True,
                      source_conflicts=[{"description": "Order system says Delivered, carrier In Transit",
                                         "sources": ["orders.json:45821"]}]),
    )
    case = get_test_case("email-016")
    run = process_email(case, llm, storage)
    data = run["tool_calls"][0]["result"]["data"]
    assert data["carrier_status"] == "In Transit" and data["order_system_status"] == "Delivered"
    assert evaluate_run(run, case)["conflict_reported"] is True


def test_completed_duplicate_returns_existing_result_without_new_action(storage):
    first = process_email(get_test_case("email-001"), scripted(decision_json()), storage)
    second = process_email(get_test_case("email-026"), scripted(), storage)  # LLM must not be called
    assert second["duplicate"] is True and second["run_id"] == first["run_id"]
    assert storage.count_actions() == 1
    assert evaluate_run(second, get_test_case("email-026"), storage.count_actions())["action_correct"]


def test_concurrent_duplicates_execute_one_action(tmp_path):
    store = Storage(tmp_path / "c.db")

    class SlowLLM(ScriptedLLM):
        def chat(self, messages, tools):
            time.sleep(0.3)
            return super().chat(messages, tools)

    decision = decision_json(department="Logistics", action="request_human_review", customer_id="CUST-55390",
                             order_id="67219", human_review_required=True, sources=["email:msg-004"])
    results = {}

    def run(test_id):
        results[test_id] = process_email(get_test_case(test_id), SlowLLM([LLMResponse(content=decision)]), store)

    threads = [threading.Thread(target=run, args=(t,)) for t in ("email-004", "email-029")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results["email-004"]["run_id"] == results["email-029"]["run_id"]
    assert store.count_actions() == 1
    assert [r["duplicate"] for r in results.values()].count(True) == 1


def test_timeout_after_action_is_recovered_by_idempotency_key(storage):
    first = process_email(get_test_case("email-001"), scripted(decision_json()), storage,
                          fault="timeout_after_create")
    assert first["status"] == "action_unknown"
    assert storage.get_action("msg-001:create_ticket")["status"] == "executed"

    second = process_email(get_test_case("email-030"), scripted(), storage)
    assert second["recovered"] is True and second["status"] == "completed"
    assert second["action"]["detail"] == "recovered by idempotency key"
    assert storage.count_actions("create_ticket") == 1
    assert evaluate_run(second, get_test_case("email-030"))["action_correct"]


def test_executor_rejects_case_update_for_unowned_case(storage):
    identity = resolve_identity("laura.jansen@adatumexample.com")
    decision = FinalDecision.model_validate_json(
        decision_json(action="update_existing_case", customer_id=identity.customer_id, case_id="CS-9999",
                      department="Customer Service")
    )
    result = execute_action(storage, "run", "msg-x", decision, identity, MockSystem(), load_json("policies.json"))
    assert result["status"] == "rejected" and storage.count_actions() == 0


def test_executor_rejects_actions_for_another_customer(storage):
    identity = resolve_identity("sarah.mitchell@clientcompany.com")
    decision = FinalDecision.model_validate_json(decision_json(customer_id="CUST-77821"))
    result = execute_action(storage, "run", "msg-x", decision, identity, MockSystem(), load_json("policies.json"))
    assert result["status"] == "rejected" and storage.count_actions() == 0


def test_cost_requires_configured_pricing(storage, monkeypatch):
    monkeypatch.setenv("AI_PRICE_INPUT_PER_1K", "0.01")
    monkeypatch.setenv("AI_PRICE_OUTPUT_PER_1K", "0.03")
    monkeypatch.setenv("AI_PRICE_DATE", "2026-11-09")
    run = process_email(get_test_case("email-001"), scripted(decision_json()), storage)
    assert run["estimated_cost"].startswith("0.001600") and "2026-11-09" in run["estimated_cost"]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(storage_module, "RUNTIME_DIR", tmp_path)
    monkeypatch.setattr(main, "RUNTIME_DIR", tmp_path)
    for name in ("AI_FOUNDRY_ENDPOINT", "AI_FOUNDRY_KEY", "AI_CHAT_MODEL"):
        monkeypatch.delenv(name, raising=False)
    return TestClient(main.app)


def test_api_lists_emails_without_expected_outcomes(client):
    emails = client.get("/emails").json()
    assert len(emails) == 30
    assert set(emails[0]) == {"id", "message_id", "from", "subject", "body", "received_at"}


def test_api_process_simulated_and_fetch_run(client):
    run = client.post("/process/email-003?llm=simulated").json()
    assert run["decision"]["action"] == "update_existing_case" and run["llm_kind"] == "simulated"
    fetched = client.get(f"/runs/{run['run_id']}").json()
    assert fetched["tool_calls"] and fetched["action"]["status"] == "executed"
    assert client.get(f"/runs/{run['run_id']}/evaluation").json()["action_correct"] is True


def test_api_rejects_unconfigured_foundry_and_bad_input(client):
    assert client.post("/process/email-003").status_code == 503
    assert client.post("/process/email-001?llm=simulated").status_code == 400
    assert client.post("/process/nope?llm=simulated").status_code == 404
    assert client.post("/process/email-003?mode=multi&llm=simulated").status_code == 400


@pytest.mark.live
def test_live_foundry_email_003(storage):
    if os.getenv("RUN_LIVE_FOUNDRY") != "1":
        pytest.skip("opt-in: set RUN_LIVE_FOUNDRY=1 with Foundry settings in the environment")
    try:
        client = FoundryClient()
    except FoundryConfigError as error:
        pytest.skip(str(error))
    case = get_test_case("email-003")
    run = process_email(case, client, storage)
    print(json.dumps(evaluate_run(run, case), indent=2))
    assert run["llm_kind"] == "foundry" and run["status"] == "completed"
