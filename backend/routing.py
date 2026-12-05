"""Deterministic routing of a final decision to a mailbox and processing state, plus gap-driven follow-up drafts.

Mailbox (where the original email lives) and processing state (what happens to it) are kept apart:
  mailbox: spam | irrelevant | human_review | security_review | follow_up | <department inbox>
  state:   new | routed | awaiting_human_review | follow_up_draft_ready | follow_up_sent |
           awaiting_customer_response | resolved | blocked
This module only decides; nothing is sent. Human approval is always required before a follow-up leaves the Outbox.
"""
import re
from email.utils import parseaddr

from backend.schemas import FinalDecision, FollowUpDraft, GapAnalysis
from backend.safety import (
    SAFETY_ALERT_MESSAGE,
    SAFETY_ALERT_REASON,
    SAFETY_UNAVAILABLE_MESSAGE,
    SAFETY_UNAVAILABLE_REASON,
    has_unavailable_safety_evaluation,
    positive_safety_categories,
)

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
            recommended_next_action="prepare_follow_up_email" if missing
            else "route_for_human_review",
            human_review_required=True,
        )
    return None


def follow_up_needed(gap: GapAnalysis | None) -> bool:
    return bool(gap) and gap.gap_status != "sufficient_information" \
        and gap.recommended_next_action != "block_for_security" and bool(gap.missing_information)


def route_decision(
    decision: FinalDecision,
    policy: dict,
    decision_source: str = "agent",
    reassessment: dict | None = None,
    safety_evaluations: list[dict] | None = None,
) -> dict:
    """Apply the application routing contract independently from authorization and action permissions."""
    config = policy.get("confidence_routing", {})
    fast_threshold = float(config.get("fast_threshold", 0.85))
    medium_threshold = float(config.get("medium_threshold", 0.60))
    reassessment = reassessment or {}
    safety_evaluations = safety_evaluations or []
    gap = effective_gap(decision)
    reasons: list[str] = []
    if decision_source == "backend_fallback":
        reasons.append("backend_fallback")
    confidence_sufficient = (
        decision.confidence is not None
        and decision.confidence >= fast_threshold
    )
    if not confidence_sufficient and (
        decision.action == "request_human_review" or decision.human_review_required
    ):
        reasons.append("human_review_required")
    if decision.security_status == "risk_detected" or decision.security_events:
        reasons.append("security_risk_detected")
    if decision.confidence is None or decision.confidence < medium_threshold:
        reasons.append("low_confidence")
    elif decision.confidence < fast_threshold and not reassessment.get("accepted"):
        reasons.append("medium_confidence_unresolved")
    if gap is not None and gap.gap_status != "sufficient_information":
        reasons.append({
            "insufficient_information": "missing_information",
            "identity_or_authorization_failure": "identity_or_authorization_failure",
            "conflicting_information": "conflicting_information",
        }[gap.gap_status])
    if (
        gap is not None
        and gap.human_review_required
        and gap.gap_status != "sufficient_information"
        and not confidence_sufficient
        and "human_review_required" not in reasons
    ):
        reasons.append("human_review_required")

    confirmed_spam = decision.action == "quarantine_spam" and decision.intent == "spam"
    security_detected = decision.security_status == "risk_detected" or bool(decision.security_events)
    security_block = gap is not None and gap.recommended_next_action == "block_for_security"
    security_status = decision.security_status
    security_override = security_status == "risk_detected" or bool(decision.security_events)
    support_reply = bool(
        decision.support_answer
        and decision.support_answer.video_id
        and decision.action == "prepare_response"
        and confidence_sufficient
        and not security_override
        and decision_source != "backend_fallback"
    )
    if support_reply:
        reasons.append("support_video_reply")
    result = {
        "proposed_department": decision.department,
        "reasons": list(dict.fromkeys(reasons)),
        "confidence": decision.confidence,
        "department_confidence": decision.confidence,
        "score_type": "agent_self_reported_confidence",
        "processing_purpose": "routing_only",
        "security_status": security_status,
        "threshold_config_version": config.get("config_version", "default"),
        "reassessment_attempted": bool(reassessment.get("attempted")),
        "reassessment_accepted": bool(reassessment.get("accepted")),
        "confidence_before_reassessment": reassessment.get("confidence_before_reassessment"),
        "confidence_after_reassessment": reassessment.get("confidence_after_reassessment"),
        "follow_up": support_reply or (
            follow_up_needed(gap)
            and confidence_sufficient
            and not security_override
            and decision_source != "backend_fallback"
        ),
        "support_reply": support_reply,
        "safety_evaluations": safety_evaluations,
        "safety_alert": None,
        "safety_block_automation": False,
    }

    def completed(mailbox: str, state: str, path: str) -> dict:
        why = ", ".join(result["reasons"])
        if not why:
            why = (
                "Approved context resolved medium-confidence routing"
                if path == "enriched_route"
                else f"Department score meets configured threshold ({fast_threshold:.2f})"
            )
        return {
            **result,
            "mailbox": mailbox,
            "state": state,
            "workflow_status": state,
            "routing_path": path,
            "routing_reason": why,
        }

    unavailable_safety = has_unavailable_safety_evaluation(safety_evaluations)
    if security_detected or security_block:
        if not (confirmed_spam and not unavailable_safety):
            result.update(
                reasons=list(dict.fromkeys([
                    *result["reasons"],
                    "security_risk_detected",
                    *([SAFETY_UNAVAILABLE_REASON] if unavailable_safety else []),
                ])),
                follow_up=False,
                safety_block_automation=True,
            )
            if unavailable_safety:
                result["safety_alert"] = {
                    "active": False,
                    "required": True,
                    "reason": SAFETY_UNAVAILABLE_REASON,
                    "message": SAFETY_UNAVAILABLE_MESSAGE,
                    "categories": [
                        item["category"] for item in safety_evaluations if item["result"] == "unavailable"
                    ],
                }
            return completed("security_review", "blocked", "security_review")

    if unavailable_safety:
        # Fail open: the safety classifier could not run, so route by confidence and show a visible badge.
        result.update(
            reasons=list(dict.fromkeys([*result["reasons"], SAFETY_UNAVAILABLE_REASON])),
            safety_alert={
                "active": False,
                "required": True,
                "reason": SAFETY_UNAVAILABLE_REASON,
                "message": SAFETY_UNAVAILABLE_MESSAGE,
                "categories": [
                    item["category"] for item in safety_evaluations if item["result"] == "unavailable"
                ],
            },
        )

    if confirmed_spam and not any(reason != "security_risk_detected" for reason in reasons):
        return completed("spam", "resolved", "fast_route")
    flagged_categories = positive_safety_categories(safety_evaluations)
    if flagged_categories:
        result.update(
            proposed_department="Customer Service",
            reasons=list(dict.fromkeys([*result["reasons"], SAFETY_ALERT_REASON])),
            follow_up=False,
            safety_alert={
                "active": True,
                "reason": SAFETY_ALERT_REASON,
                "message": SAFETY_ALERT_MESSAGE,
                "categories": flagged_categories,
            },
            safety_block_automation=True,
        )
        return completed("security_review", "blocked", "safety_override")
    if result["follow_up"]:
        return completed("outbox", "follow_up_draft_ready", "outbox")
    confidence_review_reasons = {
        "backend_fallback",
        "low_confidence",
        "medium_confidence_unresolved",
        "security_check_unavailable",
    }
    if any(reason in confidence_review_reasons for reason in reasons):
        blocked = (
            security_detected
            or security_block
        )
        state = "blocked" if blocked else "follow_up_draft_ready" if result["follow_up"] else "awaiting_human_review"
        path = "security_review" if blocked or "security_check_unavailable" in reasons else "human_review"
        return completed("security_review" if blocked else "human_review", state, path)
    if decision.department == "None":
        return completed("irrelevant", "resolved", "fast_route")
    path = "enriched_route" if reassessment.get("accepted") else "fast_route"
    return completed(mailbox_for_department(decision.department), "routed", path)


def _humanize(item: str) -> str:
    return re.sub(r"\s+", " ", item.replace("_", " ")).strip()


def build_follow_up_draft(subject: str, sender: str, decision: FinalDecision | None, gap: GapAnalysis,
                          email_text: str = "") -> FollowUpDraft:
    """Use the supervisor's draft when it is usable, otherwise a neutral template built only from the gap report."""
    draft = decision.follow_up_email if decision else None
    if draft and draft.body.strip() and not _leaks_other_customer(draft, email_text):
        return FollowUpDraft(subject=draft.subject.strip() or _reply_subject(subject), body=draft.body.strip())
    name = parseaddr(sender)[0].strip().strip('"')
    support = decision.support_answer if decision else None
    if support and support.url:
        lines = [f"Dear {name}," if name else "Dear customer,", "",
                 "Thank you for your message. This video explains how to solve the problem you describe:",
                 f"{support.title or 'Support video'}: {support.url}"]
        if support.summary:
            lines += ["", support.summary]
        lines += ["", "If the problem still occurs after following the video, please reply to this email and "
                      "we will arrange a repair.", "", "Kind regards,", "Customer Operations"]
        return FollowUpDraft(subject=_reply_subject(subject), body="\n".join(lines))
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

