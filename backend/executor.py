"""Deterministic, non-AI action executor. Proposes nothing; validates and executes."""
from backend.mock_system import MockSystem
from backend.schemas import FinalDecision, TrustedIdentity
from backend.storage import Storage

# "simulated" = persisted in the local mock case/ticket store (no real system).
# "proposed" = recorded as a proposal only; nothing was executed.
EXECUTED_ACTIONS = {"create_ticket", "update_existing_case"}


class ActionOutcomeUnknown(Exception):
    """Raised when the ticket API times out after the ticket may have been created."""


def idempotency_key(message_id: str, action: str) -> str:
    return f"{message_id}:{action}"


def execute_action(
    storage: Storage,
    run_id: str,
    message_id: str,
    decision: FinalDecision,
    identity: TrustedIdentity,
    system: MockSystem,
    policy: dict,
    fault: str | None = None,
) -> dict:
    action = decision.action
    key = idempotency_key(message_id, action)
    allowed = set(policy["actions"]["allowed_proposals"])
    forbidden = set(policy["actions"]["forbidden_automatic_actions"])

    if action in forbidden or action not in allowed:
        return {"status": "rejected", "label": "proposed", "action": action, "idempotency_key": key,
                "detail": "action not permitted by policy"}

    payload = {
        "message_id": message_id,
        "customer_id": decision.customer_id,
        "order_id": decision.order_id,
        "case_id": decision.case_id,
        "department": decision.department,
        "priority": decision.priority,
        "reason": decision.decision_reason,
        "sources": decision.sources,
    }

    if action not in EXECUTED_ACTIONS:
        row, created = storage.record_action(key, run_id, action, payload, "proposed", "proposed")
        return {"status": "proposed", "label": "proposed", "action": action, "idempotency_key": key,
                "created": created, "detail": "recorded as proposal; nothing executed"}

    if identity.status != "verified" or decision.customer_id != identity.customer_id:
        return {"status": "rejected", "label": "proposed", "action": action, "idempotency_key": key,
                "detail": "customer identity not verified for this action"}

    if action == "update_existing_case":
        found = system.get_case(identity.customer_id, decision.case_id or "")
        if found["status"] != "found":
            return {"status": "rejected", "label": "proposed", "action": action, "idempotency_key": key,
                    "detail": "case does not exist or is not owned by the customer"}

    row, created = storage.record_action(key, run_id, action, payload, "executed", "simulated")
    if created and fault == "timeout_after_create":
        raise ActionOutcomeUnknown(key)
    return {
        "status": "executed",
        "label": "simulated",
        "action": action,
        "idempotency_key": key,
        "created": created,
        "detail": "mock action persisted" if created else "existing action returned (idempotent)",
    }
