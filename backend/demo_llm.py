"""Scripted LLM for the simulated email-003 demo. Output is labelled `simulated`."""
import json

from backend.llm import LLMResponse, ScriptedLLM, ToolCall

DEMO_TEST_ID = "email-003"


def email_003_llm() -> ScriptedLLM:
    decision = {
        "department": "Customer Service",
        "priority": "High",
        "action": "update_existing_case",
        "intent": "damaged_items",
        "sufficient_to_route": True,
        "human_review_required": False,
        "customer_id": "CUST-88210",
        "order_id": "67102",
        "case_id": "CS-4471",
        "customer_claims": ["Customer reports repeated contact on 2 and 4 November."],
        "verified_facts": ["Case CS-4471 is open and has two previous contacts (2 and 4 November)."],
        "applied_policy_rules": ["ROUTE-010", "PRIORITY-003"],
        "decision_reason": "Unresolved complaint with repeated contact; update the existing case instead of creating a new one.",
        "sources": ["email:msg-003", "customers.json:CUST-88210", "orders.json:67102", "cases.json:CS-4471"],
    }
    return ScriptedLLM(
        [
            LLMResponse(tool_calls=[
                ToolCall("call-1", "get_case", {"case_id": "CS-4471"}),
                ToolCall("call-2", "get_order", {"order_id": "67102"}),
            ]),
            LLMResponse(content=json.dumps(decision)),
        ]
    )
