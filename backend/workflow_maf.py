"""Microsoft Agent Framework (MAF) workflow: the only triage flow, a graph of executors.

Start -> Classification -> Retrieval (planner + validated executor) -> Customer Context (final decision)
      -> [Supervisor, only for an unresolved reasoning issue] -> Finish

1. The classification agent (no tools) produces a PROVISIONAL, structured classification.
2. The deterministic retrieval planner selects only the read-only lookups the intent needs; the backend validates
   identity and budget and executes them (independent calls in parallel, dependent calls in a second stage).
3. The context agent (no tools) sees the classification plus the retrieved evidence and makes the final decision
   with gap analysis. It may override the classification when evidence contradicts it.
4. The supervisor model call is optional: it runs only when the context agent flags a specific unresolved issue.
   Backend policy validation (`routing.route_decision`) runs for every email afterwards.
Agents only produce a decision; the deterministic executor in `orchestrator.process_email` is the only code that
writes. A failure inside an executor is recorded on the shared state and the orchestrator applies the fallback.
"""
import asyncio
import time
from dataclasses import dataclass, field

from agent_framework import WorkflowBuilder, WorkflowContext, executor
from opentelemetry import trace as otel

from backend.orchestrator import AgentTrace, FallbackNeeded, _chat_loop, _parse
from backend.planner import DEFAULT_TOOL_BUDGET, execute_plan
from backend.prompts import (
    build_classification_message,
    build_classification_prompt,
    build_context_message,
    build_context_prompt,
    build_supervisor_message,
    build_supervisor_prompt,
)
from backend.schemas import ClassificationResult, FinalDecision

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
    retrieval: dict | None = None
    retrieval_plan: dict | None = None
    decision: FinalDecision | None = None
    fallback_reason: str | None = None
    error: BaseException | None = None
    spans: list = field(default_factory=list)

    def __deepcopy__(self, memo):
        # The graph copies messages; every executor must share one state (it holds clients and locks).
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


def needs_supervisor(decision: FinalDecision) -> bool:
    """Only a specific unresolved reasoning issue justifies the extra model call."""
    return decision.unresolved_issue is not None


def _evidence(plan: dict) -> dict:
    """Retrieval view for the model: what was called, why, and what came back (mock results are flagged)."""
    return {
        "identity_blocked": plan["identity_blocked"],
        "ambiguity": plan["ambiguity"],
        "budget": plan["budget"],
        "calls": [
            {k: call[k] for k in ("tool", "reason", "stage", "arguments", "status", "cached", "mock", "evidence")}
            | {"data": call["result"].get("data")}
            for call in plan["calls"]
        ],
    }


def _trace_view(plan: dict) -> dict:
    """Stored trace: selected tool, reason, redacted arguments, duration, status and evidence reference."""
    return {
        "identity_blocked": plan["identity_blocked"],
        "ambiguity": plan["ambiguity"],
        "budget": plan["budget"],
        "video_found": plan["video_found"],
        "calls": [{k: v for k, v in call.items() if k != "result"} for call in plan["calls"]],
    }


def _retrieval_resolves(state: FlowState, decision: FinalDecision) -> bool:
    """Only trusted, high-confidence evidence for the same department can trigger one reassessment."""
    medium, fast = _routing_thresholds(state.policy)
    if decision.confidence is None or not medium <= decision.confidence < fast:
        return False
    gap = decision.gap_analysis
    if decision.security_status != "passed" or decision.security_events:
        return False
    if gap and (gap.human_review_required or gap.gap_status != "sufficient_information"):
        return False
    calls = (state.retrieval or {}).get("calls", [])
    found = [c for c in calls if c["status"] == "found" and not c.get("mock")]
    classified = (state.classification or {}).get("provisional_department")
    return bool(found and classified == decision.department and getattr(state.identity, "status", "") == "verified")


def _reassess_once(state: FlowState, original: FinalDecision) -> tuple[FinalDecision, dict]:
    """Reassess a medium-confidence route once using only already-retrieved evidence; never fetch more data."""
    details = {
        "attempted": False,
        "accepted": False,
        "confidence_before_reassessment": original.confidence,
        "confidence_after_reassessment": None,
        "reason": None,
    }
    if not _retrieval_resolves(state, original):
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
                        state.email, state.identity, state.classification,
                        _evidence(state.retrieval_plan), original.model_dump(),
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

    @executor(id="retrieval")
    async def retrieval(state: FlowState, ctx: WorkflowContext[FlowState]) -> None:
        """Deterministic code, not a model: plan, validate, execute."""
        if _ok(state):
            agent = AgentTrace("retrieval_planner")
            state.traces.append(agent)
            span = _span(state, agent.name, None, "deterministic")
            started = time.perf_counter()
            try:
                budget = int(state.policy.get("tool_budget", DEFAULT_TOOL_BUDGET))
                plan = await execute_plan(ClassificationResult.model_validate(state.classification),
                                          state.identity, state.gateway, budget)
                state.retrieval_plan = plan
                state.retrieval = _evidence(plan)
                agent.output = _trace_view(plan)
                span.set_attribute("tools.called", len(plan["calls"]))
            except Exception as error:  # noqa: BLE001
                state.error = error
            finally:
                agent.latency_ms = (time.perf_counter() - started) * 1000
                _end(span, None, started)
        await ctx.send_message(state)

    @executor(id="customer_context")
    async def customer_context(state: FlowState, ctx: WorkflowContext[FlowState]) -> None:
        def run(agent: AgentTrace):
            content = _chat_loop(
                state.llm, build_context_prompt(state.policy),
                build_context_message(state.email, state.identity, state.classification, state.retrieval),
                None, agent,
            )
            state.decision = _parse(FinalDecision, content)
            agent.output = state.decision.model_dump()

        if _ok(state):
            await asyncio.to_thread(_agent_step, "customer_context_agent", state, run)
        await ctx.send_message(state)

    @executor(id="supervisor")
    async def supervisor(state: FlowState, ctx: WorkflowContext[FlowState]) -> None:
        def run(agent: AgentTrace):
            content = _chat_loop(
                state.llm, build_supervisor_prompt(state.policy),
                build_supervisor_message(state.email, state.identity, state.classification, state.retrieval,
                                         state.decision.model_dump()),
                None, agent,
            )
            resolved = _parse(FinalDecision, content)
            resolved.unresolved_issue = None
            state.decision = resolved
            agent.output = resolved.model_dump()

        if _ok(state) and state.decision is not None and needs_supervisor(state.decision):
            await asyncio.to_thread(_agent_step, "supervisor_agent", state, run)
        await ctx.send_message(state)

    @executor(id="finish")
    async def finish(state: FlowState, ctx: WorkflowContext[FlowState, FlowState]) -> None:
        await ctx.yield_output(state)

    return (
        WorkflowBuilder(start_executor=intake)
        .add_edge(intake, classification)
        .add_edge(classification, retrieval)
        .add_edge(retrieval, customer_context)
        .add_edge(customer_context, supervisor)
        .add_edge(supervisor, finish)
        .build()
    )


AGENT_ORDER = ("classification_agent", "retrieval_planner", "customer_context_agent", "supervisor_agent")


def run_maf_workflow(llm, policy, email, identity, gateway, traces: list, run_id: str = ""):
    state = FlowState(llm=llm, policy=policy, email=email, identity=identity, gateway=gateway, traces=traces,
                      run_id=run_id)
    result = asyncio.run(build_workflow().run(state))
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
