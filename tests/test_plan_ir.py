"""The IR contract: round-trip first, rules later (P1)."""

from __future__ import annotations

import pytest

from shotplan.domain.models import Plan, PlanRequest, TimeSlot
from shotplan.ir import ConstraintGraph, Interval, IRValidationError, PlanIR
from shotplan.ir.travel import to_ir, to_plan


def _plan() -> Plan:
    return Plan(
        plan_id="plan_1",
        request_id="req_1",
        city="xian",
        date="2026-10-04",
        slots=[
            TimeSlot("09:00", "10:30", "makeup", "studio", "唐制妆造", 300, ["styles.json#tang"], "提前到店"),
            TimeSlot("10:50", "12:20", "shoot", "city_wall", "城墙外景", 200, ["locations.json#city_wall"], ""),
        ],
        styling={"name": "唐制"},
        total_cost_cny=500,
        assumptions=["天气允许外景"],
        provider="mock",
        prompt_version="planner-v2",
    )


def _request() -> PlanRequest:
    return PlanRequest(city="xian", date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])


def test_round_trip_preserves_travel_plan_fields():
    original = _plan()
    rebuilt = to_plan(to_ir(original, _request()))
    assert rebuilt.plan_id == original.plan_id
    assert rebuilt.city == original.city
    assert rebuilt.date == original.date
    assert [(s.start, s.end, s.activity, s.location_id) for s in rebuilt.slots] == [
        (s.start, s.end, s.activity, s.location_id) for s in original.slots
    ]
    assert rebuilt.total_cost_cny == original.total_cost_cny


def test_round_trip_preserves_slot_costs_and_refs():
    rebuilt = to_plan(to_ir(_plan(), _request()))
    assert [s.cost_cny for s in rebuilt.slots] == [300, 200]
    assert rebuilt.slots[0].source_refs == ["styles.json#tang"]
    assert rebuilt.slots[1].notes == ""


def test_round_trip_creates_sequential_dependencies():
    ir = to_ir(_plan(), _request())
    assert len(ir.dependencies) == 1
    assert ir.dependencies[0].before == "a_1"
    assert ir.dependencies[0].after == "a_2"


def test_request_constraints_are_typed_and_traceable():
    ir = to_ir(_plan(), _request())
    graph = ir.constraint_graph()
    assert graph.by_field("city")[0].op == "eq"
    assert graph.by_field("budget_cny")[0].hardness == "hard"
    assert graph.by_field("avoid")[0].op == "excludes_all"


def test_empty_plan_round_trips():
    empty = Plan(plan_id="p0", city="xian", date="2026-10-04")
    rebuilt = to_plan(to_ir(empty))
    assert rebuilt.slots == []
    assert rebuilt.plan_id == "p0"


def test_interval_rejects_zero_and_reverse_durations():
    with pytest.raises(IRValidationError):
        Interval(600, 600)
    with pytest.raises(IRValidationError):
        Interval(700, 600)


def test_ir_rejects_unknown_schema_version():
    raw = {"schema_version": "ir/999", "domain": "travel", "actions": [], "resources": []}
    with pytest.raises(IRValidationError):
        PlanIR.from_dict(raw)


def test_ir_rejects_unknown_resource_reference():
    raw = {
        "schema_version": "ir/1",
        "domain": "travel",
        "actions": [{
            "id": "a1", "kind": "shoot", "interval": {"start_min": 600, "end_min": 660},
            "resource_ids": ["missing"],
        }],
        "resources": [],
    }
    with pytest.raises(IRValidationError):
        PlanIR.from_dict(raw)


def test_constraint_graph_round_trips():
    graph = to_ir(_plan(), _request()).constraint_graph()
    rebuilt = ConstraintGraph.from_dict(graph.to_dict())
    assert rebuilt.to_dict() == graph.to_dict()


def test_ir_json_round_trip_is_idempotent():
    ir = to_ir(_plan(), _request())
    once = PlanIR.from_dict(ir.to_dict())
    twice = PlanIR.from_dict(once.to_dict())
    assert once.to_dict() == twice.to_dict()


def test_round_trip_keeps_the_order_the_plan_cites_its_sources_in():
    """Sorted refs made `to_plan(to_ir(p)) != p` on every offline plan.

    The values matched, so the rule-level dual run stayed green and the
    round-trip contract quietly stopped holding: the plan cites styling first
    and locations after, and rebuilding it re-sorted the list. Evidence order
    is the only surviving record of that order, so the adapter must read it
    back rather than sort.
    """
    plan = _plan()
    plan.source_refs = ["styles.json#tang", "locations.json#city_wall"]
    rebuilt = to_plan(to_ir(plan, _request()))
    assert rebuilt.source_refs == ["styles.json#tang", "locations.json#city_wall"]


def test_round_trip_is_field_identical_not_just_value_identical():
    plan = _plan()
    plan.source_refs = ["styles.json#tang", "locations.json#city_wall"]
    assert to_plan(to_ir(plan, _request())).to_dict() == plan.to_dict()
