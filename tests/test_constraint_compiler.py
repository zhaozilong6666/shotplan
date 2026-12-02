"""The model may propose patches; only the compiler mutates the graph."""

from shotplan.ir.compiler import compile_and_apply, compile_proposal
from shotplan.ir.constraints import Constraint, ConstraintGraph


def _graph():
    return ConstraintGraph(constraints=[
        Constraint("c_budget", "budget_cny", "lte", 1500, hardness="hard"),
        Constraint("c_city", "city", "eq", "xian", hardness="hard"),
    ])


def test_a_valid_proposal_is_accepted_and_applied():
    graph, result = compile_and_apply(
        {"patches": [{"op": "upsert", "field": "budget_cny", "value": 1800, "provenance": "user:预算"}]},
        _graph(),
    )
    assert result.rejected == []
    assert graph.by_field("budget_cny")[0].value == 1800


def test_unknown_field_is_rejected_without_mutating():
    graph, result = compile_and_apply(
        {"patches": [{"op": "upsert", "field": "secret", "value": 1}]},
        _graph(),
    )
    assert result.rejected
    assert graph.by_field("budget_cny")[0].value == 1500


def test_low_confidence_hard_change_becomes_a_question():
    result = compile_proposal(
        {"patches": [{"op": "upsert", "field": "city", "value": "hangzhou", "confidence": 0.4}]},
        _graph(),
    )
    assert result.accepted == []
    assert result.unresolved


def test_removing_a_hard_constraint_is_rejected():
    result = compile_proposal(
        {"patches": [{"op": "remove", "field": "budget_cny"}]},
        _graph(),
    )
    assert result.rejected


def test_bad_value_type_is_rejected():
    result = compile_proposal(
        {"patches": [{"op": "upsert", "field": "budget_cny", "value": "两千"}]},
        _graph(),
    )
    assert result.rejected


def test_city_spelling_is_canonicalised_before_apply():
    graph, result = compile_and_apply(
        {"patches": [{"op": "upsert", "field": "city", "value": "Xi'an"}]},
        ConstraintGraph(),
    )
    assert result.rejected == []
    assert graph.by_field("city")[0].value == "xian"
