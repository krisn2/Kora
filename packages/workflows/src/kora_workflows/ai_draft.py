"""AI-assisted workflow drafting wrapped around the locked compliance scaffold."""

from uuid import uuid4

from pydantic import BaseModel
from kora_shared.models import WorkflowEdge, WorkflowGraph, WorkflowNode

from kora_workflows.scaffold import validate_workflow_graph


class DraftWorkflowResult(BaseModel):
    ok: bool
    graph: WorkflowGraph | None = None
    error: str | None = None


def _build_deterministic_draft(description: str, persona_keys: list[str]) -> WorkflowGraph:
    persona = persona_keys[0] if persona_keys else "agency-lead-qualifier"
    lowered = description.lower()
    retry_delay = 30 if "quick" in lowered or "30" in lowered else 120
    include_sms = "sms" in lowered or "text" in lowered

    nodes = [
        WorkflowNode(
            id="trigger-1",
            type="trigger",
            position={"x": 300, "y": 0},
            config={"event": "lead_created"},
        ),
        WorkflowNode(
            id="dnc-check",
            type="dncCheck",
            position={"x": 300, "y": 100},
            config={},
            locked=True,
        ),
        WorkflowNode(
            id="calling-window-check",
            type="callingWindowCheck",
            position={"x": 300, "y": 200},
            config={},
            locked=True,
        ),
        WorkflowNode(
            id="call-1",
            type="call",
            position={"x": 300, "y": 320},
            config={"persona": persona},
        ),
        WorkflowNode(
            id="split-1",
            type="conditionalSplit",
            position={"x": 300, "y": 440},
            config={"outcomes": ["interested", "no-answer", "not-interested"]},
        ),
        WorkflowNode(
            id="wait-1",
            type="wait",
            position={"x": 540, "y": 560},
            config={"delayMinutes": retry_delay},
        ),
        WorkflowNode(
            id="call-2",
            type="call",
            position={"x": 540, "y": 680},
            config={"persona": persona},
        ),
        WorkflowNode(
            id="webhook-1",
            type="webhook",
            position={"x": 80, "y": 560},
            config={"url": "", "payloadTemplate": {"workflow_action": "qualified"}},
        ),
        WorkflowNode(
            id="dnc-1",
            type="addToDnc",
            position={"x": 300, "y": 580},
            config={"reason": "caller opted out"},
        ),
    ]
    edges = [
        WorkflowEdge(id=f"e-{uuid4().hex[:6]}", source="trigger-1", target="dnc-check"),
        WorkflowEdge(id=f"e-{uuid4().hex[:6]}", source="dnc-check", target="calling-window-check"),
        WorkflowEdge(id=f"e-{uuid4().hex[:6]}", source="calling-window-check", target="call-1"),
        WorkflowEdge(id=f"e-{uuid4().hex[:6]}", source="call-1", target="split-1"),
        WorkflowEdge(
            id=f"e-{uuid4().hex[:6]}", source="split-1", target="webhook-1", branch="interested"
        ),
        WorkflowEdge(
            id=f"e-{uuid4().hex[:6]}", source="split-1", target="dnc-1", branch="not-interested"
        ),
        WorkflowEdge(
            id=f"e-{uuid4().hex[:6]}", source="split-1", target="wait-1", branch="no-answer"
        ),
    ]
    if include_sms:
        nodes.append(
            WorkflowNode(
                id="sms-1",
                type="sms",
                position={"x": 540, "y": 620},
                config={
                    "template": "Hi {{caller_name}}, we tried reaching you — reply to reschedule."
                },
            )
        )
        edges.append(WorkflowEdge(id=f"e-{uuid4().hex[:6]}", source="wait-1", target="sms-1"))
        edges.append(WorkflowEdge(id=f"e-{uuid4().hex[:6]}", source="sms-1", target="call-2"))
    else:
        edges.append(WorkflowEdge(id=f"e-{uuid4().hex[:6]}", source="wait-1", target="call-2"))

    return WorkflowGraph(nodes=nodes, edges=edges)


async def draft_workflow_graph(
    *,
    description: str,
    persona_keys: list[str],
    llm_model: str = "groq/llama-3.3-70b-versatile",
    mock_providers: bool = True,
) -> DraftWorkflowResult:
    """Draft and compliance-validate a React Flow WorkflowGraph."""
    if mock_providers:
        graph = _build_deterministic_draft(description, persona_keys)
        check = validate_workflow_graph(graph)
        if not check.valid:
            return DraftWorkflowResult(ok=False, error="; ".join(check.errors))
        return DraftWorkflowResult(ok=True, graph=graph)

    from pydantic_ai import Agent
    from pydantic_ai_litellm import LiteLLMModel  # type: ignore[import-not-found]

    agent = Agent(
        model=LiteLLMModel(model_name=llm_model),
        output_type=WorkflowGraph,
        system_prompt=(
            "Generate a valid voice workflow graph with nodes and edges. "
            "Always include one trigger, locked dncCheck ('dnc-check'), locked "
            "callingWindowCheck ('calling-window-check'), and ensure every call/sms node passes "
            "through both locked nodes. "
            f"Available personas: {', '.join(persona_keys) or 'agency-lead-qualifier'}."
        ),
    )
    res = await agent.run(description)
    check = validate_workflow_graph(res.output)
    if not check.valid:
        return DraftWorkflowResult(ok=False, error="; ".join(check.errors))
    return DraftWorkflowResult(ok=True, graph=res.output)

