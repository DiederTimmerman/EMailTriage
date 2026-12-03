"""Monitoring: OpenTelemetry tracing exported to Application Insights (when configured) or the console.

Set APPLICATIONINSIGHTS_CONNECTION_STRING in `.env` (git-ignored). Spans carry ids, modes, counts, statuses and
timings only; never email subjects, bodies or secrets.
"""
import os
import time
from contextlib import contextmanager
from datetime import datetime, timezone

from opentelemetry import trace as otel
import requests

tracer = otel.get_tracer("emailtriage")
_ready = False


def setup_tracing() -> str:
    """Idempotent. Returns the active exporter: 'azure_monitor', 'console' or 'none'."""
    global _ready
    if _ready:
        return "configured"
    _ready = True
    connection = os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING")
    if connection:
        try:
            from azure.monitor.opentelemetry import configure_azure_monitor
            configure_azure_monitor(connection_string=connection)
            return "azure_monitor"
        except ImportError:
            pass
    try:
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
    except ImportError:
        return "none"
    provider = TracerProvider()
    provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
    otel.set_tracer_provider(provider)
    return "console"


@contextmanager
def span(name: str, **attributes):
    """Span with timing; attributes must be non-sensitive scalars."""
    started = time.perf_counter()
    with tracer.start_as_current_span(name) as current:
        for key, value in attributes.items():
            if value is not None:
                current.set_attribute(key, value)
        try:
            yield current
        except Exception as error:
            current.set_attribute("error.type", type(error).__name__)
            raise
        finally:
            current.set_attribute("latency_ms", round((time.perf_counter() - started) * 1000, 2))


_EVENT_MEASUREMENTS = (
    "gate_latency_ms",
    "context_latency_ms",
    "supervisor_latency_ms",
    "llm_calls",
    "tool_calls",
    "total_latency_ms",
    "input_tokens",
    "output_tokens",
    "retry_count",
    "429_count",
)


def emit_email_triage_completed(measurements: dict) -> bool:
    """Send a body-free Application Insights custom event when an ingestion key is configured."""
    connection = os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING", "")
    parts = {
        key.strip().lower(): value.strip()
        for item in connection.split(";")
        if "=" in item
        for key, value in [item.split("=", 1)]
    }
    instrumentation_key = parts.get("instrumentationkey")
    if not instrumentation_key:
        return False

    endpoint = parts.get("ingestionendpoint", "https://dc.services.visualstudio.com").rstrip("/")
    values = {key: float(measurements.get(key, 0) or 0) for key in _EVENT_MEASUREMENTS}
    payload = {
        "name": "Microsoft.ApplicationInsights.Event",
        "time": datetime.now(timezone.utc).isoformat(),
        "iKey": instrumentation_key,
        "data": {
            "baseType": "EventData",
            "baseData": {"ver": 2, "name": "EmailTriageCompleted", "measurements": values},
        },
    }
    try:
        response = requests.post(f"{endpoint}/v2/track", json=payload, timeout=2)
        response.raise_for_status()
    except requests.RequestException:
        return False
    return True


def emit_safety_category_evaluated(evaluation: dict, routing: dict) -> bool:
    """Emit one category result without email, sender, or message identifiers."""
    connection = os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING", "")
    parts = {
        key.strip().lower(): value.strip()
        for item in connection.split(";")
        if "=" in item
        for key, value in [item.split("=", 1)]
    }
    instrumentation_key = parts.get("instrumentationkey")
    if not instrumentation_key:
        return False

    endpoint = parts.get("ingestionendpoint", "https://dc.services.visualstudio.com").rstrip("/")
    alert = routing.get("safety_alert") or {}
    properties = {
        "category": str(evaluation["category"]),
        "evaluator_name": str(evaluation["evaluator_name"]),
        "result": str(evaluation["result"]),
        "passed": "unknown" if evaluation.get("passed") is None else str(bool(evaluation["passed"])).lower(),
        "route_mailbox": str(routing.get("mailbox", "")),
        "route_state": str(routing.get("state", "")),
        "alert_active": str(bool(alert.get("active"))).lower(),
        "alert_reason": str(alert.get("reason", "")),
    }
    severity = evaluation.get("severity")
    if severity is not None:
        properties["severity"] = str(severity)
    payload = {
        "name": "Microsoft.ApplicationInsights.Event",
        "time": datetime.now(timezone.utc).isoformat(),
        "iKey": instrumentation_key,
        "data": {
            "baseType": "EventData",
            "baseData": {
                "ver": 2,
                "name": "EmailSafetyCategoryEvaluated",
                "properties": properties,
            },
        },
    }
    try:
        response = requests.post(f"{endpoint}/v2/track", json=payload, timeout=2)
        response.raise_for_status()
    except requests.RequestException:
        return False
    return True
