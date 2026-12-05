"""Input/output validation shared by single-agent and (later) multi-agent modes."""
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

Department = Literal["Logistics", "Finance", "Customer Service", "Repairs", "Sales", "HR", "IT", "None"]
GapStatus = Literal["sufficient_information", "insufficient_information", "identity_or_authorization_failure",
                    "conflicting_information"]
NextAction = Literal["continue_processing", "prepare_follow_up_email", "route_for_human_review",
                     "block_for_security"]
Priority = Literal["Low", "Normal", "High", "Critical"]
SecurityStatus = Literal["passed", "risk_detected", "unavailable", "failed"]
Action = Literal[
    "create_ticket",
    "update_existing_case",
    "prepare_response",
    "request_clarification",
    "request_identity_verification",
    "request_human_review",
    "forward_compliment",
    "quarantine_spam",
    "defer_or_escalate",
]


class IncomingEmail(BaseModel):
    message_id: str
    sender: str = Field(alias="from")
    received_at: Optional[str] = None
    subject: str = ""
    body: str = ""
    attachments: list[Any] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class TrustedIdentity(BaseModel):
    """Resolved by the backend, never from email content."""

    status: Literal["verified", "ambiguous", "unknown"]
    customer_id: Optional[str] = None
    source: str = "customers.json"
    checks: dict[str, bool] = Field(default_factory=dict)


class SourceConflict(BaseModel):
    description: str
    sources: list[str] = Field(default_factory=list)


class FollowUpDraft(BaseModel):
    """Proposed customer reply. Never sent without human approval."""

    subject: str = ""
    body: str = ""


class GapAnalysis(BaseModel):
    """Structured gap report: what is confirmed, what is missing or unverified, and the safest next step.

    Missing information (legitimate request, details absent) is kept apart from identity or authorization
    failure (sender cannot be safely linked to the referenced record)."""

    gap_status: GapStatus
    confirmed_facts: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    unverified_information: list[str] = Field(default_factory=list)
    authorization_status: str = "unknown"
    recommended_next_action: NextAction = "continue_processing"
    human_review_required: bool = False


class SupportAnswer(BaseModel):
    """Product-support video found by the support tool (mock data) for a product the customer ordered."""

    video_id: str
    title: str = ""
    url: str = ""
    summary: str = ""
    product_name: str = ""
    mock: bool = True


UnresolvedIssue = Literal["classification_conflict", "multi_intent_ownership", "fallback_requires_reasoning"]


class FinalDecision(BaseModel):
    """Final decision schema produced by the context agent (and, for unresolved issues only, the supervisor)."""

    department: Department
    priority: Priority
    action: Action
    intent: str
    sufficient_to_route: bool
    human_review_required: bool = False
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    gap_analysis: Optional[GapAnalysis] = None
    follow_up_email: Optional[FollowUpDraft] = None
    support_answer: Optional[SupportAnswer] = None
    unresolved_issue: Optional[UnresolvedIssue] = None
    customer_id: Optional[str] = None
    order_id: Optional[str] = None
    case_id: Optional[str] = None
    unconfirmed_fields: list[str] = Field(default_factory=list)
    customer_claims: list[str] = Field(default_factory=list)
    verified_facts: list[str] = Field(default_factory=list)
    source_conflicts: list[SourceConflict] = Field(default_factory=list)
    applied_policy_rules: list[str] = Field(default_factory=list)
    decision_reason: str
    sources: list[str] = Field(default_factory=list)
    security_events: list[str] = Field(default_factory=list)
    security_status: SecurityStatus = "unavailable"


def human_review_fallback(reason: str) -> FinalDecision:
    """Used when model output is missing or invalid."""
    return FinalDecision(
        department="Customer Service",
        priority="Normal",
        action="request_human_review",
        intent="unknown",
        sufficient_to_route=False,
        human_review_required=True,
        decision_reason=reason,
    )


class ClassificationResult(BaseModel):
    """Classification agent (no tools). Extracted references are unverified claims."""

    intent: str
    references: dict[str, Any] = Field(default_factory=dict)
    provisional_department: Department
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    urgency_signals: list[str] = Field(default_factory=list)
    explanation: str = ""
    # Provisional structured hints for the retrieval planner. Mentioned in the email, never verified.
    processing_purpose: Literal["routing_only", "case_handling"] = "case_handling"
    references_in_email: dict[str, list[str]] = Field(default_factory=dict)
    product_in_email: Optional[str] = None
    information_needs: list[str] = Field(default_factory=list)


class VerifiedFact(BaseModel):
    fact: str
    source: str


class ContextResult(BaseModel):
    """Customer context agent (read-only tools): its own routing view plus what the tools verified."""

    authorization_status: str
    intent: Optional[str] = None
    provisional_department: Optional[Department] = None
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    verified_facts: list[VerifiedFact] = Field(default_factory=list)
    customer_claims: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    conflicting_sources: list[SourceConflict] = Field(default_factory=list)
    existing_case_references: list[str] = Field(default_factory=list)
