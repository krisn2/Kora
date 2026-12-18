"""Slice 5 & 6 tests: LangGraph workflows, scaffold guard, outbox retries, DNC scheduler."""

from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch

import httpx
from kora_compliance.dnc import add_to_dnc
from kora_shared.config import Settings
from kora_shared.enums import WorkflowRunStatus
from kora_shared.models import (
    ScheduledCall,
    WebhookOutboxItem,
    WorkflowEdge,
    WorkflowGraph,
    WorkflowNode,
    WorkflowTemplate,
)
from kora_storage.memory.repos import create_memory_storage
from kora_voice_engine.telemetry import VoiceTracer
from kora_worker.sweeps import (
    dispatch_due_scheduled_calls,
    execute_due_workflow_runs,
    process_webhook_outbox,
)
from kora_workflows.ai_draft import draft_workflow_graph
from kora_workflows.langgraph_runner import LangGraphWorkflowEngine
from kora_workflows.preview_walker import walk_workflow_preview
from kora_workflows.scaffold import build_blank_workflow_scaffold, validate_locked_nodes_enforced


def test_scaffold_locked_node_bypass_rejected() -> None:
    scaffold = build_blank_workflow_scaffold()
    assert validate_locked_nodes_enforced(scaffold)[0] is True

    # Removing locked dncCheck fails validation
    bad_graph = WorkflowGraph(
        nodes=[n for n in scaffold.nodes if n.type != "dncCheck"],
        edges=scaffold.edges,
    )
    ok, err = validate_locked_nodes_enforced(bad_graph)
    assert ok is False and err is not None

    # Direct edge from trigger -> call bypassing locked nodes fails validation
    call_id = next(n.id for n in scaffold.nodes if n.type == "call")
    trig_id = next(n.id for n in scaffold.nodes if n.type == "trigger")
    bypassed = WorkflowGraph(
        nodes=scaffold.nodes,
        edges=[*scaffold.edges, WorkflowEdge(id="bypass", source=trig_id, target=call_id)],
    )
    ok2, _ = validate_locked_nodes_enforced(bypassed)
    assert ok2 is False


async def test_ai_draft_and_preview_walker() -> None:
    res = await draft_workflow_graph(
        description="Quick 30 min retry with SMS follow-up",
        persona_keys=["agency-lead-qualifier"],
        mock_providers=True,
    )
    assert res.ok is True and res.graph is not None
    steps = walk_workflow_preview(res.graph, {"split-1": "no-answer"})
    assert [s.node_type for s in steps] == [
        "trigger",
        "dncCheck",
        "callingWindowCheck",
        "call",
        "conditionalSplit",
        "wait",
        "sms",
        "call",
    ]


async def test_langgraph_workflow_pause_resume_and_outbox() -> None:
    storage = create_memory_storage()
    tpl = WorkflowTemplate(
        id="wf_test",
        vertical="agency",
        name="Test Flow",
        graph=WorkflowGraph(
            nodes=[
                WorkflowNode(id="t1", type="trigger", position={"x": 0, "y": 0}, config={}),
                WorkflowNode(
                    id="d1", type="dncCheck", position={"x": 0, "y": 100}, config={}, locked=True
                ),
                WorkflowNode(
                    id="w1",
                    type="callingWindowCheck",
                    position={"x": 0, "y": 200},
                    config={},
                    locked=True,
                ),
                WorkflowNode(
                    id="c1",
                    type="call",
                    position={"x": 0, "y": 300},
                    config={"persona": "agency-lead-qualifier"},
                ),
                WorkflowNode(
                    id="s1",
                    type="conditionalSplit",
                    position={"x": 0, "y": 400},
                    config={"outcomes": ["interested", "not-interested"]},
                ),
                WorkflowNode(
                    id="wh1",
                    type="webhook",
                    position={"x": 0, "y": 500},
                    config={"url": "https://hooks.example.com/ok"},
                ),
            ],
            edges=[
                WorkflowEdge(id="e1", source="t1", target="d1"),
                WorkflowEdge(id="e2", source="d1", target="w1"),
                WorkflowEdge(id="e3", source="w1", target="c1"),
                WorkflowEdge(id="e4", source="c1", target="s1"),
                WorkflowEdge(id="e5", source="s1", target="wh1", branch="interested"),
            ],
        ),
    )
    await storage.workflows.upsert_template(tpl)

    engine = LangGraphWorkflowEngine(storage=storage)
    run = await engine.start_run(
        org_id="org_1", template_key="wf_test", context={"to_number": "+12125550100"}
    )
    assert run.status == WorkflowRunStatus.WAITING
    assert run.current_node_id == "s1"

    scheduled = await storage.workflows.list_scheduled_calls("org_1")
    assert len(scheduled) == 1

    # Resume with interested -> reaches webhook node -> enqueues outbox item -> completed
    finished = await engine.advance_run(run.id, call_outcome="interested")
    assert finished.status == WorkflowRunStatus.COMPLETED

    # Deliver webhook outbox item with mocked HTTP 200
    async def _fake_post(self: object, url: str, json: Any = None) -> httpx.Response:
        return httpx.Response(200, request=httpx.Request("POST", url))

    with patch.object(httpx.AsyncClient, "post", _fake_post):
        delivered = await process_webhook_outbox(storage)
    assert delivered == 1


async def test_scheduler_enforces_dnc_and_resumes_due_waits() -> None:
    storage = create_memory_storage()
    await add_to_dnc(storage.compliance, "+12125550999", reason="dnc test")
    await storage.workflows.create_scheduled_call(
        ScheduledCall(
            id="sc_dnc",
            to_number="+12125550999",
            workflow_name="test",
            run_at=datetime(2026, 1, 1, tzinfo=UTC),
            org_id="org_1",
        )
    )

    async def _dial(_row: ScheduledCall) -> tuple[bool, str, str]:
        raise AssertionError("Dialer must never run for DNC number")

    settings = Settings(app_env="development", bypass_compliance=True)
    count = await dispatch_due_scheduled_calls(storage=storage, settings=settings, dialer=_dial)
    assert count == 0
    row = await storage.workflows.get_scheduled_call("sc_dnc")
    assert row is not None and row.status == "cancelled" and row.last_block_reason == "dnc"

    # Outbox backoff on 500
    await storage.webhook_outbox.enqueue(
        WebhookOutboxItem(
            id="wh_fail",
            event_type="call.completed",
            payload={"ok": True},
            target_url="https://hooks.example.com/fail",
        )
    )

    async def _fail_post(self: object, url: str, json: Any = None) -> httpx.Response:
        return httpx.Response(500, request=httpx.Request("POST", url))

    with patch.object(httpx.AsyncClient, "post", _fail_post):
        delivered = await process_webhook_outbox(storage)
    assert delivered == 0

    engine = LangGraphWorkflowEngine(storage=storage)
    assert await execute_due_workflow_runs(storage, engine) == 0


def test_langfuse_tracer_toggle_and_spans() -> None:
    # Disabled -> zero-overhead no-op
    noop_tracer = VoiceTracer(enabled=False)
    with (
        noop_tracer.observe_call(
            call_sid="c1", org_id="o1", provider="twilio", direction="inbound"
        ),
        noop_tracer.observe_generation(name="turn-1", model="mock/model") as gen,
    ):
        gen.update(output="ok")

    # Enabled -> invokes langfuse client observation
    recorded: list[tuple[str, str]] = []

    class _FakeSpan:
        def update(self, **_kwargs: Any) -> None:
            return None

    class _FakeClient:
        @contextmanager
        def start_as_current_observation(self, *, as_type: str, name: str, **_kw: Any) -> Any:
            recorded.append((as_type, name))
            yield _FakeSpan()

    tracer = VoiceTracer(enabled=True)
    with (
        patch("langfuse.get_client", return_value=_FakeClient()),
        tracer.observe_call(
            call_sid="CA_1", org_id="org_1", provider="twilio", direction="inbound"
        ),
        tracer.observe_generation(name="turn-1", model="groq/llama-3.3-70b-versatile"),
    ):
        pass

    assert recorded == [("span", "voice.call:CA_1"), ("generation", "turn-1")]

