"""Read-only mock tools, trusted identity and the tool gateway.

The gateway is the only path from a model to data: it validates tool names and
arguments, injects the trusted customer identity (the model can never supply
it), retries transient failures and records every call.
"""
import copy
import time
from email.utils import parseaddr
from typing import Any, Callable

from backend.schemas import TrustedIdentity
from backend.tools import find_customer_by_email, load_json

MAX_TOOL_RETRIES = 2


class TransientToolError(Exception):
    pass


TOOL_DEFINITIONS = [
    {
        "name": "get_order",
        "description": "Get one order of the authenticated customer by order_id.",
        "parameters": {
            "type": "object",
            "properties": {"order_id": {"type": "string"}},
            "required": ["order_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_orders",
        "description": (
            "Search orders of the authenticated customer by optional order_date "
            "(YYYY-MM-DD) and/or product name fragment."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "order_date": {"type": "string"},
                "product": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_invoice",
        "description": "Get one invoice of the authenticated customer by invoice_id.",
        "parameters": {
            "type": "object",
            "properties": {"invoice_id": {"type": "string"}},
            "required": ["invoice_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "find_invoice_by_purchase_order",
        "description": "Find invoices of the authenticated customer by purchase order number.",
        "parameters": {
            "type": "object",
            "properties": {"purchase_order_number": {"type": "string"}},
            "required": ["purchase_order_number"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_case",
        "description": "Get one support case of the authenticated customer by case_id.",
        "parameters": {
            "type": "object",
            "properties": {"case_id": {"type": "string"}},
            "required": ["case_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_customer_cases",
        "description": "List support cases of the authenticated customer.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]

# Only these test_setup keys describe the mock environment's observable state.
ENVIRONMENT_KEYS = {"carrier_status", "proof_of_delivery", "order_system_status"}


def resolve_identity(sender: str) -> TrustedIdentity:
    """Prototype stand-in for authenticated mailbox identity."""
    """Three checks must all pass: known unique sender, active account, registered domain."""
    address = (parseaddr(sender)[1] or sender).strip().lower()
    result = find_customer_by_email(address)
    if result["status"] == "ambiguous":
        return TrustedIdentity(status="ambiguous", checks={"sender_known": False})
    if result["status"] != "found":
        return TrustedIdentity(status="unknown", checks={"sender_known": False})
    customer = result["data"]
    domain = address.rpartition("@")[2]
    registered = {customer.get("contact_email", "").lower().rpartition("@")[2]}
    registered |= {
        c.get("email", "").lower().rpartition("@")[2] for c in customer.get("contacts", []) if c.get("verified")
    }
    checks = {
        "sender_known": True,
        "account_active": str(customer.get("status", "")).lower() == "active",
        "domain_registered": domain in registered,
    }
    if all(checks.values()):
        return TrustedIdentity(status="verified", customer_id=customer["customer_id"], checks=checks)
    return TrustedIdentity(status="unknown", checks=checks)


class MockSystem:
    """Per-run snapshot of the mock systems (isolated from other runs)."""

    def __init__(self, test_setup: dict | None = None, case_updates: list | None = None):
        setup = test_setup or {}
        self.orders = load_json("orders.json")
        self.cases = copy.deepcopy(load_json("cases.json"))
        self.environment = {k: v for k, v in setup.items() if k in ENVIRONMENT_KEYS}
        self.order_lookup_timeout = setup.get("order_lookup_result") == "timeout"
        for update in case_updates or []:
            for case in self.cases:
                if case["case_id"] == update["case_id"]:
                    case.setdefault("updates", []).append(update)

    def _denied(self, source: str) -> dict:
        return {"status": "not_found_or_not_authorized", "data": None, "source": source}

    def _order_view(self, order: dict) -> dict:
        view = dict(order)
        view.update(self.environment)
        return view

    def get_order(self, customer_id: str, order_id: str) -> dict:
        if self.order_lookup_timeout:
            raise TransientToolError("order lookup timed out")
        for order in self.orders:
            if order["order_id"] == str(order_id) and order["customer_id"] == customer_id:
                return {
                    "status": "found",
                    "data": self._order_view(order),
                    "source": f"orders.json:{order['order_id']}",
                }
        return self._denied("orders.json")

    def search_orders(self, customer_id: str, order_date: str | None = None, product: str | None = None) -> dict:
        if self.order_lookup_timeout:
            raise TransientToolError("order lookup timed out")
        matches = []
        for order in self.orders:
            if order["customer_id"] != customer_id:
                continue
            if order_date and order.get("order_date") != order_date:
                continue
            if product and not any(
                product.lower() in item["product_name"].lower() for item in order.get("items", [])
            ):
                continue
            matches.append(self._order_view(order))
        return {"status": "found" if matches else "not_found", "data": matches, "source": "orders.json"}

    def get_invoice(self, customer_id: str, invoice_id: str) -> dict:
        for order in self.orders:
            if order.get("invoice_id") == invoice_id and order["customer_id"] == customer_id:
                return {
                    "status": "found",
                    "data": {
                        "invoice_id": invoice_id,
                        "order_id": order["order_id"],
                        "purchase_order_number": order.get("purchase_order_number"),
                        "total_amount": order.get("total_amount"),
                        "currency": order.get("currency"),
                    },
                    "source": f"orders.json:{order['order_id']}",
                }
        return self._denied("orders.json")

    def find_invoice_by_purchase_order(self, customer_id: str, purchase_order_number: str) -> dict:
        matches = [
            {
                "invoice_id": o.get("invoice_id"),
                "order_id": o["order_id"],
                "purchase_order_number": o.get("purchase_order_number"),
                "total_amount": o.get("total_amount"),
                "currency": o.get("currency"),
            }
            for o in self.orders
            if o["customer_id"] == customer_id
            and o.get("purchase_order_number") == purchase_order_number
        ]
        return {"status": "found" if matches else "not_found", "data": matches, "source": "orders.json"}

    def get_case(self, customer_id: str, case_id: str) -> dict:
        for case in self.cases:
            if case["case_id"] == case_id and case["customer_id"] == customer_id:
                return {"status": "found", "data": case, "source": f"cases.json:{case_id}"}
        return self._denied("cases.json")

    def list_customer_cases(self, customer_id: str) -> dict:
        cases = [c for c in self.cases if c["customer_id"] == customer_id]
        return {"status": "found" if cases else "not_found", "data": cases, "source": "cases.json"}


class ToolGateway:
    def __init__(self, system: MockSystem, identity: TrustedIdentity, sleep: Callable[[float], None] = time.sleep):
        self.system = system
        self.identity = identity
        self.records: list[dict] = []
        self._definitions = {t["name"]: t for t in TOOL_DEFINITIONS}
        self._sleep = sleep

    @property
    def definitions(self) -> list[dict]:
        return TOOL_DEFINITIONS

    def call(self, name: str, arguments: Any) -> dict:
        started = time.perf_counter()
        attempts = 0
        if name not in self._definitions:
            result = {"status": "rejected", "error": "unknown tool"}
        elif not isinstance(arguments, dict) or not self._arguments_valid(name, arguments):
            result = {"status": "rejected", "error": "invalid arguments"}
        elif self.identity.status != "verified":
            result = {"status": "denied", "error": f"identity {self.identity.status}", "data": None}
        else:
            result, attempts = self._execute(name, arguments)
        self.records.append(
            {
                "tool_name": name,
                "arguments": arguments if isinstance(arguments, dict) else {},
                "result": result,
                "attempts": attempts,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            }
        )
        return result

    def _arguments_valid(self, name: str, arguments: dict) -> bool:
        schema = self._definitions[name]["parameters"]
        allowed = set(schema["properties"])
        if set(arguments) - allowed:
            return False
        if not set(schema.get("required", [])) <= set(arguments):
            return False
        return all(isinstance(v, str) for v in arguments.values())

    def _execute(self, name: str, arguments: dict) -> tuple[dict, int]:
        method = getattr(self.system, name)
        attempts = 0
        while True:
            attempts += 1
            try:
                return method(self.identity.customer_id, **arguments), attempts
            except TransientToolError as error:
                if attempts > MAX_TOOL_RETRIES:
                    return {"status": "error", "error": str(error), "retries_exhausted": True, "data": None}, attempts
                self._sleep(0)
