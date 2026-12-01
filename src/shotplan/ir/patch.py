"""Constraint patches: a follow-up changes the graph, not the form.

P2 starts here. The old `followup.py` fast path is untouched: it still updates
`PlanRequest` directly for simple single-turn changes. This module gives the
same change a typed, provenance-carrying representation so multi-turn can
later converge on a graph instead of overwriting fields.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .constraints import Constraint, ConstraintGraph

OPS = ("upsert", "remove")


@dataclass(frozen=True)
class ConstraintPatch:
    op: str
    field: str
    value: Any = None
    provenance: str = ""
    constraint_id: str = ""

    def __post_init__(self) -> None:
        if self.op not in OPS:
            raise ValueError(f"unsupported patch op: {self.op!r}")
        if not self.field:
            raise ValueError("patch field must not be empty")

    def to_dict(self) -> dict[str, Any]:
        return {
            "op": self.op,
            "field": self.field,
            "value": self.value,
            "provenance": self.provenance,
            "constraint_id": self.constraint_id,
        }


def apply_patches(graph: ConstraintGraph, patches: list[ConstraintPatch]) -> ConstraintGraph:
    """Apply patches in order; preserve ids when replacing an existing field."""
    updated = ConstraintGraph.from_dict(graph.to_dict())
    for patch in patches:
        existing = [item for item in updated.constraints if item.field == patch.field]
        if patch.op == "remove":
            updated.constraints = [item for item in updated.constraints if item.field != patch.field]
            updated.version += 1
            continue
        if existing:
            target = existing[0]
            replacement = Constraint(
                id=target.id,
                field=patch.field,
                op=target.op,
                value=patch.value,
                hardness=target.hardness,
                scope=target.scope,
                provenance=patch.provenance or target.provenance,
                confidence=target.confidence,
            )
            updated.constraints = [
                replacement if item.id == target.id else item for item in updated.constraints
            ]
        else:
            updated.constraints.append(
                Constraint(
                    id=patch.constraint_id or f"c_{len(updated.constraints) + 1}",
                    field=patch.field,
                    op="eq",
                    value=patch.value,
                    provenance=patch.provenance or "followup",
                )
            )
        updated.version += 1
    return updated
