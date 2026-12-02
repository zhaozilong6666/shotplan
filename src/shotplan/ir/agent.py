"""Provider -> proposal JSON -> compiler -> graph.

This is the contract the future constraint-compiler model must satisfy. The
rule-based proposal provider exists for offline A/B only; it is not a model and
must never be presented as one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from ..domain.models import PlanRequest
from ..followup import apply_followup
from ..followup_graph import _diff
from .compiler import CompileResult, compile_and_apply
from .conflicts import Conflict, find_conflicts
from .constraints import ConstraintGraph
from .render import request_from_graph


class ProposalProvider(Protocol):
    def propose(
        self,
        request: PlanRequest,
        graph: ConstraintGraph,
        text: str,
        *,
        deadline: float | None = None,
    ) -> dict[str, Any]: ...


class OpenAIProposalProvider:
    """Adapt the real provider's descriptive method to the proposal protocol."""

    name = "openai-proposal"

    def __init__(self, provider: Any) -> None:
        self.provider = provider

    def propose(
        self,
        request: PlanRequest,
        graph: ConstraintGraph,
        text: str,
        *,
        deadline: float | None = None,
    ) -> dict[str, Any]:
        return self.provider.propose_constraints(
            request, graph, text, deadline=deadline
        )


class RuleProposalProvider:
    """Offline stand-in: proposes the same field diff as the fast path."""

    name = "rule-proposal"

    def propose(self, request: PlanRequest, graph: ConstraintGraph, text: str, *, deadline=None) -> dict[str, Any]:
        del graph, deadline
        result = apply_followup(request, text)
        if not result.recognized:
            return {"patches": [], "unresolved": []}
        patches = _diff(request, result.request, text)
        return {
            "patches": [
                {
                    "op": patch.op,
                    "field": patch.field,
                    "value": patch.value,
                    "provenance": patch.provenance,
                    "confidence": 1.0,
                }
                for patch in patches
            ],
            "unresolved": [],
        }


@dataclass
class CompilerFollowup:
    request: PlanRequest
    graph: ConstraintGraph
    compiled: CompileResult
    recognized: bool
    conflicts: list[Conflict] = field(default_factory=list)


def apply_compiled_turn(
    provider: ProposalProvider,
    graph: ConstraintGraph,
    request: PlanRequest,
    text: str,
    *,
    deadline: float | None = None,
) -> CompilerFollowup:
    raw = provider.propose(request, graph, text, deadline=deadline)
    updated, compiled = compile_and_apply(raw, graph)
    materialized = request_from_graph(updated, request)
    return CompilerFollowup(
        request=materialized,
        graph=updated,
        compiled=compiled,
        recognized=bool(compiled.accepted),
        conflicts=find_conflicts(updated),
    )
