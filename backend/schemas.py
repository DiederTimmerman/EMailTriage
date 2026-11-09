"""Input/output validation shared by single-agent and (later) multi-agent modes."""
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

Department = Literal["Logistics", "Finance", "Customer Service", "None"]
Priority = Literal["Low", "Normal", "High", "Critical"]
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


class FinalDecision(BaseModel):
    """Final decision schema; identical for every approach."""

    department: Department
    priority: Priority
    action: Action
    intent: str
    sufficient_to_route: bool
    human_review_required: bool = False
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
    """Multi-agent step 1. Extracted references are unverified claims."""

    intent: str
    references: dict[str, Any] = Field(default_factory=dict)
    provisional_department: Department
    urgency_signals: list[str] = Field(default_factory=list)
    explanation: str = ""


class VerifiedFact(BaseModel):
    fact: str
    source: str


class ContextResult(BaseModel):
    """Multi-agent step 2: what the read-only tools verified."""

    authorization_status: str
    verified_facts: list[VerifiedFact] = Field(default_factory=list)
    customer_claims: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    conflicting_sources: list[SourceConflict] = Field(default_factory=list)
    existing_case_references: list[str] = Field(default_factory=list)
