"""Domain conflicts must use the same feasibility engine as generation."""

from shotplan.ir.constraints import Constraint, ConstraintGraph
from shotplan.ir.travel_conflicts import find_travel_conflicts


def _graph(**values):
    return ConstraintGraph(constraints=[
        Constraint("city", "city", "eq", values.get("city", "xian")),
        Constraint("hours", "hours", "lte", values.get("hours", 6)),
        Constraint("budget", "budget_cny", "lte", values.get("budget", 1500)),
        Constraint("styles", "styles", "contains_all", values.get("styles", ["tang"])),
    ])


def test_budget_below_domain_minimum_is_a_conflict():
    conflicts = find_travel_conflicts(_graph(budget=100))
    assert any(item.code == "FEASIBILITY_BUDGET_BELOW_MINIMUM" for item in conflicts)


def test_short_session_is_a_conflict():
    conflicts = find_travel_conflicts(_graph(hours=1))
    assert any(item.code == "FEASIBILITY_TIME_BELOW_MINIMUM" for item in conflicts)


def test_a_normal_graph_has_no_domain_conflict():
    conflicts = find_travel_conflicts(_graph())
    assert conflicts == []
