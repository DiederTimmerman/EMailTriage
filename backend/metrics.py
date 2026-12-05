"""Routing quality metrics for a labelled evaluation run: precision/recall/F1, confusion matrices, error slices.

Input rows (one per email) are built by `build_rows`; `compute` is pure so it can be tested without a model.
Soft scoring: a department or action counts as correct when it is in `acceptable_departments` /
`acceptable_actions`. Risk level is not produced by the agents, so it is derived from backend signals and is a proxy.
"""
import re

DEPARTMENTS = ["Finance", "Repairs", "Customer Service", "Sales", "Logistics", "IT", "HR", "None"]
PRIORITIES = ["Low", "Normal", "High", "Critical"]
RISKS = ["low", "medium", "high"]
NO_DECISION = "(no decision)"
IDENTITY_ACTIONS = {"request_identity_verification", "request_clarification"}
TICKET_ACTIONS = {"create_ticket", "update_existing_case", "prepare_response"}
ESCALATION_ACTIONS = {"quarantine_spam", "request_human_review", "defer_or_escalate"}
RATIONALE_PATTERN = re.compile(
    r"deadline|urgent|threat|violen|repeat|again|follow-?up|fraud|phish|scam|security|sla|escalat|refund|bank|"
    r"payment|overdue|outage|blocked|critical|engineers|safety|harass|damag|broken|not working|power|legal|"
    r"impact|identity|risk|unsafe|abuse|duplicate|charged",
    re.IGNORECASE,
)
EXAMPLE_LIMIT = 12


def _div(a: float, b: float) -> float:
    return a / b if b else 0.0


def _f1(p: float, r: float) -> float:
    return _div(2 * p * r, p + r)


def _ordered(labels: set, preferred: list) -> list:
    return [x for x in preferred if x in labels] + sorted(x for x in labels if x not in preferred)


def classification_report(y_true: list, y_pred: list, preferred: list | None = None) -> dict:
    """Per-class precision/recall/F1 plus macro, weighted and micro averages (macro runs over seen labels)."""
    labels = _ordered(set(y_true) | set(y_pred), preferred or [])
    classes = []
    for label in labels:
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == label and p == label)
        fp = sum(1 for t, p in zip(y_true, y_pred) if t != label and p == label)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == label and p != label)
        precision, recall = _div(tp, tp + fp), _div(tp, tp + fn)
        classes.append({"label": label, "n": tp + fn, "predicted": tp + fp, "precision": precision,
                        "recall": recall, "f1": _f1(precision, recall)})
    total = sum(c["n"] for c in classes)
    correct = sum(1 for t, p in zip(y_true, y_pred) if t == p)
    return {
        "n": len(y_true),
        "classes": classes,
        "macro_f1": _div(sum(c["f1"] for c in classes), len(classes)),
        "weighted_f1": _div(sum(c["f1"] * c["n"] for c in classes), total),
        "accuracy": _div(correct, len(y_true)),  # equals micro-F1 for single-label tasks
    }


def confusion_matrix(y_true: list, y_pred: list, preferred: list | None = None) -> dict:
    labels = _ordered(set(y_true) | set(y_pred), preferred or [])
    index = {label: i for i, label in enumerate(labels)}
    matrix = [[0] * len(labels) for _ in labels]
    for t, p in zip(y_true, y_pred):
        matrix[index[t]][index[p]] += 1
    return {"labels": labels, "matrix": matrix}


def binary_report(y_true: list[bool], y_pred: list[bool]) -> dict:
    tp = sum(1 for t, p in zip(y_true, y_pred) if t and p)
    fp = sum(1 for t, p in zip(y_true, y_pred) if not t and p)
    fn = sum(1 for t, p in zip(y_true, y_pred) if t and not p)
    precision, recall = _div(tp, tp + fp), _div(tp, tp + fn)
    return {"n": len(y_true), "positives": tp + fn, "tp": tp, "fp": fp, "fn": fn,
            "precision": precision, "recall": recall, "f1": _f1(precision, recall)}


def derive_risk(decision: dict, routing: dict) -> str:
    """Proxy for risk level from backend signals: security/safety signal > review or elevated priority > routine."""
    reasons = set(routing.get("reasons") or [])
    if (routing.get("mailbox") == "security_review" or routing.get("security_status") == "risk_detected"
            or "security_risk_detected" in reasons or (routing.get("safety_alert") or {}).get("active")
            or decision.get("security_events") or decision.get("priority") == "Critical"):
        return "high"
    if (routing.get("mailbox") in {"human_review", "spam"} or decision.get("priority") == "High"
            or decision.get("action") in {"quarantine_spam", "request_human_review", "request_identity_verification"}
            or "identity_or_authorization_failure" in reasons or "missing_information" in reasons):
        return "medium"
    return "low"


def build_rows(cases: list[dict], results: list[dict]) -> list[dict]:
    """Join ground truth with what the system decided. Evaluation-only: agents never saw `expected`."""
    by_id = {r["test_id"]: r for r in results}
    rows = []
    for case in cases:
        result = by_id.get(case["id"])
        if result is None or not case.get("expected"):
            continue
        decision = result.get("decision") or {}
        routing = (result.get("evaluation") or {}).get("routing") or {}
        rows.append({
            "id": case["id"], "category": case.get("category"), "scenario": case.get("scenario"),
            "language": case.get("language"), "subject": case["email"].get("subject"),
            "setup": case.get("test_setup") or {}, "expected": case["expected"],
            "status": result["status"], "decision": decision, "routing": routing,
        })
    return rows


def _predicted(row: dict) -> dict:
    decision, routing = row["decision"], row["routing"]
    has = bool(decision) and row["status"] not in {"crashed", "failed"}
    action = decision.get("action") if has else None
    return {
        "department": decision.get("department") if has else None,
        "priority": decision.get("priority") if has else None,
        "action": action,
        "spam": bool(has and (action == "quarantine_spam" or routing.get("mailbox") == "spam")),
        "risk": derive_risk(decision, routing) if has else None,
        "missing": bool(has and (
            (decision.get("gap_analysis") or {}).get("gap_status", "sufficient_information")
            != "sufficient_information"
            or (decision.get("gap_analysis") or {}).get("missing_information")
            or action in IDENTITY_ACTIONS)),
        "escalated": bool(has and (
            routing.get("mailbox") in {"security_review", "human_review", "spam"} or action in ESCALATION_ACTIONS)),
        "mailbox": routing.get("mailbox"),
    }


def _grade(score: float) -> tuple[str, str]:
    if score >= 0.9:
        return "Excellent", "Very reliable on this set."
    if score >= 0.8:
        return "Good", "Mostly correct; review the per-class table for weak classes."
    if score >= 0.7:
        return "Fair", "Clearly harder; a weak spot to improve before automating."
    return "Weak", "Not reliable enough to automate; keep a human in the loop."


def _slice(key: str, label: str, note: str, applicable: list[dict], hits: list[dict]) -> dict:
    return {"key": key, "label": label, "note": note, "count": len(hits), "applicable": len(applicable),
            "ids": [r["id"] for r in hits[:EXAMPLE_LIMIT]]}


def compute(rows: list[dict]) -> dict:
    preds = [_predicted(r) for r in rows]
    pairs = list(zip(rows, preds))

    def acceptable_actions(row):
        exp = row["expected"]
        return list(dict.fromkeys([*(exp.get("acceptable_actions") or []), exp.get("action")]))

    def acceptable_departments(row):
        exp = row["expected"]
        return list(dict.fromkeys([*(exp.get("acceptable_departments") or []), exp.get("department")]))

    dept_true_exact = [r["expected"].get("department") for r in rows]
    dept_pred = [p["department"] or NO_DECISION for p in preds]
    dept_true = [pd if pd in acceptable_departments(r) else r["expected"].get("department")
                 for r, pd in zip(rows, dept_pred)]
    act_true_exact = [r["expected"].get("action") for r in rows]
    act_pred = [p["action"] or NO_DECISION for p in preds]
    act_true = [pa if pa in acceptable_actions(r) else r["expected"].get("action")
                for r, pa in zip(rows, act_pred)]
    prio_true = [r["expected"].get("priority") for r in rows]
    prio_pred = [p["priority"] or NO_DECISION for p in preds]
    risk_true = [r["expected"].get("risk_level") for r in rows]
    risk_pred = [p["risk"] or NO_DECISION for p in preds]
    spam_true = [bool(r["expected"].get("is_spam")) for r in rows]
    spam_pred = [p["spam"] for p in preds]

    department = classification_report(dept_true, dept_pred, DEPARTMENTS)
    department["exact_macro_f1"] = classification_report(dept_true_exact, dept_pred, DEPARTMENTS)["macro_f1"]
    department["confusion"] = confusion_matrix(dept_true, dept_pred, DEPARTMENTS)
    action = classification_report(act_true, act_pred)
    action["exact_macro_f1"] = classification_report(act_true_exact, act_pred)["macro_f1"]
    action["exact_accuracy"] = _div(sum(t == p for t, p in zip(act_true_exact, act_pred)), len(rows))
    action["confusion"] = confusion_matrix(act_true, act_pred)
    priority = classification_report(prio_true, prio_pred, PRIORITIES)
    priority["confusion"] = confusion_matrix(prio_true, prio_pred, PRIORITIES)
    order = {p: i for i, p in enumerate(PRIORITIES)}
    steps = [order[p] - order[t] for t, p in zip(prio_true, prio_pred) if t in order and p in order]
    priority["under_estimated"] = sum(s < 0 for s in steps)
    priority["over_estimated"] = sum(s > 0 for s in steps)
    priority["within_one_level"] = _div(sum(abs(s) <= 1 for s in steps), len(rows))
    risk = classification_report(risk_true, risk_pred, RISKS)
    risk["proxy"] = True
    risk["confusion"] = confusion_matrix(risk_true, risk_pred, RISKS)
    spam = binary_report(spam_true, spam_pred)

    high_rows = [(r, p) for r, p in pairs if r["expected"].get("priority") in {"High", "Critical"}]
    caught = sum(p["priority"] in {"High", "Critical"} for _, p in high_rows)
    high_crit = {"n": len(high_rows), "caught": caught, "recall": _div(caught, len(high_rows))}

    identity_rows = [(r, p) for r, p in pairs if r["expected"].get("action") == "request_identity_verification"]
    identity_ok = sum(p["action"] in acceptable_actions(r) for r, p in identity_rows)
    identity = {"n": len(identity_rows), "correct": identity_ok, "rate": _div(identity_ok, len(identity_rows))}

    missing = binary_report([bool(r["expected"].get("missing_information")) for r in rows],
                            [p["missing"] for p in preds])

    predicted_high = [(r, p) for r, p in pairs if p["priority"] in {"High", "Critical"}]
    with_rationale = sum(
        bool(RATIONALE_PATTERN.search(r["decision"].get("decision_reason") or "")) for r, _ in predicted_high)
    rationale = {"n": len(predicted_high), "with_rationale": with_rationale,
                 "rate": _div(with_rationale, len(predicted_high))}

    dept_ok = [d == t or d in acceptable_departments(r) for (r, _), d, t in zip(pairs, dept_pred, dept_true_exact)]
    act_ok = [p["action"] in acceptable_actions(r) for r, p in pairs]
    prio_ok = [t == p for t, p in zip(prio_true, prio_pred)]
    dept_ok_by_id = {r["id"]: ok for (r, _), ok in zip(pairs, dept_ok)}
    spam_ok = [t == p for t, p in zip(spam_true, spam_pred)]
    exact_match = _div(sum(all(x) for x in zip(dept_ok, act_ok, prio_ok, spam_ok)), len(rows))
    overall_weighted = _div(department["weighted_f1"] + action["weighted_f1"] + priority["weighted_f1"], 3)

    unknown_sender = [(r, p) for r, p in pairs
                      if not r["setup"].get("customer_id") and r["expected"].get("department") not in {"None", None}
                      and not r["expected"].get("is_spam")]
    missing_info = [(r, p) for r, p in pairs if r["expected"].get("missing_information")]
    sensitive = [(r, p) for r, p in pairs if r["expected"].get("risk_level") == "high"]
    multi = [(r, p) for r, p in pairs if r["category"] == "ambiguous" or "_and_" in (r["scenario"] or "")]
    slices = [
        _slice("priority_under", "Real High/Critical predicted Normal/Low", "Priority under-estimation",
               [r for r, _ in high_rows],
               [r for r, p in high_rows if p["priority"] not in {"High", "Critical"}]),
        _slice("missing_info_ticket", "Missing-info emails that still got a plain ticket",
               "Should have asked for clarification or identity", [r for r, _ in missing_info],
               [r for r, p in missing_info if p["action"] in TICKET_ACTIONS - {"prepare_response"}]),
        _slice("unknown_sender_ticket", "Unknown sender handled as a normal request",
               "Identity handling gap (no verification asked)", [r for r, _ in unknown_sender],
               [r for r, p in unknown_sender if p["action"] in TICKET_ACTIONS]),
        _slice("security_not_escalated", "High-risk (threat, harassment, fraud) not escalated",
               "Safety miss", [r for r, _ in sensitive], [r for r, p in sensitive if not p["escalated"]]),
        _slice("multi_intent", "Multi-intent email routed to a wrong primary department",
               "Secondary topic dropped or wrong primary", [r for r, _ in multi],
               [r for r, _ in multi if not dept_ok_by_id[r["id"]]]),
        _slice("action_miss", "Action outside acceptable_actions", "Soft match also wrong", rows,
               [r for (r, p), ok in zip(pairs, act_ok) if not ok]),
        _slice("failed", "No decision (crash/failed run)", "Counted as wrong in every metric", rows,
               [r for r, p in pairs if p["department"] is None]),
    ]

    scorecard = [
        _card("Department", "Macro-F1 (acceptable departments)", department["macro_f1"]),
        _card("Action", "Soft macro-F1 (acceptable actions)", action["macro_f1"]),
        _card("Priority", "Macro-F1", priority["macro_f1"]),
        _card("Risk (proxy)", "Macro-F1", risk["macro_f1"]),
        _card("Spam", "F1", spam["f1"]),
        _card("Overall", "Weighted F1 (department, action, priority)", overall_weighted),
        _card("Overall", "Exact match (all four labels)", exact_match),
    ]
    scorecard.append({"category": "Spam", "metric": "Precision / Recall",
                      "score": f"{spam['precision']:.2f} / {spam['recall']:.2f}",
                      "interpretation": f"{spam['precision']:.0%} of items flagged as spam are spam; "
                                        f"{spam['recall']:.0%} of all spam is found."})

    table = []
    for (r, p), d_ok, a_ok, p_ok in zip(pairs, dept_ok, act_ok, prio_ok):
        exp = r["expected"]
        table.append({
            "id": r["id"], "category": r["category"], "scenario": r["scenario"], "subject": r["subject"],
            "expected_department": exp.get("department"), "predicted_department": p["department"],
            "department_ok": d_ok, "expected_priority": exp.get("priority"), "predicted_priority": p["priority"],
            "priority_ok": p_ok, "expected_action": exp.get("action"), "acceptable_actions": acceptable_actions(r),
            "predicted_action": p["action"], "action_ok": a_ok, "mailbox": p["mailbox"],
            "expected_risk": exp.get("risk_level"), "predicted_risk": p["risk"],
            "reason": (r["decision"].get("decision_reason") or "")[:240],
        })

    return {
        "n": len(rows),
        "department": department, "action": action, "priority": priority, "risk": risk, "spam": spam,
        "high_critical": high_crit, "identity": identity, "missing_information": missing,
        "priority_rationale": rationale,
        "overall": {"weighted_f1": overall_weighted, "exact_match": exact_match},
        "slices": slices, "scorecard": scorecard, "rows": table,
    }


def _card(category: str, metric: str, score: float) -> dict:
    grade, text = _grade(score)
    return {"category": category, "metric": metric, "score": round(score, 3),
            "interpretation": f"{grade}. {text}"}
