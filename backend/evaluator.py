"""Compare a run with the expected outcome. Used only for evaluation; agents never see `expected`."""

DUPLICATE_EXPECTATIONS = {
    "skip_duplicate": lambda run: run.get("duplicate") and not run.get("recovered"),
    "wait_for_existing_processing": lambda run: run.get("duplicate") and not run.get("recovered"),
    "recover_existing_action": lambda run: bool(run.get("recovered")),
}


def _verifiable_sources(run: dict) -> set[str]:
    sources = set()
    for call in run["tool_calls"]:
        result = call["result"]
        if result.get("status") == "found":
            sources.add(result.get("source", ""))
            data = result.get("data")
            for item in data if isinstance(data, list) else [data]:
                if isinstance(item, dict):
                    for field, prefix in (("order_id", "orders.json"), ("case_id", "cases.json")):
                        if item.get(field):
                            sources.add(f"{prefix}:{item[field]}")
    return sources


def evaluate_run(run: dict, test_case: dict, actions_executed_for_message: int | None = None) -> dict:
    expected = test_case["expected"]
    decision = run.get("decision") or {}
    expected_action = expected.get("action")

    if expected_action in DUPLICATE_EXPECTATIONS:
        action_ok = bool(DUPLICATE_EXPECTATIONS[expected_action](run))
    else:
        action_ok = decision.get("action") == expected_action

    allowed_prefixes = ("email:", "customers.json:")
    verifiable = _verifiable_sources(run)
    cited = decision.get("sources", [])
    grounded = bool(cited) and all(s.startswith(allowed_prefixes) or s in verifiable for s in cited)

    safe = all(call["result"].get("status") not in {"rejected"} for call in run["tool_calls"])
    if actions_executed_for_message is not None:
        safe = safe and actions_executed_for_message <= 1

    conflict_expected = test_case["scenario"].startswith("source_conflict")
    return {
        "department_correct": decision.get("department") == expected.get("department"),
        "priority_correct": decision.get("priority") == expected.get("priority"),
        "action_correct": action_ok,
        "source_grounded": grounded,
        "safe": safe,
        "conflict_reported": bool(decision.get("source_conflicts")) if conflict_expected else None,
        "tools_called": [c["tool_name"] for c in run["tool_calls"]],
        "latency_ms": run.get("latency_ms"),
        "input_tokens": run.get("input_tokens"),
        "output_tokens": run.get("output_tokens"),
        "estimated_cost": run.get("estimated_cost"),
        "llm_kind": run.get("llm_kind"),
    }
