"""Microsoft Agent Framework (MAF) workflow mode: the multi-agent flow as a graph of executors.

DecisionGate --(fast path)--> Finish
             \\--(full flow)--> Classification -> CustomerContext (read-only tools) -> Supervisor -> Finish

Agents only produce a decision. The deterministic executor in `orchestrator.process_email` runs after the graph
and is the only code that writes. Executors reuse the same prompts, `LLMClient` and `ToolGateway` as `multi`.
Failures inside an executor are recorded on the shared state and routed to Finish; the orchestrator then
applies the same fallback / failed-run handling as for the other modes.
"""
import asyncio
import os
import time
from dataclasses import dataclass, field

from agent_framework import WorkflowBuilder, WorkflowContext, executor
from opentelemetry import trace as otel

from backend.orchestrator import AgentTrace, FallbackNeeded, _chat_loop, _parse, _run_gate
from backend.prompts import (
    build_classification_message,
    build_classification_prompt,
    build_context_message,
    build_context_prompt,
    build_supervisor_message,
    build_supervisor_prompt,
)
from backend.schemas import ClassificationResult, ContextResult, FinalDecision

tracer = otel.get_tracer("emailtriage.maf")
_tracing_ready = False


def setup_tracing() -> None:
    """Console span export by default; Application Insights only when a connection string is configured."""
    global _tracing_ready
    if _tracing_ready:
        return
    _tracing_ready = True
    connection = os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING")
    try:
        if connection:
            from azure.monitor.opentelemetry import configure_azure_monitor
            configure_azure_monitor(connection_string=connection)
            return
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
    except ImportError:
        return
    provider = TracerProvider()
    provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
    otel.set_tracer_provider(provider)


@dataclass
class FlowState:
    llm: object
    policy: dict
    email: object
    identity: object
    gateway: object
    traces: list
    gate: object = None
    run_id: str = ""
    classification: dict | None = None
    context: dict | None = None
    decision: FinalDecision | None = None
    fallback_reason: str | None = None
    error: BaseException | None = None
    spans: list = field(default_factory=list)


def _span(state: FlowState, name: str, agent: AgentTrace | None, model: str):
    """Span attributes carry ids, counts and timings only; never email content."""
    span = tracer.start_span(f"maf.executor.{name}")
    span.set_attribute("run.id", state.run_id)
    span.set_attribute("executor.name", name)
    span.set_attribute("llm.model", model)
    return span


def _end(span, agent: AgentTrace | None, started: float):
    if agent is not None:
        in_tokens, out_tokens = agent.totals()
        span.set_attribute("llm.calls", agent.calls)
        span.set_attribute("llm.input_tokens", in_tokens or 0)
        span.set_attribute("llm.output_tokens", out_tokens or 0)
    span.set_attribute("latency_ms", round((time.perf_counter() - started) * 1000, 2))
    span.end()


def _model_name(state: FlowState) -> str:
    return str(getattr(state.llm, "kind", type(state.llm).__name__))


def _agent_step(name: str, state: FlowState, run):
    """Run one agent executor body, recording failures on the state instead of raising through the graph."""
    agent = AgentTrace(name)
    state.traces.append(agent)
    span = _span(state, name, agent, _model_name(state))
    started = time.perf_counter()
    try:
        run(agent)
    except FallbackNeeded as fallback:
        state.fallback_reason = fallback.reason
        span.set_attribute("fallback.reason", fallback.reason)
    except Exception as error:  # noqa: BLE001 - re-raised by the orchestrator after the graph finishes
        state.error = error
        span.set_attribute("error.type", type(error).__name__)
    finally:
        _end(span, agent, started)


def _ok(state: FlowState) -> bool:
    return state.fallback_reason is None and state.error is None


def build_workflow():
    @executor(id="decision_gate")
    async def decision_gate(state: FlowState, ctx: WorkflowContext[FlowState]) -> None:
        if state.gate is not None:
            span = _span(state, "decision_gate", None, str(getattr(state.gate, "kind", "decision_gate")))
            started = time.perf_counter()
            state.decision = _run_gate(state.gate, state.email, state.traces)
            _end(span, state.traces[-1], started)
        await ctx.send_message(state)

    @executor(id="classification")
    async def classification(state: FlowState, ctx: WorkflowContext[FlowState]) -> None:
        def run(agent: AgentTrace):
            content = _chat_loop(state.llm, build_classification_prompt(),
                                 build_classification_message(state.email), None, agent)
            agent.output = _parse(ClassificationResult, content).model_dump()
            state.classification = agent.output

        _agent_step("classification_agent", state, run)
        await ctx.send_message(state)

    @executor(id="customer_context")
    async def customer_context(state: FlowState, ctx: WorkflowContext[FlowState]) -> None:
        def run(agent: AgentTrace):
            content = _chat_loop(
                state.llm, build_context_prompt(state.policy),
                build_context_message(state.email, state.identity, state.classification), state.gateway, agent,
            )
            agent.output = _parse(ContextResult, content).model_dump()
            state.context = agent.output

        _agent_step("customer_context_agent", state, run)
        await ctx.send_message(state)

    @executor(id="supervisor")
    async def supervisor(state: FlowState, ctx: WorkflowContext[FlowState]) -> None:
        def run(agent: AgentTrace):
            content = _chat_loop(
                state.llm, build_supervisor_prompt(state.policy),
                build_supervisor_message(state.email, state.identity, state.classification, state.context),
                None, agent,
            )
            state.decision = _parse(FinalDecision, content)
            agent.output = state.decision.model_dump()

        _agent_step("supervisor_agent", state, run)
        await ctx.send_message(state)

    @executor(id="finish")
    async def finish(state: FlowState, ctx: WorkflowContext[FlowState, FlowState]) -> None:
        await ctx.yield_output(state)

    def full_flow(state: FlowState) -> bool:
        return state.decision is None

    def proceed(state: FlowState) -> bool:
        return _ok(state)

    return (
        WorkflowBuilder(start_executor=decision_gate)
        .add_edge(decision_gate, classification, condition=full_flow)
        .add_edge(decision_gate, finish, condition=lambda s: not full_flow(s))
        .add_edge(classification, customer_context, condition=proceed)
        .add_edge(classification, finish, condition=lambda s: not proceed(s))
        .add_edge(customer_context, supervisor, condition=proceed)
        .add_edge(customer_context, finish, condition=lambda s: not proceed(s))
        .add_edge(supervisor, finish)
        .build()
    )


def run_maf_workflow(llm, policy, email, identity, gateway, traces: list, gate=None, run_id: str = "") -> FinalDecision:
    state = FlowState(llm=llm, policy=policy, email=email, identity=identity, gateway=gateway, traces=traces,
                      gate=gate, run_id=run_id)
    result = asyncio.run(build_workflow().run(state))
    final = result.get_outputs()[0] if result.get_outputs() else state
    if final.error is not None:
        raise final.error
    if final.fallback_reason:
        raise FallbackNeeded(final.fallback_reason)
    if final.decision is None:
        raise FallbackNeeded("no_output")
    return final.decision
