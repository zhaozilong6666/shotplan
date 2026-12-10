"""The model may propose patches; only the compiler mutates the graph."""

from shotplan.domain.models import PlanRequest
from shotplan.ir.compiler import compile_and_apply, compile_proposal
from shotplan.ir.constraints import Constraint, ConstraintGraph
from shotplan.ir.travel import constraints_from_request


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


def test_hard_change_needs_a_higher_confidence_than_soft_patch():
    """A 0.85 hallucinated city rewrite must not pass: hard fields need 0.9."""
    result = compile_proposal(
        {"patches": [{"op": "upsert", "field": "city", "value": "harbin", "confidence": 0.85}]},
        _graph(),
    )
    assert result.accepted == [] and result.unresolved
    graph, result = compile_and_apply(
        {"patches": [{"op": "upsert", "field": "preferences", "value": ["golden hour"], "confidence": 0.85}]},
        _graph(),
    )
    assert result.accepted and not result.unresolved


def test_implausible_hard_values_are_rejected():
    """Out-of-range model output must not overwrite the brief."""
    for field_name, value in (("hours", 99), ("budget_cny", -5), ("party_size", 0)):
        result = compile_proposal(
            {"patches": [{"op": "upsert", "field": field_name, "value": value, "confidence": 1.0}]},
            _graph(),
        )
        assert result.accepted == [], field_name
        assert any("implausible" in reason for reason in result.rejected), field_name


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


def _graph_with_budget(amount):
    return ConstraintGraph(constraints=constraints_from_request(PlanRequest(budget_cny=amount)))


def test_delta_is_arithmetic_in_the_compiler_not_the_model():
    graph = _graph_with_budget(1500)
    updated, result = compile_and_apply(
        {"patches": [{"op": "delta", "field": "budget_cny", "delta": -300,
                      "provenance": "user:省下三百块", "confidence": 0.9}]},
        graph,
    )
    assert result.rejected == []
    assert result.accepted[0].op == "upsert"
    assert updated.by_field("budget_cny")[0].value == 1200


def test_delta_that_would_go_negative_is_rejected():
    graph = _graph_with_budget(200)
    _updated, result = compile_and_apply(
        {"patches": [{"op": "delta", "field": "budget_cny", "delta": -300}]},
        graph,
    )
    assert result.rejected and result.accepted == []


def test_delta_on_styles_is_rejected():
    _updated, result = compile_and_apply(
        {"patches": [{"op": "delta", "field": "styles", "delta": 1}]},
        ConstraintGraph(),
    )
    assert any("不支持增量" in reason for reason in result.rejected)


def test_delta_without_baseline_becomes_a_question():
    _updated, result = compile_and_apply(
        {"patches": [{"op": "delta", "field": "budget_cny", "delta": -300}]},
        ConstraintGraph(),
    )
    assert result.unresolved and result.accepted == []


def test_hours_delta_respects_the_ceiling():
    graph = ConstraintGraph(constraints=constraints_from_request(PlanRequest(hours=11)))
    _updated, result = compile_and_apply(
        {"patches": [{"op": "delta", "field": "hours", "delta": 2}]},
        graph,
    )
    assert any("超出" in reason for reason in result.rejected)


# --- hostile model output: the compiler is the boundary, so it must not crash ---


def test_non_string_field_is_rejected_not_crashed():
    """A dict or list field is unhashable; `in FIELDS` would raise TypeError."""
    for bad_field in ({"a": 1}, ["a"], 3):
        result = compile_proposal(
            {"patches": [{"op": "upsert", "field": bad_field, "value": 1}]},
            _graph(),
        )
        assert result.rejected and result.accepted == []


def test_non_finite_confidence_is_rejected():
    """NaN compares False against every threshold, so it used to sail past."""
    for bad_confidence in (float("nan"), float("inf"), "nan"):
        result = compile_proposal(
            {"patches": [{"op": "upsert", "field": "preferences", "value": ["x"],
                          "confidence": bad_confidence}]},
            _graph(),
        )
        assert result.rejected and result.accepted == []
        assert any("finite" in reason for reason in result.rejected)


def test_non_finite_delta_is_rejected_not_crashed():
    """NaN delta used to reach int(round(nan)) and raise ValueError."""
    graph = _graph_with_budget(1500)
    for bad_delta in (float("nan"), float("inf"), "nan"):
        result = compile_proposal(
            {"patches": [{"op": "delta", "field": "budget_cny", "delta": bad_delta}]},
            graph,
        )
        assert result.rejected and result.accepted == []
    hours_graph = ConstraintGraph(constraints=constraints_from_request(PlanRequest(hours=5)))
    result = compile_proposal(
        {"patches": [{"op": "delta", "field": "hours", "delta": float("nan")}]},
        hours_graph,
    )
    assert result.rejected and result.accepted == []


def test_list_field_with_non_string_elements_is_rejected():
    """Dicts inside must_include materialise into a PlanRequest the planner
    then crashes on or silently drops."""
    for field_name in ("must_include", "styles", "avoid", "preferences"):
        result = compile_proposal(
            {"patches": [{"op": "upsert", "field": field_name,
                          "value": [{"id": "city_wall"}]}]},
            _graph(),
        )
        assert result.rejected and result.accepted == [], field_name


def test_empty_city_and_malformed_date_are_rejected():
    """Type checks pass for "" and "banana"; both turn one patch into a
    whole-turn refusal downstream."""
    result = compile_proposal(
        {"patches": [{"op": "upsert", "field": "city", "value": "   "}]},
        _graph(),
    )
    assert any("non-empty" in reason for reason in result.rejected)
    result = compile_proposal(
        {"patches": [{"op": "upsert", "field": "date", "value": "2026-10-4"}]},
        _graph(),
    )
    assert any("YYYY-MM-DD" in reason for reason in result.rejected)
    result = compile_proposal(
        {"patches": [{"op": "upsert", "field": "date", "value": "banana"}]},
        _graph(),
    )
    assert result.rejected


def test_repeated_unresolved_questions_are_deduplicated():
    """A model repeating one question fifty times must not create fifty."""
    result = compile_proposal({"patches": [], "unresolved": ["预算?" ] * 50}, _graph())
    assert result.unresolved == ["预算?"]
