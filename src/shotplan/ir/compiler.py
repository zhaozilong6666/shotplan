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
# "delta" is resolved here, never applied: the compiler owns the arithmetic so a
# model cannot turn "省下三百" into the absolute budget 300, or 1200 by mistake.
OPS = {"upsert", "remove", "delta"}
DELTA_FIELDS = {"hours", "budget_cny", "party_size"}
HOURS_FLOOR, HOURS_CEILING = 1.0, 12.0
HARD_FIELDS = {"city", "date", "hours", "budget_cny", "party_size", "styles"}
# Changing a user's hard constraint is more dangerous than adding a preference:
# a hallucinated `city=harbin` or `budget=1` silently rewrites the brief. Such
# changes need a *higher* bar than an ordinary patch. This used to be a dead
# constant -- hard fields were accepted at the same 0.8 as everything else.
MIN_HARD_CONFIDENCE = 0.9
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


def _plausible_value(field_name: str, value: Any) -> bool:
    """Range-check the same fields the delta path already clamps.

    Without this, a high-confidence hallucination such as ``hours=1`` or
    ``budget_cny=1`` replaces the user's real brief with a nonsense one. The
    prompt rules say the compiler owns arithmetic; it must own plausibility too.
    """
    try:
        if field_name == "hours":
            return HOURS_FLOOR <= float(value) <= HOURS_CEILING
        if field_name == "budget_cny":
            return int(value) >= 0
        if field_name == "party_size":
            return int(value) >= 1
    except (TypeError, ValueError, OverflowError):
        return False
    return True


def _resolve_delta(
    index: int,
    field_name: str,
    item: dict[str, Any],
    graph: ConstraintGraph,
    result: CompileResult,
) -> Any:
    """Turn a signed delta into an absolute value using the graph's current one."""
    if field_name not in DELTA_FIELDS:
        result.rejected.append(f"patch {index}: {field_name} 不支持增量")
        return None
    delta = item.get("delta")
    if delta is None:
        result.rejected.append(f"patch {index}: delta is missing")
        return None
    try:
        delta = float(delta)
    except (TypeError, ValueError):
        result.rejected.append(f"patch {index}: delta is not a number")
        return None
    if delta == 0 or abs(delta) > 10000:
        result.rejected.append(f"patch {index}: implausible delta {delta}")
        return None
    existing = graph.by_field(field_name)
    if not existing:
        result.unresolved.append(f"patch {index}: {field_name} 没有基线值，无法计算增量")
        return None
    try:
        base = float(existing[0].value)
    except (TypeError, ValueError):
        result.rejected.append(f"patch {index}: {field_name} 基线值不是数字")
        return None
    target = base + delta
    if field_name == "budget_cny":
        if target < 0:
            result.rejected.append(f"patch {index}: 预算增量结果为负")
            return None
        return int(round(target))
    if field_name == "hours":
        if target < HOURS_FLOOR or target > HOURS_CEILING:
            result.rejected.append(f"patch {index}: 时长增量超出 {HOURS_FLOOR}-{HOURS_CEILING} 小时")
            return None
        return round(target, 2)
    if target < 1:
        result.rejected.append(f"patch {index}: 人数增量小于 1")
        return None
    return int(round(target))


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
        if op == "delta":
            resolved = _resolve_delta(index, field_name, item, graph, result)
            if resolved is None:
                continue
            # A delta on a hard field is still a rewrite of a user constraint;
            # hold it to the same confidence bar as an upsert.
            confidence = item.get("confidence", 1.0)
            try:
                confidence = float(confidence)
            except (TypeError, ValueError):
                confidence = 0.0
            if field_name in HARD_FIELDS and graph.by_field(field_name) and confidence < MIN_HARD_CONFIDENCE:
                result.unresolved.append(
                    f"patch {index}: {field_name} 是用户硬约束，置信度 {confidence:.2f} "
                    f"低于 {MIN_HARD_CONFIDENCE}，需确认"
                )
                continue
            result.accepted.append(
                ConstraintPatch(
                    op="upsert",
                    field=field_name,
                    value=resolved,
                    provenance=str(item.get("provenance") or "model:proposal"),
                    constraint_id=str(item.get("constraint_id") or ""),
                )
            )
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
        threshold = (
            MIN_HARD_CONFIDENCE
            if field_name in HARD_FIELDS and graph.by_field(field_name)
            else MIN_CONFIDENCE
        )
        if confidence < threshold:
            result.unresolved.append(
                f"patch {index}: {field_name} 置信度 {confidence:.2f} 低于 {threshold}"
            )
            continue
        if not _plausible_value(field_name, value):
            result.rejected.append(f"patch {index}: implausible value for {field_name}")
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
