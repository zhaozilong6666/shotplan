"""Cheap, deterministic constraint conflicts before a plan is generated."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .constraints import Constraint, ConstraintGraph


@dataclass(frozen=True)
class Conflict:
    code: str
    message: str
    fields: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "fields": list(self.fields)}


def find_conflicts(graph: ConstraintGraph) -> list[Conflict]:
    conflicts: list[Conflict] = []
    by_field: dict[str, list[Constraint]] = {}
    for constraint in graph.constraints:
        by_field.setdefault(constraint.field, []).append(constraint)

    for field in ("city", "date"):
        values = {str(item.value) for item in by_field.get(field, [])}
        if len(values) > 1:
            conflicts.append(Conflict("CONFLICTING_VALUE", f"{field} 同时被要求为 {sorted(values)}", (field,)))

    must = by_field.get("must_include", [])
    avoid = by_field.get("avoid", [])
    if must and avoid:
        wanted = set(must[0].value or [])
        banned = set(avoid[0].value or [])
        overlap = sorted(wanted & banned)
        if overlap:
            conflicts.append(
                Conflict(
                    "MUST_AND_AVOID",
                    f"地点同时被要求必去和避开：{', '.join(overlap)}",
                    ("must_include", "avoid"),
                )
            )

    for field, floor in (("budget_cny", 0), ("hours", 1), ("party_size", 1)):
        for constraint in by_field.get(field, []):
            try:
                if float(constraint.value) < floor:
                    conflicts.append(Conflict("IMPOSSIBLE_VALUE", f"{field} 不能小于 {floor}", (field,)))
            except (TypeError, ValueError):
                conflicts.append(Conflict("BAD_VALUE", f"{field} 的值不是数字：{constraint.value!r}", (field,)))

    for constraint in by_field.get("styles", []):
        if not constraint.value:
            conflicts.append(Conflict("EMPTY_STYLES", "风格列表不能为空", ("styles",)))
    return conflicts
