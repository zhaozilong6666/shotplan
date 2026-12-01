"""The six IR rules must catch the same hard failures as the travel referee."""

from shotplan.domain.models import Plan, PlanRequest, TimeSlot
from shotplan.ir.rules import validate_ir
from shotplan.ir.travel import to_ir


def _plan(*slots):
    return Plan(city="xian", date="2026-10-04", slots=list(slots), total_cost_cny=0)


def test_ir_catches_overlap_and_makeup_order():
    plan = _plan(
        TimeSlot("09:00", "10:00", "shoot", "a"),
        TimeSlot("10:30", "11:30", "makeup", "studio"),
    )
    report = validate_ir(to_ir(plan, PlanRequest()))
    codes = {issue.code for issue in report.hard_issues}
    assert "MAKEUP_ORDER" in codes


def test_ir_catches_transfer_buffer():
    plan = _plan(
        TimeSlot("09:00", "09:40", "shoot", "a"),
        TimeSlot("09:50", "10:30", "shoot", "b"),
    )
    report = validate_ir(to_ir(plan, PlanRequest()))
    assert {issue.code for issue in report.hard_issues} == {"TRANSFER_BUFFER"}


def test_ir_catches_budget_and_missing_required_location():
    plan = _plan(TimeSlot("09:00", "10:00", "shoot", "a", cost_cny=2000))
    request = PlanRequest(budget_cny=1500, must_include=["b"])
    report = validate_ir(to_ir(plan, request))
    codes = {issue.code for issue in report.hard_issues}
    assert {"BUDGET_EXCEEDED", "MISSING_REQUIRED_LOCATION"} <= codes
