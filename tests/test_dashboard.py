from backend import dashboard
from backend.orchestrator import get_test_case, process_email
from backend.storage import Storage
from backend.tools import load_json
from tests.conftest import all_pass_safety_evaluator, full_flow_llm, decision_json


def test_risk_tiers_follow_security_identity_priority_then_uncertainty():
    item = lambda *reasons: {"reasons": list(reasons)}
    assert dashboard.risk_for(item("low_confidence"), {"priority": "High"})[0] == "high"
    assert dashboard.risk_for(item("identity_or_authorization_failure"), {"priority": "Normal"})[0] == "high"
    assert dashboard.risk_for(item(), {"security_events": ["phishing"]})[0] == "high"
    assert dashboard.risk_for(item("backend_fallback"), None)[0] == "high"
    assert dashboard.risk_for(item("low_confidence"), {"priority": "Normal"})[0] == "medium"
    assert dashboard.risk_for(item("human_review_required"), {"priority": "Normal"})[0] == "low"
    assert dashboard.risk_for({"mailbox": "security_review"}, {}) == ("high", "Security review required")


def test_summary_counts_routed_and_review_queue(storage: Storage):
    process_email(
        get_test_case("email-040"), full_flow_llm(), storage,
        safety_evaluator=all_pass_safety_evaluator,
    )
    process_email(
        get_test_case("email-041"), full_flow_llm(decision_json(confidence=0.6)), storage,
        safety_evaluator=all_pass_safety_evaluator,
    )
    summary = dashboard.build_summary(storage, 61, load_json("policies.json"))
    assert summary["kpis"]["processed"] == 2 and summary["kpis"]["human_review"] == 1
    assert summary["kpis"]["automation_rate"] == 0.5
    assert summary["risk_counts"] == {"high": 0, "medium": 1, "low": 0}
    assert summary["exceptions"][0]["reason"] in {
        "low_confidence", "medium_confidence_unresolved", "human_review_required"
    }
    assert summary["workload"]["Finance"] == {"routed": 1, "awaiting_review": 1}
    assert [f["count"] for f in summary["funnel"]][:4] == [61, 2, 1, 1]


def test_summary_counts_security_review_separately(storage):
    process_email(
        get_test_case("email-040"),
        full_flow_llm(decision_json(security_status="risk_detected", security_events=["phishing"])),
        storage,
        safety_evaluator=all_pass_safety_evaluator,
    )

    summary = dashboard.build_summary(storage, 61, load_json("policies.json"))

    assert summary["kpis"]["security_review"] == 1
    assert summary["kpis"]["human_review"] == 0
    assert summary["risk_counts"] == {"high": 1, "medium": 0, "low": 0}
    assert summary["risk"]["msg-040"] == {"tier": "high", "why": "Security review required"}
