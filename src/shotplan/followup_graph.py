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


@dataclass
class GraphFollowup:
    followup: Followup
    graph: ConstraintGraph
    patches: list[ConstraintPatch]
    request: PlanRequest | None = None
    conflicts: list[Conflict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _diff(
    previous: PlanRequest,
    current: PlanRequest,
    text: str,
    *,
    provenance: dict[str, str] | None = None,
) -> list[ConstraintPatch]:
    before = previous.normalized().to_dict()
    after = current.normalized().to_dict()
    patches: list[ConstraintPatch] = []
    for field_name in set(before) | set(after):
        if field_name == "request_id" or before.get(field_name) == after.get(field_name):
            continue
        # A field that vanished was removed on purpose; an upsert with the
        # cleared value replays the same intent through apply_patches.
        value = after.get(field_name)
        source = provenance.get(field_name) if provenance else None
        patches.append(
            ConstraintPatch("upsert", field_name, value, source or f"followup:{text}")
        )
    return patches


def apply_followup_with_graph(
    previous: PlanRequest,
    text: str,
    result: Followup | None = None,
    *,
    patch_provenance: dict[str, str] | None = None,
) -> GraphFollowup:
    """`result` lets a caller supply an already-computed follow-up (model path)."""
    result = result if result is not None else apply_followup(previous, text)
    graph = ConstraintGraph(constraints=constraints_from_request(previous))
    if not result.recognized:
        return GraphFollowup(result, graph, [], previous, find_conflicts(graph))
    patches = _diff(previous, result.request, text, provenance=patch_provenance)
    updated = apply_patches(graph, patches)
    return GraphFollowup(result, updated, patches, request_from_graph(updated, previous), find_conflicts(updated))


def apply_turn(
    graph: ConstraintGraph,
    previous: PlanRequest,
    text: str,
    result: Followup | None = None,
    *,
    patch_provenance: dict[str, str] | None = None,
) -> GraphFollowup:
    """Apply one follow-up to an existing graph and materialise its request."""
    result = result if result is not None else apply_followup(previous, text)
    if not result.recognized:
        # Same contract as apply_followup_with_graph: an unrecognised turn still
        # gets its conflicts checked, otherwise api.py silently loses them.
        return GraphFollowup(result, graph, [], previous, find_conflicts(graph))
    patches = _diff(previous, result.request, text, provenance=patch_provenance)
    updated = apply_patches(graph, patches)
    return GraphFollowup(
        result, updated, patches, request_from_graph(updated, previous), find_conflicts(updated)
    )


def replay_graph(initial: PlanRequest, turns: list[str]) -> GraphFollowup:
    """Replay a conversation through graph patches; old parser still proposes."""
    graph = ConstraintGraph(constraints=constraints_from_request(initial))
    previous = initial
    final = GraphFollowup(Followup(initial, False, [], ""), graph, [], initial, find_conflicts(graph))
    for turn_number, text in enumerate(turns, start=1):
        final = apply_turn(final.graph, previous, text)
        if not final.followup.recognized:
            # An unrecognised or ambiguous turn changes nothing, but it must not
            # vanish from the record either — otherwise replaying a conversation
            # silently drops turns the user actually sent.
            final.notes.append(f"第 {turn_number} 轮未生效：{final.followup.message}")
        previous = final.request or previous
    return final
