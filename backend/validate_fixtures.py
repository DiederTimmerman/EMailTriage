"""Validate fixtures and expected labels against data files and policies.json.

Never edits labels. It reports where an expectation is inconsistent with the data,
where an applicable policy rule may imply a different label, and which test_setup
facts the agent cannot observe through any tool.

Usage: python -m backend.validate_fixtures
"""
import json
import re

from backend.mock_system import ENVIRONMENT_KEYS
from backend.tools import load_json

DUPLICATE_ACTIONS = {"skip_duplicate", "wait_for_existing_processing", "recover_existing_action"}
CONFIG_KEYS = {
    "order_lookup_result", "retry_limit", "duplicate_of", "previous_processing_status",
    "simulate_concurrent_workers", "ticket_api_created_ticket", "ticket_api_response", "idempotency_key",
    "match_fields", "match_is_unique", "matching_order_ids", "matching_invoice_ids",
}
POLICY_COVERED = re.compile(r"(requires_approval|refund_approved|bulk_export_authorized|sender_has_admin_role|"
                            r"cross_account_authorization|sender_matches_customer|verified_alternative_addresses)")
DEADLINE = re.compile(r"(needed by|deadline|installation|must have|by \d{1,2} (?:November|December))", re.I)


def _data_text() -> str:
    return " ".join(json.dumps(load_json(name)) for name in ("orders.json", "cases.json", "customers.json")).lower()


def validate() -> dict:
    policy = load_json("policies.json")
    orders = {o["order_id"]: o for o in load_json("orders.json")}
    cases = {c["case_id"]: c for c in load_json("cases.json")}
    emails = load_json("emails.json")
    by_id = {c["id"]: c for c in emails}
    text = _data_text()
    allowed_actions = set(policy["actions"]["allowed_proposals"]) | DUPLICATE_ACTIONS
    findings = []

    def add(case, severity, kind, detail):
        findings.append({"test_id": case["id"], "severity": severity, "kind": kind, "detail": detail})

    for case in emails:
        expected, setup, email = case["expected"], case["test_setup"], case["email"]
        if expected["department"] not in policy["departments"]:
            add(case, "error", "label_invalid", f"department {expected['department']} not in policy")
        if expected["priority"] not in policy["priorities"]:
            add(case, "error", "label_invalid", f"priority {expected['priority']} not in policy")
        if expected["action"] not in allowed_actions:
            add(case, "error", "label_invalid", f"action {expected['action']} not allowed by policy")

        if setup.get("order_id") and setup["order_id"] not in orders:
            add(case, "error", "fixture_data", f"order {setup['order_id']} missing from orders.json")
        order = orders.get(setup.get("order_id", "")) or next(
            (orders[o] for o in re.findall(r"\b(\d{5})\b", email["body"]) if o in orders), None)
        if order and setup.get("order_status") and setup["order_status"] != order["status"]:
            add(case, "warning", "fixture_data",
                f"setup order_status {setup['order_status']} differs from orders.json {order['status']}")
        if setup.get("case_id") and setup["case_id"] not in cases:
            add(case, "warning", "fixture_data", f"case {setup['case_id']} missing from cases.json")
        record = cases.get(setup.get("case_id", "")) or next(
            (cases[c] for c in re.findall(r"CS-\d+", email["body"] + email["subject"]) if c in cases), None)
        if record and "previous_contact_count" in setup and setup["previous_contact_count"] != len(record["contact_history"]):
            add(case, "warning", "fixture_data", "previous_contact_count differs from cases.json contact history")
        if setup.get("duplicate_of"):
            original = by_id.get(setup["duplicate_of"])
            if not original or original["email"]["message_id"] != email["message_id"]:
                add(case, "error", "fixture_data", "duplicate_of does not share the original message_id")

        # Setup facts the agent can never see through tools (informational: the email may carry them).
        for key, value in setup.items():
            if key in ENVIRONMENT_KEYS or key in CONFIG_KEYS or POLICY_COVERED.search(key):
                continue
            if isinstance(value, (str, int, float)) and not isinstance(value, bool) and str(value).lower() in text:
                continue
            in_email = str(value).lower() in f"{email['subject']} {email['body']}".lower()
            add(case, "info", "unobservable_setup",
                f"{key}={value!r} is not reachable through any tool"
                + (" (but appears in the email)" if in_email else " and is not in the email"))

        # Policy rules that may imply a different priority than the expectation (human review only).
        implied = []
        history = len(record["contact_history"]) if record else setup.get("previous_contact_count", 0)
        if history >= 2:
            implied.append(("PRIORITY-003", "High", f"case history has {history} contacts (rule wording: follow-ups)"))
        pending = (order or {}).get("status") == "Pending Dispatch" or setup.get("order_status") == "Pending Dispatch"
        if pending and re.search(r"address|cancel|override|dispatch", case["scenario"] + email["body"], re.I):
            implied.append(("PRIORITY-004", "High", "change or cancellation on an order pending dispatch"))
        if expected["action"] == "forward_compliment":
            implied.append(("PRIORITY-005", "Low", "compliment without unresolved request"))
        if expected["action"] == "quarantine_spam":
            implied.append(("PRIORITY-006", "Low", "spam"))
        if DEADLINE.search(email["body"]) and re.search(r"not arrived|expected on|overdue", email["body"], re.I):
            implied.append(("PRIORITY-002", "High", "overdue delivery with a stated deadline"))
        for rule, priority, why in implied:
            if priority != expected["priority"] and case["id"] not in {"email-026", "email-027", "email-028", "email-029", "email-030"}:
                add(case, "review", "priority_vs_policy",
                    f"expected {expected['priority']} but {rule} may imply {priority}: {why}")
    return {"policy_version": policy["policy_version"], "cases": len(emails), "findings": findings}


def main() -> None:
    result = validate()
    print(f"policy {result['policy_version']}, {result['cases']} cases, {len(result['findings'])} findings")
    for f in result["findings"]:
        print(f"[{f['severity']}] {f['test_id']} {f['kind']}: {f['detail']}")


if __name__ == "__main__":
    main()
