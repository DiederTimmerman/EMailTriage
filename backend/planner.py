"""Rule-based retrieval planner and bounded plan executor.

The planner decides WHICH read-only tools are needed for an email (classifier output is provisional),
the executor validates the plan against backend policy and runs it through the ToolGateway:
stage 1 in parallel, stage 2 (dependent calls) built from stage-1 results. The model never executes code.
"""
import asyncio
import re
import time
from dataclasses import dataclass, field

from backend.mock_system import ToolGateway
from backend.schemas import ClassificationResult, TrustedIdentity
from backend.tools import load_json, support_catalog

DEFAULT_TOOL_BUDGET = 4
SENSITIVE_ARGS = {"purchase_order_number"}

INVOICE_INTENTS = {"invoice_dispute", "invoice_question", "duplicate_charge", "payment_confirmation", "credit_note_request"}
DEVICE_INTENTS = {"device_troubleshooting", "repair_or_warranty_request"}
ORDER_INTENTS = {"delivery_issue", "order_status", "order_change"}


@dataclass
class ToolStep:
    tool: str
    reason: str
    stage: int = 1
    arguments: dict = field(default_factory=dict)


def _refs(c: ClassificationResult, key: str) -> list[str]:
    values = c.references_in_email.get(key) or c.references.get(key) or []
    return [str(v) for v in (values if isinstance(values, list) else [values]) if v]


def select_initial_tools(c: ClassificationResult, identity: TrustedIdentity) -> list[ToolStep]:
    """Stage-1 steps. Arguments are only taken from what the email mentions; the gateway injects customer_id."""
    if c.processing_purpose == "routing_only" or identity.status != "verified":
        return []
    needs, intent = set(c.information_needs), c.intent
    orders, invoices, cases = _refs(c, "order_ids"), _refs(c, "invoice_ids"), _refs(c, "case_ids")
    pos = _refs(c, "purchase_order_numbers")
    steps: list[ToolStep] = []

    def add(tool, reason, **arguments):
        steps.append(ToolStep(tool, reason, 1, arguments))

    if intent in INVOICE_INTENTS:
        if invoices:
            add("get_invoice", "invoice id mentioned in email", invoice_id=invoices[0])
        elif pos:
            add("find_invoice_by_purchase_order", "purchase order mentioned in email", purchase_order_number=pos[0])
        if "check_billed_items" in needs and orders:
            add("get_order", "billed items need the order", order_id=orders[0])
        if cases:
            add("get_case", "existing case mentioned", case_id=cases[0])
    elif intent in DEVICE_INTENTS:
        if orders:
            add("get_order", "order mentioned; confirms ownership and product", order_id=orders[0])
        elif not c.product_in_email:
            add("search_orders", "no order or product in email; find the device in the customer's orders")
        else:
            add("search_orders", "confirm the customer ordered the named product", product=c.product_in_email)
        if cases:
            add("get_case", "existing case mentioned", case_id=cases[0])
        elif "existing_case_context" in needs:
            add("list_customer_cases", "existing case context needed")
    elif intent in ORDER_INTENTS:
        if orders:
            add("get_order", "order mentioned in email", order_id=orders[0])
        else:
            add("search_orders", "no order id in email; search internally before asking the customer")
    elif intent in {"refund_status", "complaint"}:
        if cases:
            add("get_case", "existing case mentioned", case_id=cases[0])
        else:
            add("list_customer_cases", "history needed to judge the complaint/refund")
        if intent == "complaint" and "relevant_order_context" in needs and orders:
            add("get_order", "order context for the complaint", order_id=orders[0])
    else:
        if orders:
            add("get_order", "order mentioned in email", order_id=orders[0])
        if cases:
            add("get_case", "case mentioned in email", case_id=cases[0])
    return steps


def plan_followups(c: ClassificationResult, results: dict[str, dict]) -> tuple[list[ToolStep], str | None]:
    """Stage-2 steps from stage-1 results. Returns (steps, ambiguity) - never picks between several products."""
    if c.intent not in DEVICE_INTENTS and c.intent != "device_troubleshooting":
        return [], None
    products: dict[str, str] = {}
    for tool in ("get_order", "search_orders"):
        data = (results.get(tool) or {}).get("data")
        for order in ([data] if isinstance(data, dict) else data or []):
            for item in order.get("items", []):
                products[item["product_name"]] = order.get("order_id", "")
    if c.product_in_email:
        named = [p for p in products if c.product_in_email.lower() in p.lower() or p.lower() in c.product_in_email.lower()]
        products = {p: products[p] for p in named}
    else:
        # Only products with support content are candidates for a troubleshooting lookup.
        supported = {p["product_name"] for p in support_catalog()}
        products = {p: o for p, o in products.items() if p in supported}
    if len(products) > 1:
        return [], "multiple_products"
    if not products:
        return [], None
    product = next(iter(products))
    question = " ".join(filter(None, [c.explanation, c.intent, *c.information_needs]))
    return [ToolStep("search_support_videos", f"product {product} resolved from order", 2,
                     {"product": product, "question": question})], None


def redact(arguments: dict) -> dict:
    return {k: ("***" if k in SENSITIVE_ARGS else v) for k, v in arguments.items()}


async def _run(gateway: ToolGateway, step: ToolStep, cache: dict) -> dict:
    key = (step.tool, tuple(sorted(step.arguments.items())))
    started = time.perf_counter()
    cached = key in cache
    if not cached:
        cache[key] = await asyncio.to_thread(gateway.call, step.tool, step.arguments)
    result = cache[key]
    return {
        "tool": step.tool, "reason": step.reason, "stage": step.stage,
        "arguments": redact(step.arguments), "status": result.get("status"), "cached": cached,
        "mock": bool(result.get("mock")), "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        "evidence": result.get("source"), "result": result,
    }


async def execute_plan(classification: ClassificationResult, identity: TrustedIdentity,
                       gateway: ToolGateway, budget: int = DEFAULT_TOOL_BUDGET) -> dict:
    """Validate (identity, budget) then run stage 1 in parallel and stage 2 from its results."""
    trace: list[dict] = []
    steps = select_initial_tools(classification, identity)[:budget]
    cache: dict = {}
    ambiguity = None
    if steps:
        trace += await asyncio.gather(*(_run(gateway, s, cache) for s in steps))
        by_tool = {t["tool"]: t["result"] for t in trace}
        followups, ambiguity = plan_followups(classification, by_tool)
        followups = followups[: max(0, budget - len(trace))]
        if followups:
            trace += await asyncio.gather(*(_run(gateway, s, cache) for s in followups))
    return {
        "calls": trace,
        "ambiguity": ambiguity,
        "identity_blocked": identity.status != "verified",
        "budget": budget,
        "video_found": any(t["tool"] == "search_support_videos" and t["status"] == "found" for t in trace),
    }
