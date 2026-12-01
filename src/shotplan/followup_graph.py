"""Bridge the existing follow-up fast path into a typed constraint patch.

The old `apply_followup` remains authoritative for single-turn behaviour.
This wrapper derives the field changes it made and expresses them as graph
patches; a caller can use the graph for multi-turn without changing the API.
"""

from __future__ import annotations

from dataclasses import dataclass

from .domain.models import PlanRequest
from .followup import Followup, apply_followup
from .ir.constraints import ConstraintGraph
from .ir.patch import ConstraintPatch, apply_patches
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


def _diff(previous: PlanRequest, current: PlanRequest, text: str) -> list[ConstraintPatch]:
    before = previous.normalized().to_dict()
    after = current.normalized().to_dict()
    patches: list[ConstraintPatch] = []
    for field in FIELD_OPS:
        if before.get(field) == after.get(field):
            continue
        value = after.get(field)
        if field == "preferences":
            # A deadline is a preference, not a new request field; keep the
            # whole current list so the graph can be replayed without merging.
            patches.append(ConstraintPatch("upsert", field, value, f"followup:{text}"))
        elif field in ("must_include", "avoid", "styles") and not value:
            patches.append(ConstraintPatch("remove", field, None, f"followup:{text}"))
        else:
            patches.append(ConstraintPatch("upsert", field, value, f"followup:{text}"))
    return patches


def apply_followup_with_graph(previous: PlanRequest, text: str) -> GraphFollowup:
    result = apply_followup(previous, text)
    graph = ConstraintGraph(constraints=constraints_from_request(previous))
    if not result.recognized:
        return GraphFollowup(result, graph, [])
    patches = _diff(previous, result.request, text)
    return GraphFollowup(result, apply_patches(graph, patches), patches)
