"""Hybrid follow-up: old fast path first, model only when the fast path doubts itself.

This is a product policy, not a claim that the model is better. It preserves the
zero-cost, sub-second path for the common case and spends ~4s only when the
deterministic parser either refuses, or recognises the sentence but flags more
than one reading ("五小时加一千五"). The second condition is what the frozen
evaluation asked for: "recognised but wrong" was the dominant failure, and a
refusal-only fallback can never see it.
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
    if provider is None:
        # old.recognized here means the fast path asked for clarification, not
        # that it refused; keep the two apart in the reason either way.
        if old.recognized and not old.uncertain:
            reason = ""
        else:
            reason = "old refused or asked for clarification; no provider"
        return HybridFollowup(old, used_model=False, fallback_reason=reason)
    if old.recognized and not old.uncertain:
        return HybridFollowup(old, used_model=False, fallback_reason="")
    graph = ConstraintGraph(constraints=constraints_from_request(previous))
    compiled: CompilerFollowup = apply_compiled_turn(provider, graph, previous, text)
    if compiled.recognized:
        # The gate above only lets an uncertain fast-path answer reach the
        # model, so old.recognized here implies old.uncertain — but branch on
        # uncertainty itself so neither message can become dead code again.
        followup = Followup(
            compiled.request,
            True,
            [f"模型提案：{patch.field} → {patch.value}" for patch in compiled.compiled.accepted],
            (
                "旧规则识别到歧义：" + "；".join(old.uncertainty) + "。已按模型提案调整，请核对。"
                if old.uncertain
                else "旧规则未识别，模型提案通过编译器；请核对字段。"
            ),
        )
        return HybridFollowup(followup, used_model=True, graph=compiled.graph, compiled=compiled.compiled)
    return HybridFollowup(
        old,
        used_model=True,
        graph=compiled.graph,
        compiled=compiled.compiled,
        fallback_reason=(
            "model disagreed with an uncertain fast-path answer; kept the fast path"
            if old.uncertain
            else "model proposal rejected or unresolved"
        ),
    )
