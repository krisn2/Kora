"""Dry-run simulator for Workflow Canvas preview mode."""

from dataclasses import dataclass

from kora_shared.models import WorkflowGraph


@dataclass(frozen=True)
class PreviewStep:
    node_id: str
    node_type: str
    branch_taken: str | None = None


def walk_workflow_preview(
    graph: WorkflowGraph,
    outcomes_by_split: dict[str, str] | None = None,
    *,
    max_steps: int = 50,
) -> list[PreviewStep]:
    outcomes = outcomes_by_split or {}
    nodes_by_id = {n.id: n for n in graph.nodes}
    triggers = [n for n in graph.nodes if n.type == "trigger"]
    if not triggers:
        return []

    steps: list[PreviewStep] = []
    current_id: str | None = triggers[0].id
    seen = 0

    while current_id and seen < max_steps:
        seen += 1
        node = nodes_by_id.get(current_id)
        if not node:
            break
        outgoing = [e for e in graph.edges if e.source == current_id]
        if not outgoing:
            steps.append(PreviewStep(node_id=node.id, node_type=node.type))
            break

        if node.type == "conditionalSplit":
            desired = outcomes.get(node.id, "default")
            edge = next((e for e in outgoing if e.branch == desired), None)
            if edge is None:
                edge = next((e for e in outgoing if e.branch == "default"), outgoing[0])
            steps.append(
                PreviewStep(node_id=node.id, node_type=node.type, branch_taken=edge.branch)
            )
            current_id = edge.target
        else:
            steps.append(PreviewStep(node_id=node.id, node_type=node.type))
            current_id = outgoing[0].target

    return steps

