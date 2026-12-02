"""Conflicts must be visible before a plan is generated."""

from shotplan.domain.models import PlanRequest
from shotplan.followup_graph import apply_followup_with_graph
from shotplan.ir.conflicts import find_conflicts
from shotplan.ir.constraints import Constraint, ConstraintGraph


def test_must_and_avoid_overlap_is_a_conflict():
    graph = ConstraintGraph(constraints=[
        Constraint("m", "must_include", "contains_all", ["a"]),
        Constraint("a", "avoid", "excludes_all", ["a"]),
    ])
    assert find_conflicts(graph)[0].code == "MUST_AND_AVOID"


def test_a_normal_followup_has_no_conflicts():
    result = apply_followup_with_graph(
        PlanRequest(city="xian", hours=6, budget_cny=1500, styles=["tang"]),
        "预算加到两千",
    )
    assert result.conflicts == []
