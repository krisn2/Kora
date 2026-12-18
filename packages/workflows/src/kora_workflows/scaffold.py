"""Locked compliance scaffold and save-time graph validation for Workflow Canvas."""

from collections import deque
from dataclasses import dataclass
from uuid import uuid4

from kora_shared.models import WorkflowEdge, WorkflowGraph, WorkflowNode

_CONTACT_NODE_TYPES = frozenset({"call", "sms"})
_REQUIRED_LOCKED_TYPES = ("dncCheck", "callingWindowCheck")


def build_blank_workflow_scaffold() -> WorkflowGraph:
    """Create a blank workflow seeded with mandatory locked compliance checkpoints."""
    trigger_id = f"trigger-{uuid4().hex[:8]}"
    dnc_id = f"dnc-check-{uuid4().hex[:8]}"
    window_id = f"calling-window-check-{uuid4().hex[:8]}"
    call_id = f"call-{uuid4().hex[:8]}"
    return WorkflowGraph(
        nodes=[
            WorkflowNode(
                id=trigger_id,
                type="trigger",
                position={"x": 0, "y": 0},
                config={"event": "lead_created"},
            ),
            WorkflowNode(
                id=dnc_id,
                type="dncCheck",
                position={"x": 0, "y": 150},
                config={},
                locked=True,
            ),
            WorkflowNode(
                id=window_id,
                type="callingWindowCheck",
                position={"x": 0, "y": 300},
                config={},
                locked=True,
            ),
            WorkflowNode(
                id=call_id,
                type="call",
                position={"x": 0, "y": 450},
                config={"persona": "agency-lead-qualifier"},
            ),
        ],
        edges=[
            WorkflowEdge(id=f"edge-{uuid4().hex[:8]}", source=trigger_id, target=dnc_id),
            WorkflowEdge(id=f"edge-{uuid4().hex[:8]}", source=dnc_id, target=window_id),
            WorkflowEdge(id=f"edge-{uuid4().hex[:8]}", source=window_id, target=call_id),
        ],
    )


@dataclass(frozen=True)
class GraphValidationResult:
    valid: bool
    errors: list[str]
    warnings: list[str]


def validate_locked_nodes_enforced(graph: WorkflowGraph) -> tuple[bool, str | None]:
    """Ensure every call/sms node is reachable only through locked compliance nodes."""
    triggers = [n for n in graph.nodes if n.type == "trigger"]
    if not triggers:
        return False, "Graph has no trigger node."
    trigger_node = triggers[0]

    for required_type in _REQUIRED_LOCKED_TYPES:
        if not any(n.locked and n.type == required_type for n in graph.nodes):
            return False, f"Graph is missing a required locked {required_type} node."

    contact_nodes = [n for n in graph.nodes if n.type in _CONTACT_NODE_TYPES]
    if not contact_nodes:
        return True, None

    locked_ids = {n.id for n in graph.nodes if n.locked}
    reachable_without_locked: set[str] = {trigger_node.id}
    queue: deque[str] = deque([trigger_node.id])

    while queue:
        current = queue.popleft()
        for edge in graph.edges:
            if edge.source != current:
                continue
            if edge.source in locked_ids or edge.target in locked_ids:
                continue
            if edge.target not in reachable_without_locked:
                reachable_without_locked.add(edge.target)
                queue.append(edge.target)

    bypassed = [n.id for n in contact_nodes if n.id in reachable_without_locked]
    if bypassed:
        return (
            False,
            f"Customer contact node(s) {', '.join(bypassed)} bypass required compliance checks.",
        )
    return True, None


def validate_workflow_graph(graph: WorkflowGraph) -> GraphValidationResult:
    errors: list[str] = []
    warnings: list[str] = []

    node_ids = {n.id for n in graph.nodes}
    triggers = [n for n in graph.nodes if n.type == "trigger"]
    if len(triggers) != 1:
        errors.append("Workflow graph must contain exactly one trigger node.")

    for edge in graph.edges:
        if edge.source not in node_ids or edge.target not in node_ids:
            errors.append(f"Edge {edge.id} references unknown node.")

    locked_ok, locked_err = validate_locked_nodes_enforced(graph)
    if not locked_ok and locked_err:
        errors.append(locked_err)

    for node in graph.nodes:
        if node.type == "call" and not str(node.config.get("persona", "")).strip():
            warnings.append(f"Call node {node.id} has no agent persona selected.")

    return GraphValidationResult(valid=len(errors) == 0, errors=errors, warnings=warnings)

