"""LangGraph-backed execution engine for React Flow visual workflows & post-call resumes."""

import re
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any, TypedDict
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from kora_compliance.dnc import add_to_dnc
from kora_shared.enums import WorkflowRunStatus
from kora_shared.models import (
    ScheduledCall,
    WebhookOutboxItem,
    WorkflowEdge,
    WorkflowGraph,
    WorkflowNode,
    WorkflowRun,
    WorkflowRunNodeHistory,
    utc_now,
)
from kora_storage.protocols import StorageBundle

SmsSenderFn = Callable[[str, str, str | None], Awaitable[bool]]


class GraphExecState(TypedDict, total=False):
    run_id: str
    current_node_id: str
    call_outcome: str | None
    context: dict[str, str | int | float]
    halted_status: str
    next_run_at_iso: str | None


_TAG_RE = re.compile(r"\{\{([a-zA-Z0-9_]+)\}\}")


def render_template(template: str, context: dict[str, Any]) -> str:
    return _TAG_RE.sub(lambda m: str(context.get(m.group(1), m.group(0))), template)


def _merge_node_config(
    node: WorkflowNode, overrides: dict[str, dict[str, Any]] | None
) -> WorkflowNode:
    if not overrides or node.id not in overrides:
        return node
    return node.model_copy(update={"config": {**node.config, **overrides[node.id]}})


def _outgoing(graph: WorkflowGraph, node_id: str) -> list[WorkflowEdge]:
    return [e for e in graph.edges if e.source == node_id]


async def resolve_workflow_graph(
    storage: StorageBundle, org_id: str | None, template_key: str
) -> tuple[WorkflowGraph | None, dict[str, dict[str, Any]] | None]:
    tpl = await storage.workflows.get_template(template_key)
    if not tpl:
        return None, None
    if org_id:
        cfg = await storage.workflows.get_org_config(org_id, template_key)
        if cfg:
            return cfg.custom_graph or tpl.graph, cfg.overrides
    return tpl.graph, None


def _build_step_graph(
    *,
    storage: StorageBundle,
    graph: WorkflowGraph,
    overrides: dict[str, dict[str, Any]] | None,
    org_id: str | None,
    template_key: str,
    default_webhook_url: str | None,
    sms_sender: SmsSenderFn | None,
    checkpointer: Any,
) -> Any:
    """Compile one LangGraph StateGraph step executor for the given WorkflowGraph."""
    nodes_by_id = {n.id: _merge_node_config(n, overrides) for n in graph.nodes}

    async def step_node(state: GraphExecState) -> GraphExecState:
        run_id = state["run_id"]
        node_id = state["current_node_id"]
        ctx = dict(state.get("context") or {})
        outcome = state.get("call_outcome")
        node = nodes_by_id.get(node_id)
        if not node:
            return {**state, "halted_status": "failed"}

        run_row = await storage.workflows.get_run(run_id)
        history = list(run_row.node_history) if run_row else []
        history.append(WorkflowRunNodeHistory(node_id=node_id, entered_at=utc_now()))

        out = _outgoing(graph, node_id)
        ntype = node.type

        if ntype in {"trigger", "dncCheck", "callingWindowCheck"}:
            if not out:
                await storage.workflows.update_run(
                    run_id,
                    {"status": WorkflowRunStatus.COMPLETED, "node_history": history},
                )
                return {**state, "halted_status": "completed"}
            next_id = out[0].target
            await storage.workflows.update_run(
                run_id,
                {"current_node_id": next_id, "node_history": history},
            )
            return {**state, "current_node_id": next_id, "halted_status": "continue"}

        if ntype == "wait":
            minutes = max(1, min(10080, int(node.config.get("delayMinutes", 1) or 1)))
            if not out:
                await storage.workflows.update_run(
                    run_id, {"status": WorkflowRunStatus.COMPLETED, "node_history": history}
                )
                return {**state, "halted_status": "completed"}
            next_id = out[0].target
            run_at = utc_now() + timedelta(minutes=minutes)
            await storage.workflows.update_run(
                run_id,
                {
                    "current_node_id": next_id,
                    "status": WorkflowRunStatus.WAITING,
                    "next_run_at": run_at,
                    "node_history": history,
                },
            )
            return {
                **state,
                "current_node_id": next_id,
                "halted_status": "waiting",
                "next_run_at_iso": run_at.isoformat(),
            }

        if ntype == "call":
            to_number = str(ctx.get("to_number", ""))
            persona = str(node.config.get("persona", ""))
            await storage.workflows.create_scheduled_call(
                ScheduledCall(
                    id=f"sc_{uuid4().hex[:12]}",
                    to_number=to_number,
                    workflow_name=template_key,
                    persona=persona or None,
                    webhook_url=default_webhook_url,
                    attempt=int(ctx.get("attempt", 0)) + 1,
                    max_attempts=10,
                    run_at=utc_now(),
                    status="pending",
                    org_id=org_id,
                    metadata={k: v for k, v in ctx.items() if isinstance(v, (str, int, float))},
                    workflow_run_id=run_id,
                )
            )
            next_id = out[0].target if out else node_id
            await storage.workflows.update_run(
                run_id,
                {
                    "current_node_id": next_id if out else node_id,
                    "status": WorkflowRunStatus.WAITING if out else WorkflowRunStatus.COMPLETED,
                    "next_run_at": None,
                    "node_history": history,
                },
            )
            return {
                **state,
                "current_node_id": next_id,
                "halted_status": "waiting" if out else "completed",
            }

        if ntype == "conditionalSplit":
            branch_key = outcome or "default"
            edge = next((e for e in out if e.branch == branch_key), None)
            if edge is None:
                edge = next((e for e in out if e.branch == "default"), out[0] if out else None)
            if edge is None:
                await storage.workflows.update_run(
                    run_id, {"status": WorkflowRunStatus.COMPLETED, "node_history": history}
                )
                return {**state, "halted_status": "completed"}
            await storage.workflows.update_run(
                run_id, {"current_node_id": edge.target, "node_history": history}
            )
            return {
                **state,
                "current_node_id": edge.target,
                "call_outcome": None,
                "halted_status": "continue",
            }

        if ntype == "addToDnc":
            to_number = str(ctx.get("to_number", ""))
            if to_number:
                await add_to_dnc(
                    storage.compliance,
                    to_number,
                    reason=str(node.config.get("reason", "workflow")),
                    source="workflow",
                )

        elif ntype == "sms":
            to_number = str(ctx.get("to_number", ""))
            body = render_template(str(node.config.get("template", "")), ctx)
            if sms_sender and to_number and body:
                await sms_sender(to_number, body, org_id)

        elif ntype == "webhook":
            target_url = str(node.config.get("url") or default_webhook_url or "").strip()
            if target_url:
                raw_tpl = node.config.get("payloadTemplate") or {}
                payload_data = (
                    {k: render_template(str(v), ctx) for k, v in raw_tpl.items()}
                    if isinstance(raw_tpl, dict)
                    else {}
                )
                await storage.webhook_outbox.enqueue(
                    WebhookOutboxItem(
                        id=f"wh_{uuid4().hex[:12]}",
                        org_id=org_id,
                        event_type="workflow.webhook",
                        payload={"event": "workflow.webhook", "data": {**ctx, **payload_data}},
                        target_url=target_url,
                    )
                )

        if not out:
            await storage.workflows.update_run(
                run_id, {"status": WorkflowRunStatus.COMPLETED, "node_history": history}
            )
            return {**state, "halted_status": "completed"}

        next_id = out[0].target
        await storage.workflows.update_run(
            run_id, {"current_node_id": next_id, "node_history": history}
        )
        return {**state, "current_node_id": next_id, "halted_status": "continue"}

    def route_next(state: GraphExecState) -> str:
        return "step" if state.get("halted_status") == "continue" else "done"

    builder = StateGraph(GraphExecState)
    builder.add_node("step", step_node)
    builder.add_edge(START, "step")
    builder.add_conditional_edges("step", route_next, {"step": "step", "done": END})
    return builder.compile(checkpointer=checkpointer)


class LangGraphWorkflowEngine:
    """Executes visual React Flow workflows via LangGraph with durable checkpointing."""

    def __init__(
        self,
        *,
        storage: StorageBundle,
        default_webhook_url: str | None = None,
        sms_sender: SmsSenderFn | None = None,
        checkpointer: Any | None = None,
    ) -> None:
        self._storage = storage
        self._default_webhook_url = default_webhook_url
        self._sms_sender = sms_sender
        self._checkpointer = checkpointer or InMemorySaver()

    async def start_run(
        self,
        *,
        org_id: str | None,
        template_key: str,
        context: dict[str, str | int | float],
    ) -> WorkflowRun:
        graph, _ = await resolve_workflow_graph(self._storage, org_id, template_key)
        if not graph:
            raise ValueError(f"Workflow template '{template_key}' not found")
        triggers = [n for n in graph.nodes if n.type == "trigger"]
        if not triggers:
            raise ValueError("Workflow graph has no trigger node")

        run = await self._storage.workflows.create_run(
            WorkflowRun(
                id=f"wfr_{uuid4().hex[:12]}",
                org_id=org_id,
                template_key=template_key,
                context=context,
                current_node_id=triggers[0].id,
                status=WorkflowRunStatus.RUNNING,
            )
        )
        return await self.advance_run(run.id)

    async def advance_run(self, run_id: str, *, call_outcome: str | None = None) -> WorkflowRun:
        run = await self._storage.workflows.get_run(run_id)
        if not run:
            raise ValueError(f"Workflow run '{run_id}' not found")
        if run.status in {WorkflowRunStatus.COMPLETED, WorkflowRunStatus.FAILED}:
            return run

        graph, overrides = await resolve_workflow_graph(self._storage, run.org_id, run.template_key)
        if not graph:
            failed = await self._storage.workflows.update_run(
                run_id, {"status": WorkflowRunStatus.FAILED}
            )
            return failed or run

        org_webhook = self._default_webhook_url
        if run.org_id:
            org = await self._storage.orgs.get_org(run.org_id)
            if org and org.webhook_url:
                org_webhook = org.webhook_url

        compiled = _build_step_graph(
            storage=self._storage,
            graph=graph,
            overrides=overrides,
            org_id=run.org_id,
            template_key=run.template_key,
            default_webhook_url=org_webhook,
            sms_sender=self._sms_sender,
            checkpointer=self._checkpointer,
        )
        await compiled.ainvoke(
            {
                "run_id": run.id,
                "current_node_id": run.current_node_id,
                "call_outcome": call_outcome,
                "context": dict(run.context),
            },
            config={"configurable": {"thread_id": run.id}},
        )
        updated = await self._storage.workflows.get_run(run_id)
        return updated or run

