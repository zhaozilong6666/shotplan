"""Bridge the existing follow-up fast path into a typed constraint patch.

The old `apply_followup` remains authoritative for single-turn behaviour.
This wrapper derives the field changes it made and expresses them as graph
patches; a caller can use the graph for multi-turn without changing the API.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .domain.models import PlanRequest
from .followup import Followup, apply_followup
from .ir.conflicts import Conflict, find_conflicts
from .ir.constraints import ConstraintGraph
from .ir.patch import ConstraintPatch, apply_patches
from .ir.render import request_from_graph
from .ir.travel import constraints_from_request

FIELD_OPS = {
    "city": "eq",
    "date": "eq",
    "hours": "lte",
    "budget_cny": "lte",
    "party_size": "lte",
    "styles": "contains_all",
    "must_include": "contains_all",
    "avoid": "excludes_all",
    "preferences": "contains_all",
}


@dataclass
class GraphFollowup:
    followup: Followup
    graph: ConstraintGraph
    patches: list[ConstraintPatch]
    request: PlanRequest | None = None
    conflicts: list[Conflict] = field(default_factory=list)


def _diff(previous: PlanRequest, current: PlanRequest, text: str) -> list[ConstraintPatch]:
    before = previous.normalized().to_dict()
    after = current.normalized().to_dict()
    patches: list[ConstraintPatch] = []
    for field_name in FIELD_OPS:
        if before.get(field_name) == after.get(field_name):
            continue
        value = after.get(field_name)
        if field_name == "preferences":
            # A deadline is a preference, not a new request field; keep the
            # whole current list so the graph can be replayed without merging.
            patches.append(ConstraintPatch("upsert", field_name, value, f"followup:{text}"))
        else:
            patches.append(ConstraintPatch("upsert", field_name, value, f"followup:{text}"))
    return patches


def apply_followup_with_graph(
    previous: PlanRequest, text: str, result: Followup | None = None
) -> GraphFollowup:
    """`result` lets a caller supply an already-computed follow-up (model path)."""
    result = result if result is not None else apply_followup(previous, text)
    graph = ConstraintGraph(constraints=constraints_from_request(previous))
    if not result.recognized:
        return GraphFollowup(result, graph, [], previous, find_conflicts(graph))
    patches = _diff(previous, result.request, text)
    updated = apply_patches(graph, patches)
    return GraphFollowup(result, updated, patches, request_from_graph(updated, previous), find_conflicts(updated))


def apply_turn(
    graph: ConstraintGraph,
    previous: PlanRequest,
    text: str,
    result: Followup | None = None,
) -> GraphFollowup:
    """Apply one follow-up to an existing graph and materialise its request."""
    result = result if result is not None else apply_followup(previous, text)
    if not result.recognized:
        return GraphFollowup(result, graph, [], previous)
    patches = _diff(previous, result.request, text)
    updated = apply_patches(graph, patches)
    return GraphFollowup(
        result, updated, patches, request_from_graph(updated, previous), find_conflicts(updated)
    )


def replay_graph(initial: PlanRequest, turns: list[str]) -> GraphFollowup:
    """Replay a conversation through graph patches; old parser still proposes."""
    graph = ConstraintGraph(constraints=constraints_from_request(initial))
    previous = initial
    final = GraphFollowup(Followup(initial, False, [], ""), graph, [], initial, find_conflicts(graph))
    for text in turns:
        final = apply_turn(final.graph, previous, text)
        previous = final.request or previous
    return final
