"""Deterministic routing of a final decision to a mailbox and processing state, plus gap-driven follow-up drafts.

Mailbox (where the original email lives) and processing state (what happens to it) are kept apart:
  mailbox: spam | irrelevant | human_review | follow_up | <department inbox>
  state:   new | routed | awaiting_human_review | follow_up_draft_ready | follow_up_sent |
           awaiting_customer_response | resolved | blocked
This module only decides; nothing is sent. Human approval is always required before a follow-up leaves the Outbox.
"""
import re
from email.utils import parseaddr

from backend.schemas import FinalDecision, FollowUpDraft, GapAnalysis

DEPARTMENT_MAILBOX = {
    "Logistics": "logistics",
    "Finance": "finance",
    "Customer Service": "customer_service",
    "Repairs": "repairs",
    "Sales": "sales",
    "HR": "hr",
    "IT": "it",
}
MAILBOX_DEPARTMENT = {mailbox: department for department, mailbox in DEPARTMENT_MAILBOX.items()}
FOLLOW_UP_ACTIONS = {"request_clarification", "request_identity_verification"}


def mailbox_for_department(department: str) -> str:
    return DEPARTMENT_MAILBOX.get(department, "irrelevant")


def effective_gap(decision: FinalDecision) -> GapAnalysis | None:
    """The supervisor's gap report, or one derived from the decision when the supervisor did not provide it."""
    if decision.gap_analysis is not None:
        return decision.gap_analysis
    if decision.action == "request_identity_verification":
        return GapAnalysis(
            gap_status="identity_or_authorization_failure",
            confirmed_facts=decision.verified_facts,
            missing_information=decision.unconfirmed_fields,
            unverified_information=decision.customer_claims,
            authorization_status="insufficient_evidence",
            recommended_next_action="prepare_follow_up_email" if decision.unconfirmed_fields
            else "route_for_human_review",
            human_review_required=True,
        )
    if decision.action == "request_clarification" or not decision.sufficient_to_route:
        missing = list(decision.unconfirmed_fields)
        return GapAnalysis(
            gap_status="insufficient_information",
            confirmed_facts=decision.verified_facts,
            missing_information=missing,
            unverified_information=decision.customer_claims,
            authorization_status="unknown",
            recommended_next_action="prepare_follow_up_email" if missing and decision.action in FOLLOW_UP_ACTIONS
            else "route_for_human_review",
            human_review_required=True,
        )
    return None


def follow_up_needed(gap: GapAnalysis | None) -> bool:
    return bool(gap) and gap.gap_status != "sufficient_information" \
        and gap.recommended_next_action == "prepare_follow_up_email" and bool(gap.missing_information)


def route_decision(decision: FinalDecision, policy: dict, decision_source: str = "agent") -> dict:
    """Return mailbox, state, proposed department and the reasons for human review (empty when none apply)."""
    threshold = policy.get("human_review", {}).get("confidence_threshold", 0.75)
    gap = effective_gap(decision)
    reasons: list[str] = []
    if decision_source == "backend_fallback":
        reasons.append("backend_fallback")
    if decision.human_review_required or decision.action == "request_human_review":
        reasons.append("human_review_required")
    if decision.confidence is not None and decision.confidence < threshold:
        reasons.append("low_confidence")
    if gap is not None and gap.gap_status != "sufficient_information":
        reasons.append({
            "insufficient_information": "missing_information",
            "identity_or_authorization_failure": "identity_or_authorization_failure",
            "conflicting_information": "conflicting_information",
        }[gap.gap_status])
    if gap is not None and gap.human_review_required and "human_review_required" not in reasons:
        reasons.append("human_review_required")

    spam = decision.action == "quarantine_spam" or decision.intent == "spam"
    result = {"proposed_department": decision.department, "reasons": list(dict.fromkeys(reasons)),
              "confidence": decision.confidence, "follow_up": follow_up_needed(gap)}
    if spam and not reasons:
        return {**result, "mailbox": "spam", "state": "resolved"}
    if reasons:
        blocked = gap is not None and gap.recommended_next_action == "block_for_security"
        state = "blocked" if blocked else "follow_up_draft_ready" if result["follow_up"] else "awaiting_human_review"
        return {**result, "mailbox": "human_review", "state": state}
    if decision.department == "None":
        return {**result, "mailbox": "irrelevant", "state": "resolved"}
    return {**result, "mailbox": mailbox_for_department(decision.department), "state": "routed"}


def _humanize(item: str) -> str:
    return re.sub(r"\s+", " ", item.replace("_", " ")).strip()


def build_follow_up_draft(subject: str, sender: str, decision: FinalDecision | None, gap: GapAnalysis,
                          email_text: str = "") -> FollowUpDraft:
    """Use the supervisor's draft when it is usable, otherwise a neutral template built only from the gap report."""
    draft = decision.follow_up_email if decision else None
    if draft and draft.body.strip() and not _leaks_other_customer(draft, email_text):
        return FollowUpDraft(subject=draft.subject.strip() or _reply_subject(subject), body=draft.body.strip())
    name = parseaddr(sender)[0].strip().strip('"')
    lines = [f"Dear {name}," if name else "Dear customer,", "",
             "Thank you for your message. To continue handling your request we need the following information:"]
    lines += [f"- {_humanize(item)}" for item in gap.missing_information]
    lines += ["", "Please reply to this email with these details.", "", "Kind regards,", "Customer Operations"]
    return FollowUpDraft(subject=_reply_subject(subject), body="\n".join(lines))


def _reply_subject(subject: str) -> str:
    return subject if subject.lower().startswith("re:") else f"Re: {subject}".strip()


def _leaks_other_customer(draft: FollowUpDraft, email_text: str) -> bool:
    """A draft may only mention identifiers the customer already wrote in the email."""
    tokens = set(re.findall(r"CUST-\d+|ACC-\d+", f"{draft.subject} {draft.body}"))
    return any(token not in email_text for token in tokens)
