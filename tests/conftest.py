import json

import pytest

from backend.llm import LLMResponse, ScriptedLLM, ToolCall
from backend.storage import Storage


@pytest.fixture
def storage(tmp_path):
    return Storage(tmp_path / "test.db")


def decision_json(**overrides) -> str:
    base = {
        "department": "Logistics",
        "priority": "High",
        "action": "create_ticket",
        "intent": "delivery_issue",
        "sufficient_to_route": True,
        "customer_id": "CUST-10452",
        "order_id": "45821",
        "decision_reason": "Overdue delivery threatens a stated deadline.",
        "sources": ["email:msg-001", "customers.json:CUST-10452", "orders.json:45821"],
    }
    base.update(overrides)
    return json.dumps(base)


def scripted(*steps) -> ScriptedLLM:
    """Each step is a decision JSON string or a list of (name, arguments) tool calls."""
    responses = []
    for step in steps:
        if isinstance(step, str):
            responses.append(LLMResponse(content=step, input_tokens=100, output_tokens=20))
        else:
            responses.append(
                LLMResponse(
                    tool_calls=[ToolCall(f"c{i}", name, args) for i, (name, args) in enumerate(step)],
                    input_tokens=50,
                    output_tokens=10,
                )
            )
    return ScriptedLLM(responses)
