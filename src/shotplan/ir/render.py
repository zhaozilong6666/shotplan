"""Materialise a PlanRequest from a ConstraintGraph."""

from __future__ import annotations

from ..domain.models import PlanRequest
from .constraints import ConstraintGraph
from .travel import constraints_from_request


def request_from_graph(graph: ConstraintGraph, base: PlanRequest) -> PlanRequest:
    """Materialise the request the graph currently describes.

    Fields absent from the graph fall back to the previous request; that keeps
    the fast path's defaults intact while still making the graph authoritative
    for every field the follow-up actually touched — except a field the base
    request had but the graph no longer carries, which is a deliberate removal
    and must be cleared, not restored.
    """
    values = base.to_dict()
    present = {constraint.field for constraint in graph.constraints}
    # constraints_from_request emits every field of the base request, so a
    # base field missing from the graph was removed on purpose. Falling back
    # to the old value would undo the removal while still reporting success.
    removed = {c.field for c in constraints_from_request(base)} - present
    for field_name in removed:
        if field_name in ("styles", "must_include", "avoid", "preferences"):
            values[field_name] = []
    for constraint in graph.constraints:
        if constraint.field in ("styles", "must_include", "avoid", "preferences"):
            values[constraint.field] = list(constraint.value or [])
        elif constraint.field in ("city", "date"):
            values[constraint.field] = str(constraint.value)
        elif constraint.field in ("hours", "budget_cny", "party_size"):
            values[constraint.field] = constraint.value
    return PlanRequest.from_dict(values)
