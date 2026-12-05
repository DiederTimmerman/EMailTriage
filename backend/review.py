"""Queue and outbox workflow around the final decision: enqueue, human review actions, follow-up approval.

Humans decide on the human review queue and on every follow-up draft. Nothing is sent automatically;
approving an Outbox item records a simulated send.
"""
from email.utils import parseaddr

from backend import outbox
from backend.mock_system import resolve_identity
from backend.routing import (
    build_follow_up_draft,
    effective_gap,
    mailbox_for_department,
    route_decision,
)
from backend.schemas import FinalDecision, FollowUpDraft, GapAnalysis, IncomingEmail
from backend.storage import Storage
from backend.tools import load_json

REVIEW_ACTIONS = ("approve", "reclassify", "reject", "request_information")


class ReviewError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _address(sender: str) -> str:
    return parseaddr(sender)[1] or sender


def enqueue(storage: Storage, run_id: str, test_id: str | None, email: IncomingEmail, decision: FinalDecision,
            policy: dict, decision_source: str, reassessment: dict | None = None,
            safety_evaluations: list[dict] | None = None) -> dict:
    """Route the decision to a mailbox and create the follow-up draft in the Outbox when the gap analysis asks for it."""
    routing = route_decision(decision, policy, decision_source, reassessment, safety_evaluations)
    outbox_id = None
    gap = effective_gap(decision)
    if routing["follow_up"]:
        if gap is None:  # support-video reply: nothing is missing, the draft only advises
            gap = GapAnalysis(gap_status="sufficient_information", authorization_status="verified",
                              recommended_next_action="prepare_follow_up_email")
        draft = build_follow_up_draft(email.subject, email.sender, decision, gap, f"{email.subject} {email.body}")
        item = outbox.create_draft(
            email.message_id, run_id, _address(email.sender), draft.subject, draft.body,
            reason=", ".join(routing["reasons"]) or "follow_up_requested",
            gap=gap.model_dump(), original_subject=email.subject,
        )
        outbox_id = item["outbox_id"]
    storage.upsert_queue_item(
        email.message_id, run_id, test_id, routing["mailbox"], routing["state"], routing["proposed_department"],
        routing["reasons"], routing["confidence"], outbox_id, event="routed", routing=routing,
    )
    return storage.get_queue_item(email.message_id)


def _route_to(storage: Storage, item: dict, department: str, event: str) -> dict:
    mailbox = mailbox_for_department(department)
    state = "resolved" if mailbox == "irrelevant" else "routed"
    storage.update_queue_item(item["message_id"], event, mailbox=mailbox, state=state,
                              proposed_department=department)
    return storage.get_queue_item(item["message_id"])


def _discard_open_draft(item: dict) -> None:
    draft = outbox.open_draft_for(item["message_id"])
    if draft:
        outbox.discard(draft["outbox_id"])


def suggested_follow_up(email: IncomingEmail, decision: FinalDecision | None) -> FollowUpDraft:
    """Draft shown to the reviewer for 'request information'; reuses the open Outbox draft when one exists."""
    existing = outbox.open_draft_for(email.message_id)
    if existing:
        return FollowUpDraft(subject=existing["subject"], body=existing["body"])
    gap = effective_gap(decision) if decision else None
    if gap is None or not gap.missing_information:
        gap = GapAnalysis(gap_status="insufficient_information",
                          missing_information=["further details about your request"],
                          recommended_next_action="prepare_follow_up_email", human_review_required=True)
    return build_follow_up_draft(email.subject, email.sender, decision, gap, f"{email.subject} {email.body}")


def apply_review_action(storage: Storage, message_id: str, action: str, policy: dict, *,
                        department: str | None = None, subject: str | None = None, body: str | None = None,
                        email: IncomingEmail | None = None, decision: FinalDecision | None = None) -> dict:
    item = storage.get_queue_item(message_id)
    if item is None:
        raise ReviewError("Queue item not found", 404)
    if item["mailbox"] not in {"human_review", "security_review"}:
        raise ReviewError("Item is not in a review queue", 409)
    if action not in REVIEW_ACTIONS:
        raise ReviewError(f"Unsupported review action: {action}", 400)

    if action == "approve":
        _discard_open_draft(item)
        return _route_to(storage, item, item["proposed_department"] or "None", "human_approved")
    if action == "reclassify":
        if department not in policy["departments"]:
            raise ReviewError("A valid department is required to reclassify", 422)
        _discard_open_draft(item)
        return _route_to(storage, item, department, "human_reclassified")
    if action == "reject":
        _discard_open_draft(item)
        return _route_to(storage, item, "None", "human_rejected")

    # request_information: the reviewer edits the follow-up; it still needs approval in the Outbox before sending.
    if email is None:
        raise ReviewError("Original email unavailable", 409)
    base = suggested_follow_up(email, decision)
    final_subject = (subject if subject is not None else base.subject).strip()
    final_body = (body if body is not None else base.body).strip()
    if not final_body:
        raise ReviewError("Follow-up email body must not be empty", 422)
    gap = effective_gap(decision) if decision else None
    draft = outbox.create_draft(
        message_id, item["run_id"], _address(email.sender), final_subject, final_body,
        reason="information_requested_by_reviewer", gap=gap.model_dump() if gap else None,
        original_subject=email.subject,
    )
    storage.update_queue_item(message_id, "human_requested_information", mailbox="follow_up",
                              state="follow_up_draft_ready", outbox_id=draft["outbox_id"])
    return storage.get_queue_item(message_id)


def approve_outbox(storage: Storage, outbox_id: str) -> dict:
    try:
        sent = outbox.approve(outbox_id)
    except outbox.OutboxError as error:
        raise ReviewError(str(error), 409)
    if storage.get_queue_item(sent["message_id"]):
        storage.update_queue_item(sent["message_id"], "follow_up_sent", mailbox="follow_up",
                                  state="follow_up_sent", outbox_id=outbox_id)
        storage.update_queue_item(sent["message_id"], "awaiting_customer_response", mailbox="follow_up",
                                  state="awaiting_customer_response")
    return sent


def discard_outbox(storage: Storage, outbox_id: str) -> dict:
    try:
        discarded = outbox.discard(outbox_id)
    except outbox.OutboxError as error:
        raise ReviewError(str(error), 409)
    if storage.get_queue_item(discarded["message_id"]):
        storage.update_queue_item(discarded["message_id"], "follow_up_discarded", mailbox="human_review",
                                  state="awaiting_human_review")
    return discarded


def edit_outbox(outbox_id: str, subject: str | None, body: str | None) -> dict:
    try:
        return outbox.edit(outbox_id, subject, body)
    except outbox.OutboxError as error:
        raise ReviewError(str(error), 409 if "already" in str(error) else 422)


def review_context(email: IncomingEmail, decision: dict | None) -> dict:
    """Read-only facts shown next to a review item: only for a backend-verified sender identity."""
    identity = resolve_identity(email.sender)
    customer = order = None
    cases: list[dict] = []
    if identity.status == "verified":
        customer = next((c for c in load_json("customers.json") if c["customer_id"] == identity.customer_id), None)
        order_id = (decision or {}).get("order_id")
        order = next((o for o in load_json("orders.json")
                      if order_id and o["order_id"] == str(order_id) and o["customer_id"] == identity.customer_id),
                     None)
        cases = [c for c in load_json("cases.json") if c["customer_id"] == identity.customer_id]
    return {"identity": identity.model_dump(), "customer": customer, "order": order, "cases": cases}
