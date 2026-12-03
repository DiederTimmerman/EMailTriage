"""Operations dashboard summary: KPIs, risk-scored human review queue, exceptions, workload and funnel.

Pure aggregation over stored runs, queue items and outbox drafts. Nothing here calls a model or changes state.
Risk is a deterministic rule, not a model output, so a supervisor can see why an email is in a tier.
"""
from collections import Counter

from backend import outbox
from backend.routing import DEPARTMENT_MAILBOX
from backend.storage import Storage

REASON_LABELS = {
    "missing_information": "Missing information",
    "low_confidence": "Low confidence classification",
    "medium_confidence_unresolved": "Context did not resolve routing uncertainty",
    "security_risk_detected": "Security risk detected",
    "security_check_unavailable": "Security check unavailable",
    "identity_or_authorization_failure": "Identity not verified",
    "human_review_required": "Flagged for review by the supervisor or policy",
    "conflicting_information": "Conflicting information",
    "backend_fallback": "No usable AI decision (backend fallback)",
}
DEPARTMENT_MAILBOXES = set(DEPARTMENT_MAILBOX.values())
HIGH_PRIORITIES = {"High", "Critical"}


def risk_for(item: dict, decision: dict | None) -> tuple[str, str]:
    """Return (tier, why). High: security, identity, urgent priority or no AI decision. Medium: uncertainty."""
    reasons = set(item.get("reasons") or [])
    decision = decision or {}
    if item.get("mailbox") == "security_review":
        return "high", "Security review required"
    if "backend_fallback" in reasons or not decision:
        return "high", "No usable AI decision"
    if decision.get("security_events") or decision.get("security_status") in {"risk_detected", "unavailable", "failed"}:
        return "high", "Security signal detected"
    if "identity_or_authorization_failure" in reasons:
        return "high", "Sender identity or authorization not verified"
    if decision.get("priority") in HIGH_PRIORITIES:
        return "high", f"{decision['priority']} priority"
    if "conflicting_information" in reasons:
        return "medium", "Sources conflict"
    if {"low_confidence", "medium_confidence_unresolved"} & reasons:
        return "medium", "Low confidence"
    if "missing_information" in reasons:
        return "medium", "Information missing"
    return "low", "Flagged for a routine check"


def _is_auto(item: dict) -> bool:
    return item["mailbox"] in DEPARTMENT_MAILBOXES | {"spam", "irrelevant"}


def build_summary(storage: Storage, total_emails: int, policy: dict) -> dict:
    items = storage.list_queue_items()
    drafts = outbox.list_items()
    runs = {i["message_id"]: storage.get_run(i["run_id"]) for i in items}

    review = [i for i in items if i["mailbox"] == "human_review"]
    security_review = [i for i in items if i["mailbox"] == "security_review"]
    needs_review = review + security_review
    risk, risk_counts = {}, Counter()
    for item in needs_review:
        decision = (runs[item["message_id"]] or {}).get("decision")
        tier, why = risk_for(item, decision)
        risk[item["message_id"]] = {"tier": tier, "why": why}
        risk_counts[tier] += 1

    reasons = Counter(r for i in needs_review for r in i.get("reasons", []))
    missing = Counter()
    for item in needs_review:
        gap = ((runs[item["message_id"]] or {}).get("decision") or {}).get("gap_analysis") or {}
        missing.update(m.strip().lower() for m in gap.get("missing_information", []))

    latencies = [r["latency_ms"] for r in runs.values() if r and r.get("latency_ms")]
    auto = [i for i in items if _is_auto(i)]
    workload = {d: {"routed": 0, "awaiting_review": 0} for d in DEPARTMENT_MAILBOX}
    for item in items:
        department = item.get("proposed_department")
        if department in workload:
            if item["mailbox"] in DEPARTMENT_MAILBOXES:
                workload[department]["routed"] += 1
            elif item["mailbox"] == "human_review":
                workload[department]["awaiting_review"] += 1

    classified = sum(1 for r in runs.values() if r and r.get("decision"))
    pending_drafts = [d for d in drafts if d["status"] == "draft_awaiting_approval"]
    return {
        "kpis": {
            "inbox": total_emails,
            "processed": len(items),
            "human_review": len(review),
            "security_review": len(security_review),
            "drafts_awaiting_approval": len(pending_drafts),
            "avg_processing_seconds": round(sum(latencies) / len(latencies) / 1000, 1) if latencies else None,
            "automation_rate": round(len(auto) / len(items), 3) if items else None,
        },
        "confidence_threshold": policy.get("confidence_routing", {}).get("fast_threshold", 0.85),
        "risk_counts": {tier: risk_counts.get(tier, 0) for tier in ("high", "medium", "low")},
        "risk": risk,
        "exceptions": [{"reason": r, "label": REASON_LABELS.get(r, r), "count": n} for r, n in reasons.most_common()],
        "top_missing_information": [{"item": m, "count": n} for m, n in missing.most_common(5)],
        "workload": workload,
        "funnel": [
            {"step": "Received", "count": total_emails},
            {"step": "Classified", "count": classified},
            {"step": "Routed automatically", "count": len(auto)},
            {"step": "Needs human review", "count": len(review)},
            {"step": "Needs security review", "count": len(security_review)},
            {"step": "Follow-up drafted", "count": len(drafts)},
        ],
    }
