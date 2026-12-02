"""Materialise a PlanRequest from a ConstraintGraph."""

from __future__ import annotations

from ..domain.models import PlanRequest
from .constraints import ConstraintGraph


def request_from_graph(graph: ConstraintGraph, base: PlanRequest) -> PlanRequest:
    """Materialise the request the graph currently describes.

    Fields absent from the graph fall back to the previous request; that keeps
    the fast path's defaults intact while still making the graph authoritative
    for every field the follow-up actually touched.
    """
    values = base.to_dict()
    for constraint in graph.constraints:
        if constraint.field in ("styles", "must_include", "avoid", "preferences"):
            values[constraint.field] = list(constraint.value or [])
        elif constraint.field in ("city", "date"):
            values[constraint.field] = str(constraint.value)
        elif constraint.field in ("hours", "budget_cny", "party_size"):
            values[constraint.field] = constraint.value
    return PlanRequest.from_dict(values)
