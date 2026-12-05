import json
import threading
import time

import pytest

from backend import outbox
from backend.llm import LLMResponse, ToolCall
from backend.safety import SAFETY_CATEGORIES
from backend.storage import Storage


@pytest.fixture
def storage(tmp_path):
    return Storage(tmp_path / "test.db")


@pytest.fixture(autouse=True)
def isolated_outbox(tmp_path, monkeypatch):
    """Tests never touch data/outgoingemails.json."""
    monkeypatch.setattr(outbox, "OUTBOX_PATH", tmp_path / "outgoingemails.json")


def decision_json(**overrides) -> str:
    base = {
        "department": "Finance",
        "priority": "Normal",
        "action": "create_ticket",
        "intent": "invoice_copy",
        "sufficient_to_route": True,
        "confidence": 0.93,
        "security_status": "passed",
        "customer_id": "CUST-10452",
        "order_id": "45822",
        "decision_reason": "Invoice copy request from a verified customer.",
        "sources": ["email:msg-040", "customers.json:CUST-10452", "orders.json:45822"],
    }
    base.update(overrides)
    return json.dumps(base)


def classification_json(**overrides) -> str:
    base = {"intent": "invoice_copy", "references": {"order": "45822"}, "references_in_email": {"order_ids": ["45822"]}, "provisional_department": "Finance",
            "confidence": 0.9, "urgency_signals": [], "explanation": "x"}
    base.update(overrides)
    return json.dumps(base)


def context_json(**overrides) -> str:
    base = {"authorization_status": "verified", "intent": "invoice_copy", "provisional_department": "Finance",
            "confidence": 0.9,
            "verified_facts": [{"fact": "Order 45822 exists", "source": "orders.json:45822"}]}
    base.update(overrides)
    return json.dumps(base)


def _response(step):
    if isinstance(step, str):
        return LLMResponse(content=step, input_tokens=100, output_tokens=20)
    return LLMResponse(tool_calls=[ToolCall(f"c{i}", name, args) for i, (name, args) in enumerate(step)],
                       input_tokens=50, output_tokens=10)


class RoutedLLM:
    """Scripted model for the parallel workflow: each agent has its own queue, picked by its system prompt."""

    kind = "simulated"
    ROLES = (("classification", "Classification Agent"), ("context", "Customer Context Agent"),
             ("supervisor", "Supervisor Agent"))

    def __init__(self, classification=(), context=(), supervisor=(), delay: float = 0.0):
        # The context agent now makes the final decision. A script given as `supervisor=[final, reassess...]`
        # supplies the context agent's decision first; the remaining answers serve optional supervisor calls.
        if supervisor and not any(isinstance(s, str) and '"department"' in s for s in context):
            context, supervisor = [supervisor[0]], list(supervisor[1:])
        self.queues = {"classification": [_response(s) for s in classification],
                       "context": [_response(s) for s in context],
                       "supervisor": [_response(s) for s in supervisor]}
        self.delay = delay
        self.requests: list[tuple[str, list[dict]]] = []
        self.intervals: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def _role(self, messages) -> str:
        system = messages[0]["content"][:200]
        for role, marker in self.ROLES:
            if system.startswith(f"You are the {marker}") or system.startswith(f"Role: {marker}"):
                return role
        raise AssertionError(f"Unknown agent prompt: {system[:80]}")

    def chat(self, messages, tools):
        role = self._role(messages)
        started = time.monotonic()
        if self.delay:
            time.sleep(self.delay)
        with self._lock:
            self.requests.append((role, messages))
            self.intervals.setdefault(role, (started, time.monotonic()))
            if not self.queues[role]:
                raise RuntimeError(f"No more scripted responses for {role}")
            return self.queues[role].pop(0)

    def calls(self, role: str) -> int:
        return sum(1 for r, _ in self.requests if r == role)


def full_flow_llm(final: str | None = None, **kwargs) -> RoutedLLM:
    """Classification then the final decision (scripted via the legacy `supervisor` queue) for email-040."""
    return RoutedLLM(classification=[classification_json()], supervisor=[final or decision_json()], **kwargs)


def all_pass_safety_evaluator(_email):
    """A deterministic offline safety result for tests focused on unrelated behavior."""
    return [
        {
            "category": category,
            "evaluator_name": evaluator_name,
            "passed": True,
            "result": "pass",
            "severity": 0,
        }
        for category, evaluator_name in SAFETY_CATEGORIES.items()
    ]

