"""Compile a model-proposed constraint patch, or reject it.

The model is allowed to propose, not to mutate state. This boundary is
deliberately boring: a JSON patch list, a whitelist of fields, type checks,
confidence gating and an explicit provenance. Anything outside the schema is
rejected with a reason; low-confidence hard changes become questions.

No provider call lives here. The future planner can call `compile_proposal()`
after the model returns JSON, and the same tests run offline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .constraints import ConstraintGraph
from .patch import ConstraintPatch, apply_patches

FIELDS = {
    "city": (str,),
    "date": (str,),
    "hours": (int, float),
    "budget_cny": (int,),
    "party_size": (int,),
    "styles": (list,),
    "must_include": (list,),
    "avoid": (list,),
    "preferences": (list,),
}
OPS = {"upsert", "remove"}
HARD_FIELDS = {"city", "date", "hours", "budget_cny", "party_size", "styles"}
MIN_HARD_CONFIDENCE = 0.8
MIN_CONFIDENCE = 0.8


@dataclass
class CompileResult:
    accepted: list[ConstraintPatch] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)


def _canonical_value(field_name: str, value: Any) -> Any:
    """Normalise harmless spelling differences the model introduces."""
    if field_name == "city" and isinstance(value, str):
        return value.strip().lower().replace("'", "").replace("’", "")
    return value


def _type_ok(field_name: str, value: Any) -> bool:
    expected = FIELDS[field_name]
    if value is None and field_name in ("must_include", "avoid", "preferences", "styles"):
        return True
    return isinstance(value, expected) and not isinstance(value, bool)


def compile_proposal(raw: Any, graph: ConstraintGraph) -> CompileResult:
    """Validate a proposal without applying it. Caller decides when to apply."""
    result = CompileResult()
    if not isinstance(raw, dict) or not isinstance(raw.get("patches"), list):
        result.rejected.append("proposal must contain a patches list")
        return result
    for index, item in enumerate(raw["patches"]):
        if not isinstance(item, dict):
            result.rejected.append(f"patch {index}: not an object")
            continue
        field_name = item.get("field")
        op = item.get("op")
        if field_name not in FIELDS:
            result.rejected.append(f"patch {index}: unknown field {field_name!r}")
            continue
        if op not in OPS:
            result.rejected.append(f"patch {index}: unknown op {op!r}")
            continue
        value = _canonical_value(field_name, item.get("value"))
        if not _type_ok(field_name, value):
            result.rejected.append(f"patch {index}: bad value type for {field_name}")
            continue
        confidence = item.get("confidence", 1.0)
        try:
            confidence = float(confidence)
        except (TypeError, ValueError):
            result.rejected.append(f"patch {index}: confidence is not a number")
            continue
        if confidence < MIN_CONFIDENCE:
            result.unresolved.append(
                f"patch {index}: {field_name} 置信度 {confidence:.2f} 低于 {MIN_CONFIDENCE}"
            )
            continue
        if op == "remove" and field_name in HARD_FIELDS:
            existing = graph.by_field(field_name)
            if existing and existing[0].hardness == "hard":
                result.rejected.append(f"patch {index}: 不允许删除硬约束 {field_name}")
                continue
        result.accepted.append(
            ConstraintPatch(
                op=op,
                field=field_name,
                value=value,
                provenance=str(item.get("provenance") or "model:proposal"),
                constraint_id=str(item.get("constraint_id") or ""),
            )
        )
    unresolved = raw.get("unresolved")
    if isinstance(unresolved, list):
        result.unresolved.extend(str(item) for item in unresolved)
    return result


def compile_and_apply(raw: Any, graph: ConstraintGraph) -> tuple[ConstraintGraph, CompileResult]:
    result = compile_proposal(raw, graph)
    return apply_patches(graph, result.accepted), result
