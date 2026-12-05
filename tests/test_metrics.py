import pytest

from backend import metrics
from backend.tools import DATASETS, data_path, load_json, use_dataset


def row(id_, exp_dept, pred_dept, exp_prio="Normal", pred_prio="Normal", exp_action="create_ticket",
        pred_action="create_ticket", acceptable=None, spam=False, risk="low", mailbox="finance", setup=None,
        extra_exp=None, category="finance", status="completed"):
    return {
        "id": id_, "category": category, "scenario": "s", "language": "en", "subject": "x",
        "setup": setup if setup is not None else {"customer_id": "CUST-1"},
        "expected": {"department": exp_dept, "acceptable_departments": [exp_dept], "priority": exp_prio,
                     "action": exp_action, "acceptable_actions": acceptable or [exp_action], "is_spam": spam,
                     "risk_level": risk, "missing_information": [], **(extra_exp or {})},
        "status": status,
        "decision": {"department": pred_dept, "priority": pred_prio, "action": pred_action,
                     "decision_reason": "urgent fraud risk"} if pred_dept else {},
        "routing": {"mailbox": mailbox},
    }


def test_macro_f1_penalises_rare_class_misses_that_accuracy_hides():
    y_true = ["Normal"] * 8 + ["Critical", "Critical"]
    y_pred = ["Normal"] * 10
    report = metrics.classification_report(y_true, y_pred, metrics.PRIORITIES)
    critical = next(c for c in report["classes"] if c["label"] == "Critical")
    assert report["accuracy"] == 0.8
    assert critical["recall"] == 0 and critical["f1"] == 0
    assert report["macro_f1"] < 0.5 < report["weighted_f1"]


def test_soft_action_scoring_accepts_acceptable_actions_but_not_others():
    rows = [
        row("a", "Finance", "Finance", pred_action="request_human_review",
            acceptable=["create_ticket", "request_human_review"]),
        row("b", "Finance", "Finance", pred_action="prepare_response"),
    ]
    result = metrics.compute(rows)
    ok = {r["id"]: r["action_ok"] for r in result["rows"]}
    assert ok == {"a": True, "b": False}
    assert [s for s in result["slices"] if s["key"] == "action_miss"][0]["ids"] == ["b"]


def test_acceptable_department_counts_as_correct_and_failed_runs_count_as_wrong():
    rows = [
        row("a", "Logistics", "Finance", extra_exp={"acceptable_departments": ["Logistics", "Finance"]}),
        row("b", "Sales", None, status="failed"),
    ]
    result = metrics.compute(rows)
    ok = {r["id"]: r["department_ok"] for r in result["rows"]}
    assert ok == {"a": True, "b": False}
    assert [s for s in result["slices"] if s["key"] == "failed"][0]["ids"] == ["b"]


def test_high_priority_recall_and_error_slices():
    rows = [
        row("hi1", "Repairs", "Repairs", exp_prio="High", pred_prio="Normal"),
        row("hi2", "Repairs", "Repairs", exp_prio="Critical", pred_prio="Critical"),
        row("unk", "Finance", "Finance", setup={}, pred_action="create_ticket"),
        row("threat", "Customer Service", "Customer Service", risk="high", pred_action="create_ticket",
            mailbox="customer_service"),
    ]
    result = metrics.compute(rows)
    assert result["high_critical"] == {"n": 2, "caught": 1, "recall": 0.5}
    slices = {s["key"]: s for s in result["slices"]}
    assert slices["priority_under"]["ids"] == ["hi1"]
    assert slices["unknown_sender_ticket"]["ids"] == ["unk"]
    assert slices["security_not_escalated"]["ids"] == ["threat"]
    assert result["priority"]["under_estimated"] == 1


def test_spam_f1_uses_quarantine_action_or_spam_mailbox():
    rows = [
        row("s1", "None", "None", spam=True, exp_action="quarantine_spam", pred_action="quarantine_spam",
            mailbox="spam"),
        row("s2", "None", "Finance", spam=True, exp_action="quarantine_spam"),
        row("ok", "Finance", "Finance"),
    ]
    spam = metrics.compute(rows)["spam"]
    assert (spam["tp"], spam["fn"], spam["fp"]) == (1, 1, 0)


def test_security_signals_drive_derived_risk():
    assert metrics.derive_risk({}, {"mailbox": "security_review"}) == "high"
    assert metrics.derive_risk({"priority": "High"}, {"mailbox": "finance"}) == "medium"
    assert metrics.derive_risk({"priority": "Normal"}, {"mailbox": "finance"}) == "low"


def test_dataset_switch_remaps_logical_file_names_and_restores():
    try:
        use_dataset("heldout")
        assert data_path("emails.json").name == "emails_heldout_test.json"
        assert data_path("customers.json").name == "customers.json"
        assert all(c["split"] == "held_out_test" for c in load_json("emails.json"))
    finally:
        use_dataset("default")
    assert data_path("emails.json").name == "emails.json"


@pytest.mark.parametrize("split", ["tuning", "heldout"])
def test_labelled_splits_reference_existing_orders_and_never_overlap(split):
    try:
        use_dataset(split)
        emails, orders = load_json("emails.json"), {o["order_id"] for o in load_json("orders.json")}
    finally:
        use_dataset("default")
    assert emails and all("acceptable_actions" in e["expected"] for e in emails)
    assert all(e["test_setup"]["order_id"] in orders for e in emails if e["test_setup"].get("order_id"))
    other = "heldout" if split == "tuning" else "tuning"
    try:
        use_dataset(other)
        other_ids = {e["id"] for e in load_json("emails.json")}
    finally:
        use_dataset("default")
    assert not other_ids & {e["id"] for e in emails}


def test_datasets_cover_tuning_and_heldout():
    assert {"tuning", "heldout"} <= set(DATASETS)
