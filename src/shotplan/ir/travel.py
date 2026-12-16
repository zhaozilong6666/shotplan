"""Travel adapter: the first domain on top of the neutral IR.

This is intentionally an adapter, not a rewrite. The existing `Plan` remains
the API/CLI shape; the IR is built from it and rendered back. P1 will move the
rules onto the IR one at a time, with a dual-run comparison before any
behaviour changes.
"""

from __future__ import annotations

from typing import Any

from ..domain.models import Plan, PlanRequest, TimeSlot, fmt_minutes, to_minutes
from .constraints import Constraint
from .model import Action, Dependency, Evidence, Interval, IRValidationError, PlanIR, Resource


def constraints_from_request(request: PlanRequest) -> list[Constraint]:
    req = request.normalized()
    return [
        Constraint("c_city", "city", "eq", req.city, scope="plan"),
        Constraint("c_date", "date", "eq", req.date, scope="plan"),
        Constraint("c_hours", "hours", "lte", req.hours, scope="plan"),
        Constraint("c_budget", "budget_cny", "lte", req.budget_cny, scope="plan"),
        Constraint("c_party", "party_size", "lte", req.party_size, scope="plan"),
        Constraint("c_styles", "styles", "contains_all", list(req.styles), scope="plan"),
        Constraint("c_must", "must_include", "contains_all", list(req.must_include), scope="plan"),
        Constraint("c_avoid", "avoid", "excludes_all", list(req.avoid), scope="plan"),
        Constraint("c_preferences", "preferences", "contains_all", list(req.preferences), scope="plan"),
    ]


def to_ir(plan: Plan, request: PlanRequest | None = None) -> PlanIR:
    resources: dict[str, Resource] = {}
    actions: list[Action] = []
    evidence: list[Evidence] = []
    seen_refs: set[str] = set()

    for index, slot in enumerate(plan.slots):
        start = to_minutes(slot.start)
        end = to_minutes(slot.end)
        locations = [slot.location_id] if slot.location_id else []
        for location in locations:
            resources.setdefault(location, Resource(location, "location", location))
        for ref in slot.source_refs:
            if ref and ref not in seen_refs:
                seen_refs.add(ref)
                evidence.append(Evidence(f"ev_{len(evidence) + 1}", "source_ref", ref, slot.label))
        actions.append(
            Action(
                id=f"a_{index + 1}",
                kind=slot.activity,
                label=slot.label or slot.activity,
                interval=Interval(start, end),
                resource_ids=tuple(locations),
                cost_cny=int(slot.cost_cny),
                source_refs=tuple(slot.source_refs),
                notes=slot.notes,
            )
        )

    dependencies = [
        Dependency(actions[i - 1].id, actions[i].id, "finish_to_start", 0)
        for i in range(1, len(actions))
    ]
    metadata = {
        "plan_id": plan.plan_id,
        "request_id": plan.request_id,
        "city": plan.city,
        "date": plan.date,
        "styling": dict(plan.styling),
        "total_cost_cny": int(plan.total_cost_cny),
        "alternatives": list(plan.alternatives),
        "provider": plan.provider,
        "prompt_version": plan.prompt_version,
    }
    return PlanIR(
        domain="travel",
        actions=actions,
        resources=list(resources.values()),
        dependencies=dependencies,
        constraints=constraints_from_request(request) if request is not None else [],
        assumptions=list(plan.assumptions),
        evidence=evidence,
        metadata=metadata,
    )


def _evidence_refs_in_order(ir: PlanIR) -> list[str]:
    """Plan-level refs in the order the plan cites them, not sorted.

    `to_ir` builds evidence slot by slot, so its order is the order the plan
    cites its sources (styling ref first, then locations). Sorting here made
    `to_plan(to_ir(plan)) != plan` on 69 of 69 offline plans -- the values
    matched, only the order moved -- which quietly broke the round-trip
    contract P1 rests on. Evidence order is the only surviving record of the
    original order, so read it back instead of re-sorting.
    """
    seen: set[str] = set()
    refs: list[str] = []
    for item in ir.evidence:
        if item.kind == "source_ref" and item.ref and item.ref not in seen:
            seen.add(item.ref)
            refs.append(item.ref)
    return refs


def to_plan(ir: PlanIR) -> Plan:
    ir.validate()
    if ir.domain != "travel":
        raise IRValidationError(f"travel adapter cannot render domain {ir.domain!r}")
    resources = {resource.id: resource for resource in ir.resources}
    slots: list[TimeSlot] = []
    for action in sorted(ir.actions, key=lambda item: item.interval.start_min):
        location_id = ""
        for resource_id in action.resource_ids:
            if resources[resource_id].kind == "location":
                location_id = resource_id
                break
        slots.append(
            TimeSlot(
                start=fmt_minutes(action.interval.start_min),
                end=fmt_minutes(action.interval.end_min),
                activity=action.kind,
                location_id=location_id,
                label=action.label,
                cost_cny=action.cost_cny,
                source_refs=list(action.source_refs),
                notes=action.notes,
            )
        )
    metadata: dict[str, Any] = ir.metadata
    total = metadata.get("total_cost_cny")
    return Plan(
        plan_id=str(metadata.get("plan_id", "")),
        request_id=str(metadata.get("request_id", "")),
        city=str(metadata.get("city", "xian")),
        date=str(metadata.get("date", "")),
        slots=slots,
        styling=dict(metadata.get("styling") or {}),
        total_cost_cny=int(total if total is not None else sum(slot.cost_cny for slot in slots)),
        alternatives=list(metadata.get("alternatives") or []),
        assumptions=list(ir.assumptions),
        source_refs=_evidence_refs_in_order(ir),
        provider=str(metadata.get("provider", "mock")),
        prompt_version=str(metadata.get("prompt_version", "planner-v1")),
    )
