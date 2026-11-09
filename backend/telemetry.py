"""Monitoring: OpenTelemetry tracing exported to Application Insights (when configured) or the console.

Set APPLICATIONINSIGHTS_CONNECTION_STRING in `.env` (git-ignored). Spans carry ids, modes, counts, statuses and
timings only; never email subjects, bodies or secrets.
"""
import os
import time
from contextlib import contextmanager

from opentelemetry import trace as otel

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
