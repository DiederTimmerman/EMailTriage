import asyncio

from backend.mock_system import MockSystem, ToolGateway, resolve_identity
from backend.planner import execute_plan, select_initial_tools
from backend.schemas import ClassificationResult


def run(sender, **fields):
    identity = resolve_identity(sender)
    classification = ClassificationResult(provisional_department="Finance", confidence=0.9, **fields)
    gateway = ToolGateway(MockSystem(), identity)
    plan = asyncio.run(execute_plan(classification, identity, gateway))
    return plan, [t["tool"] for t in plan["calls"]]


def test_invoice_dispute_uses_invoice_and_order_only():
    plan, tools = run(
        "fatima@idrissi-consultancy.nl", intent="invoice_dispute",
        references_in_email={"order_ids": ["45837"], "invoice_ids": ["INV-2026-1801"]},
        information_needs=["check_billed_items"],
    )
    assert set(tools) == {"get_invoice", "get_order"}


def test_phone_without_model_looks_up_order_then_video():
    plan, tools = run(
        "emma.visser@vissermedical.nl", intent="device_troubleshooting",
        explanation="phone cannot connect to wifi", information_needs=["troubleshooting_steps"],
    )
    assert tools == ["search_orders", "search_support_videos"]
    assert plan["calls"][1]["stage"] == 2 and plan["video_found"]
    assert plan["calls"][1]["mock"] is True
    assert plan["calls"][1]["evidence"] == "support_videos.json:VID-X1-002"


def test_routing_only_makes_no_calls():
    _, tools = run("emma.visser@vissermedical.nl", intent="general_question", processing_purpose="routing_only")
    assert tools == []


def test_unverified_identity_blocks_retrieval():
    plan, tools = run("stranger@unknown-domain.com", intent="device_troubleshooting")
    assert tools == [] and plan["identity_blocked"]


def test_multiple_products_not_guessed(monkeypatch):
    from backend import planner
    from backend.planner import plan_followups
    monkeypatch.setattr(planner, "support_catalog", lambda: [
        {"product_name": "VIEF X1 smartphone"}, {"product_name": "Diagnostic Tablet"}])
    c = ClassificationResult(provisional_department="Repairs", intent="device_troubleshooting")
    orders = {"data": [{"order_id": "1", "items": [{"product_name": "VIEF X1 smartphone"}, {"product_name": "Diagnostic Tablet"}]}]}
    assert plan_followups(c, {"search_orders": orders}) == ([], "multiple_products")


def test_video_not_given_for_product_not_owned():
    gateway = ToolGateway(MockSystem(), resolve_identity("jan.devries@devriesinstallatie.nl"))
    result = gateway.call("search_support_videos", {"product": "VIEF X1 smartphone", "question": "battery"})
    assert result["status"] == "not_found_or_not_authorized"
