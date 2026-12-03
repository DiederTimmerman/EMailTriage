"""Microsoft Agent Framework (MAF) workflow: the only triage flow, a graph of executors.

Start --> Classification (no tools)        --\\
      \\-> CustomerContext (read-only tools) ---> Supervisor -> Finish

Every email always goes through the full flow; there is no pre-decision gate or fast path.
Classification and CustomerContext run in parallel (each in its own worker thread) and never see each other's
output. The Supervisor starts once both finished, combines them and makes the final routing decision with gap
analysis. Agents only produce a decision; the deterministic executor in `orchestrator.process_email` runs after
the graph and is the only code that writes. A failure inside an executor is recorded on the shared state; the
Supervisor is then skipped and the orchestrator applies the fallback / failed-run handling.
"""
import asyncio
import time
from dataclasses import dataclass, field

from agent_framework import WorkflowBuilder, WorkflowContext, executor
from opentelemetry import trace as otel

from backend.orchestrator import AgentTrace, FallbackNeeded, _chat_loop, _parse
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


@dataclass
class FlowState:
    llm: object
    policy: dict
    email: object
    identity: object
    gateway: object
    traces: list
    run_id: str = ""
    classification: dict | None = None
    context: dict | None = None
    decision: FinalDecision | None = None
    fallback_reason: str | None = None
    error: BaseException | None = None
    spans: list = field(default_factory=list)

    def __deepcopy__(self, memo):
        # The graph copies fan-out messages; both branches must share one state (it holds clients and locks).
        return self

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


def _routing_thresholds(policy: dict) -> tuple[float, float]:
    routing = policy.get("confidence_routing", {})
    return float(routing.get("medium_threshold", 0.60)), float(routing.get("fast_threshold", 0.85))


def _context_resolves(state: FlowState, decision: FinalDecision) -> bool:
    """Only trusted, high-confidence context for the same department can trigger one reassessment."""
    context = state.context or {}
    medium, fast = _routing_thresholds(state.policy)
    if decision.confidence is None or not medium <= decision.confidence < fast:
        return False
    gap = decision.gap_analysis
    if decision.security_status != "passed" or decision.security_events:
        return False
    if gap and (gap.human_review_required or gap.gap_status != "sufficient_information"):
        return False
    return bool(
        context.get("authorization_status") == "verified"
        and context.get("provisional_department") == decision.department
        and (context.get("confidence") or 0) >= state.policy.get(
            "confidence_routing", {}
        ).get("context_resolution_threshold", fast)
        and context.get("verified_facts")
    )


def _reassess_once(state: FlowState, original: FinalDecision) -> tuple[FinalDecision, dict]:
    """Reassess a medium-confidence route once using only already-approved context; never fetch more data."""
    details = {
        "attempted": False,
        "accepted": False,
        "confidence_before_reassessment": original.confidence,
        "confidence_after_reassessment": None,
        "reason": None,
    }
    if not _context_resolves(state, original):
        return original, details

    details["attempted"] = True
    agent = AgentTrace("routing_reassessment_agent")
    state.traces.append(agent)
    started = time.perf_counter()
    span = _span(state, agent.name, agent, _model_name(state))
    try:
        agent.calls = 1
        response = state.llm.chat(
            [
                {"role": "system", "content": build_supervisor_prompt(state.policy)},
                {
                    "role": "user",
                    "content": build_supervisor_message(
                        state.email, state.identity, state.classification, state.context
                    ),
                },
            ],
            [],
        )
        agent.input_tokens.append(response.input_tokens)
        agent.output_tokens.append(response.output_tokens)
        if response.tool_calls:
            details["reason"] = "unexpected_tool_call"
            agent.output = {"status": "rejected", "reason": details["reason"]}
            return original, details

        candidate = _parse(FinalDecision, response.content)
        agent.output = candidate.model_dump()
        details["confidence_after_reassessment"] = candidate.confidence
        _, fast = _routing_thresholds(state.policy)
        accepted = (
            candidate.department == original.department
            and candidate.confidence is not None
            and candidate.confidence >= fast
            and candidate.security_status == "passed"
            and not candidate.security_events
            and not candidate.human_review_required
            and (
                candidate.gap_analysis is None
                or (
                    candidate.gap_analysis.gap_status == "sufficient_information"
                    and not candidate.gap_analysis.human_review_required
                )
            )
        )
        details["accepted"] = accepted
        details["reason"] = "context_resolved" if accepted else "context_did_not_resolve_uncertainty"
        return (candidate if accepted else original), details
    except Exception as error:  # The initial decision remains reviewable if the single reassessment fails.
        details["reason"] = f"reassessment_unavailable:{type(error).__name__}"
        agent.output = {"status": "unavailable", "reason": details["reason"]}
        return original, details
    finally:
        _end(span, agent, started)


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
    @executor(id="intake")
    async def intake(state: FlowState, ctx: WorkflowContext[FlowState]) -> None:
        await ctx.send_message(state)

    @executor(id="classification")
    async def classification(state: FlowState, ctx: WorkflowContext[FlowState]) -> None:
        def run(agent: AgentTrace):
            content = _chat_loop(state.llm, build_classification_prompt(state.policy),
                                 build_classification_message(state.email), None, agent)
            agent.output = _parse(ClassificationResult, content).model_dump()
            state.classification = agent.output

        await asyncio.to_thread(_agent_step, "classification_agent", state, run)
        await ctx.send_message(state)

    @executor(id="customer_context")
    async def customer_context(state: FlowState, ctx: WorkflowContext[FlowState]) -> None:
        def run(agent: AgentTrace):
            content = _chat_loop(
                state.llm, build_context_prompt(state.policy),
                build_context_message(state.email, state.identity), state.gateway, agent,
            )
            agent.output = _parse(ContextResult, content).model_dump()
            state.context = agent.output

        await asyncio.to_thread(_agent_step, "customer_context_agent", state, run)
        await ctx.send_message(state)

    @executor(id="supervisor")
    async def supervisor(states: list[FlowState], ctx: WorkflowContext[FlowState]) -> None:
        state = states[0]  # both parallel branches hand over the same shared state

        def run(agent: AgentTrace):
            content = _chat_loop(
                state.llm, build_supervisor_prompt(state.policy),
                build_supervisor_message(state.email, state.identity, state.classification, state.context),
                None, agent,
            )
            state.decision = _parse(FinalDecision, content)
            agent.output = state.decision.model_dump()

        if _ok(state):
            await asyncio.to_thread(_agent_step, "supervisor_agent", state, run)
        await ctx.send_message(state)

    @executor(id="finish")
    async def finish(state: FlowState, ctx: WorkflowContext[FlowState, FlowState]) -> None:
        await ctx.yield_output(state)

    return (
        WorkflowBuilder(start_executor=intake)
        .add_fan_out_edges(intake, [classification, customer_context])
        .add_fan_in_edges([classification, customer_context], supervisor)
        .add_edge(supervisor, finish)
        .build()
    )


AGENT_ORDER = ("classification_agent", "customer_context_agent", "supervisor_agent")


def run_maf_workflow(llm, policy, email, identity, gateway, traces: list, run_id: str = ""):
    state = FlowState(llm=llm, policy=policy, email=email, identity=identity, gateway=gateway, traces=traces,
                      run_id=run_id)
    result = asyncio.run(build_workflow().run(state))
    # Parallel branches finish in any order; persist traces in a stable, readable order.
    traces.sort(key=lambda t: AGENT_ORDER.index(t.name) if t.name in AGENT_ORDER else len(AGENT_ORDER))
    final = result.get_outputs()[0] if result.get_outputs() else state
    if final.error is not None:
        raise final.error
    if final.fallback_reason:
        raise FallbackNeeded(final.fallback_reason)
    if final.decision is None:
        raise FallbackNeeded("no_output")
    decision, reassessment = _reassess_once(final, final.decision)
    return decision, reassessment
