"""Which follow-up parser answers a turn, and how the choice is recorded.

Three policies exist because the measurements disagree with intuition:

* ``rules``  - the deterministic fast path. Sub-second, zero cost, and on the
  frozen sets it is the weakest of the three (55/60 and 58/60).
* ``hybrid`` - rules first, model only when rules refuse or flag ambiguity.
  Cheap, but capped by the fast path's confident mistakes (56/60 and 58/60).
* ``model``  - the provider proposes, the compiler disposes. Best on both
  frozen sets (59/60, 60/60) at ~4s per turn.
* ``shadow`` - answer with ``rules``, also compute ``model``, and write the
  disagreement to a log. It costs a model call but changes no behaviour, which
  is the only honest way to collect real-traffic evidence before switching.

The policy is a deployment decision, not a code change: `SHOTPLAN_FOLLOWUP_POLICY`.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .domain.models import PlanRequest
from .followup import Followup
from .followup_graph import GraphFollowup, apply_followup_with_graph, apply_turn
from .followup_hybrid import apply_followup_hybrid
from .ir.agent import ProposalProvider, apply_compiled_turn
from .ir.constraints import ConstraintGraph
from .ir.patch import ConstraintPatch
from .ir.travel import constraints_from_request

POLICIES = ("rules", "hybrid", "model", "shadow")
LOGGER = logging.getLogger(__name__)


@dataclass
class PolicyOutcome:
    result: GraphFollowup
    policy: str
    used_model: bool
    notes: list[str] = field(default_factory=list)
    shadow: dict[str, Any] | None = None


def _model_followup(
    previous: PlanRequest,
    text: str,
    provider: ProposalProvider,
    graph: ConstraintGraph | None,
) -> tuple[Followup, ConstraintGraph, list[ConstraintPatch], list[str]]:
    """Ask the model, compile the proposal, and keep the graph if it accepted."""
    base_graph = graph or ConstraintGraph(constraints=constraints_from_request(previous))
    compiled = apply_compiled_turn(provider, base_graph, previous, text)
    if not compiled.recognized:
        return (
            Followup(previous, False, [], "模型提案未通过编译器。"),
            base_graph,
            [],
            list(compiled.compiled.rejected) + list(compiled.compiled.unresolved),
        )
    notes = [f"模型提案：{patch.field} → {patch.value}" for patch in compiled.compiled.accepted]
    followup = Followup(compiled.request, True, notes, "已按模型提案调整：" + "；".join(notes))
    return followup, compiled.graph, list(compiled.compiled.accepted), notes


def _diff_payload(rules: Followup, model: Followup) -> dict[str, Any]:
    """Only the fields the two parsers disagree on."""
    # Both sides go through normalized() first: comparing a raw "Xi'an" against
    # a normalised "xian" would log a disagreement that never existed and pollute
    # any decision made from this log.
    before = rules.request.normalized().to_dict()
    after = model.request.normalized().to_dict()
    fields = [
        name
        for name in set(before) | set(after)
        if name != "request_id" and before.get(name) != after.get(name)
    ]
    return {
        "agree": not fields and rules.recognized == model.recognized,
        "fields": sorted(fields),
        "rules": {name: before.get(name) for name in fields},
        "model": {name: after.get(name) for name in fields},
        "rules_recognized": rules.recognized,
        "model_recognized": model.recognized,
        "rules_uncertain": rules.uncertainty,
    }


def _record_shadow(path: Path | str | None, payload: dict[str, Any]) -> None:
    if not path:
        return
    try:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except OSError as exc:  # logging must never fail the user's turn
        LOGGER.warning("shadow log write failed: %s", exc)


def apply_policy(
    previous: PlanRequest,
    text: str,
    *,
    policy: str = "rules",
    provider: ProposalProvider | None = None,
    graph: ConstraintGraph | None = None,
    shadow_path: Path | str | None = None,
) -> PolicyOutcome:
    """Answer one follow-up turn under the configured policy."""
    notes: list[str] = []
    if policy not in POLICIES:
        # A typo'd env var must not silently behave like rules: the operator
        # would otherwise believe a policy is active that never runs.
        notes.append(f"未知 policy={policy!r}，已退回 rules")
        policy = "rules"
    if policy not in ("rules",) and provider is None:
        notes.append(f"policy={policy} 但未配置模型，已退回 rules")
        policy = "rules"

    if policy == "rules":
        result = (
            apply_turn(graph, previous, text) if graph is not None
            else apply_followup_with_graph(previous, text)
        )
        return PolicyOutcome(result, policy, False, notes)

    if policy == "hybrid":
        hybrid = apply_followup_hybrid(previous, text, provider)
        result = (
            apply_turn(graph, previous, text, hybrid.followup) if graph is not None
            else apply_followup_with_graph(previous, text, hybrid.followup)
        )
        if hybrid.fallback_reason:
            notes.append(hybrid.fallback_reason)
        return PolicyOutcome(result, policy, hybrid.used_model, notes)

    if policy == "shadow":
        rules_result = (
            apply_turn(graph, previous, text) if graph is not None
            else apply_followup_with_graph(previous, text)
        )
        assert provider is not None
        model_followup, _model_graph, _model_patches, model_notes = _model_followup(
            previous, text, provider, graph
        )
        payload = {
            "text": text,
            "previous": previous.to_dict(),
            "rules": rules_result.followup.to_dict(),
            "model_followup": model_followup.to_dict(),
            "diff": _diff_payload(rules_result.followup, model_followup),
            "notes": model_notes,
        }
        if not shadow_path:
            # Shadow exists to collect evidence; silently skipping the write
            # means paying ~4s per turn and learning nothing, so say it out loud.
            notes.append("shadow: 未配置 shadow_path，本轮只付模型调用、不留证据")
        _record_shadow(shadow_path, payload)
        return PolicyOutcome(
            rules_result, policy, False, notes + ["shadow: 仅记录差异，回答仍用 rules"], payload
        )

    assert provider is not None
    model_followup, model_graph, _model_patches, model_notes = _model_followup(
        previous, text, provider, graph
    )
    if model_followup.recognized:
        # The compiler stamped provenance onto model_graph already; carry it
        # through the re-diff so the final graph does not claim a rule parsed
        # what was actually a model proposal.
        provenance = {constraint.field: constraint.provenance for constraint in model_graph.constraints}
        result = (
            apply_turn(model_graph, previous, text, model_followup, patch_provenance=provenance)
            if graph is not None
            else apply_followup_with_graph(previous, text, model_followup, patch_provenance=provenance)
        )
        return PolicyOutcome(result, policy, True, model_notes)

    notes.extend(model_notes)
    notes.append("模型未通过编译器，已退回 rules")
    result = (
        apply_turn(graph, previous, text) if graph is not None
        else apply_followup_with_graph(previous, text)
    )
    return PolicyOutcome(result, "rules", True, notes)
