"""Hybrid follow-up: old fast path first, model proposal only when it refuses.

This is a product policy, not a claim that the model is better. It preserves
the zero-cost, sub-second path for the common case and spends ~4s only when the
deterministic parser says it cannot recognise the request.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .domain.models import PlanRequest
from .followup import Followup, apply_followup
from .ir.agent import CompilerFollowup, ProposalProvider, apply_compiled_turn
from .ir.constraints import ConstraintGraph
from .ir.travel import constraints_from_request


@dataclass
class HybridFollowup:
    followup: Followup
    used_model: bool
    graph: ConstraintGraph | None = None
    compiled: Any = None
    fallback_reason: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


def apply_followup_hybrid(
    previous: PlanRequest,
    text: str,
    provider: ProposalProvider | None = None,
) -> HybridFollowup:
    old = apply_followup(previous, text)
    if old.recognized or provider is None:
        reason = "" if old.recognized else "old refused; no provider"
        return HybridFollowup(old, used_model=False, fallback_reason=reason)
    graph = ConstraintGraph(constraints=constraints_from_request(previous))
    compiled: CompilerFollowup = apply_compiled_turn(provider, graph, previous, text)
    if compiled.recognized:
        followup = Followup(
            compiled.request,
            True,
            [f"模型提案：{patch.field} → {patch.value}" for patch in compiled.compiled.accepted],
            "旧规则未识别，模型提案通过编译器；请核对字段。",
        )
        return HybridFollowup(followup, used_model=True, graph=compiled.graph, compiled=compiled.compiled)
    return HybridFollowup(
        old,
        used_model=True,
        graph=compiled.graph,
        compiled=compiled.compiled,
        fallback_reason="model proposal rejected or unresolved",
    )
