import pytest

from backend.decision_gate import DecisionGate, GateError, ScriptedGate, QUESTIONS
from backend.llm import FoundryConfigError, ScriptedLLM
from backend.orchestrator import get_test_case, process_email
from backend.run_all import CountingLLM
from tests.conftest import decision_json, scripted


def answers(dept="Customer Service", prio="Normal", dept_conf=1.0, prio_conf=1.0, security=0.01, spam=0.01,
            compliment=0.01):
    level = ["Low", "Normal", "High", "Critical"].index(prio)
    return {
        "department": {"type": "choice", "choice": dept.replace(" ", ""), "confidence": dept_conf,
                       "probabilities": {dept.replace(" ", ""): dept_conf}},
        "priority": {"type": "score", "confidence": prio_conf, "probabilities": {str(level): prio_conf}},
        "security_flag": {"type": "noul", "noul": security},
        "is_spam": {"type": "noul", "noul": spam},
        "is_compliment_only": {"type": "noul", "noul": compliment},
    }


class NoCallLLM(ScriptedLLM):
    def chat(self, messages, tools):
        raise AssertionError("the full agent flow must not run")


def test_spam_takes_fast_path_without_agents(storage):
    gate = ScriptedGate([answers("None", "Low", spam=0.99)])
    run = process_email(get_test_case("email-006"), NoCallLLM([]), storage, mode="multi", gate=gate)

    assert run["decision_source"] == "decision_gate"
    assert run["decision"]["action"] == "quarantine_spam"
    assert run["action"]["label"] == "executed" or run["action"]
    assert [o["agent_name"] for o in run["agent_outputs"]] == ["decision_gate"]
    assert run["tool_calls"] == []


def test_compliment_takes_fast_path(storage):
    gate = ScriptedGate([answers("Customer Service", "Low", compliment=0.97)])
    run = process_email(get_test_case("email-005"), NoCallLLM([]), storage, mode="multi", gate=gate)

    assert run["decision_source"] == "decision_gate"
    assert run["decision"]["action"] == "forward_compliment"


def test_security_flag_always_routes_to_full_flow(storage):
    gate = ScriptedGate([answers("Customer Service", "Low", compliment=0.99, security=0.9)])
    llm = CountingLLM(scripted(decision_json(action="forward_compliment", department="Customer Service",
                                                 priority="Low")))
    run = process_email(get_test_case("email-025"), llm, storage, mode="single", gate=gate)

    assert llm.calls >= 1
    assert run["decision_source"] == "agent"
    gate_output = next(o for o in run["agent_outputs"] if o["agent_name"] == "decision_gate")["output"]
    assert gate_output["security_flag"] is True and gate_output["route_to_full_agent_flow"] is True


def test_low_confidence_and_ordinary_mail_route_to_full_flow():
    low = ScriptedGate([answers("None", "Low", spam=0.99, dept_conf=0.5)])
    ordinary = ScriptedGate([answers("Logistics", "Normal")])
    email = get_test_case("email-001")["email"]
    from backend.schemas import IncomingEmail
    parsed = IncomingEmail.model_validate(email)

    assert low.decide(parsed).result.route_reason == "low_confidence"
    assert ordinary.decide(parsed).result.route_to_full_agent_flow is True


def test_gate_failure_falls_back_to_full_flow(storage):
    class Broken:
        kind = "simulated"

        def decide(self, email):
            raise GateError("Decisions API HTTP 503")

    llm = scripted([("get_order", {"order_id": "45821"})], decision_json())
    run = process_email(get_test_case("email-001"), llm, storage, gate=Broken())

    assert run["status"] == "completed"
    assert run["decision_source"] == "agent"
    gate_output = next(o for o in run["agent_outputs"] if o["agent_name"] == "decision_gate")["output"]
    assert gate_output["route_reason"] == "gate_error"


def test_completed_duplicate_never_calls_the_gate(storage):
    process_email(get_test_case("email-001"), scripted([("get_order", {"order_id": "45821"})], decision_json()),
                  storage)
    gate = ScriptedGate([])
    duplicate = process_email(get_test_case("email-026"), NoCallLLM([]), storage, gate=gate)

    assert duplicate["duplicate"] is True and gate.calls == 0


def test_gate_input_has_no_expected_labels_or_test_setup(monkeypatch):
    sent = {}

    class Response:
        ok = True
        status_code = 200

        def json(self):
            return {"answers": answers(), "usage": {"input_tokens": 10, "output_tokens": 0}}

    def fake_post(url, headers, json, timeout):
        sent.update(url=url, body=json)
        return Response()

    monkeypatch.setattr("backend.decision_gate.requests.post", fake_post)
    case = get_test_case("email-001")
    from backend.schemas import IncomingEmail
    call = DecisionGate("https://x/openai/v1", "k", "Decision-1").decide(IncomingEmail.model_validate(case["email"]))

    text = str(sent["body"]["state"]) + str(sent["body"]["questions"])
    assert sent["url"] == "https://x/providers/microsoft/v1/systemone" and sent["body"]["model"] == "Decision-1"
    assert "expected" not in sent["body"] and case["id"] not in text
    assert "test_setup" not in text and call.input_tokens == 10
    assert len(sent["body"]["questions"]) == len(QUESTIONS)


def test_gate_requires_configuration(monkeypatch):
    monkeypatch.delenv("AI_DECISION_MODEL", raising=False)
    with pytest.raises(FoundryConfigError):
        DecisionGate("https://x/openai/v1", "k", "")

