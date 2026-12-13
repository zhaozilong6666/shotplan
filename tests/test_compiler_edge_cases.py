"""Edge cases of the proposal compiler that the main suite does not reach.

The happy path and the common rejections live in test_constraint_compiler.py.
This file covers the defensive branches: bad delta shapes, non-numeric or
non-finite confidence on both the delta and upsert paths, a remove on a hard
constraint, proposals that are not shaped like proposals, and the
plausibility guard called directly with hostile types.
"""

from shotplan.ir.compiler import _plausible_value, compile_proposal
from shotplan.ir.constraints import Constraint, ConstraintGraph


def _graph(*extra):
    constraints = [
        Constraint("c_budget", "budget_cny", "lte", 1500, hardness="hard"),
        Constraint("c_city", "city", "eq", "xian", hardness="hard"),
    ]
    constraints.extend(extra)
    return ConstraintGraph(constraints=constraints)


# --- delta path rejections ---


def test_delta_without_delta_key_is_rejected():
    result = compile_proposal({"patches": [{"op": "delta", "field": "budget_cny"}]}, _graph())
    assert result.accepted == []
    assert any("delta is missing" in reason for reason in result.rejected)


def test_delta_that_is_not_a_number_is_rejected():
    result = compile_proposal(
        {"patches": [{"op": "delta", "field": "budget_cny", "delta": "三百"}]}, _graph()
    )
    assert result.accepted == []
    assert any("delta is not a number" in reason for reason in result.rejected)


def test_zero_or_huge_delta_is_rejected_as_implausible():
    """A zero delta is a no-op a model emits by accident; 10^4 is a unit slip."""
    for delta in (0, 10001, -10001):
        result = compile_proposal(
            {"patches": [{"op": "delta", "field": "budget_cny", "delta": delta}]}, _graph()
        )
        assert result.accepted == []
        assert any("implausible delta" in reason for reason in result.rejected), delta


def test_delta_against_a_non_numeric_baseline_is_rejected():
    graph = ConstraintGraph(constraints=[
        Constraint("c_budget", "budget_cny", "lte", None, hardness="hard"),
    ])
    result = compile_proposal(
        {"patches": [{"op": "delta", "field": "budget_cny", "delta": 100}]}, graph
    )
    assert result.accepted == []
    assert any("基线值不是数字" in reason for reason in result.rejected)


def test_hours_delta_is_rounded_to_two_decimals():
    """0.25 is exactly representable, so the assertion does not depend on
    binary rounding luck: the delta path returns a float, not an int."""
    graph = _graph(Constraint("c_hours", "hours", "gte", 3, hardness="hard"))
    result = compile_proposal(
        {"patches": [{"op": "delta", "field": "hours", "delta": 2.25}]}, graph
    )
    assert len(result.accepted) == 1
    assert result.accepted[0].value == 5.25
    assert isinstance(result.accepted[0].value, float)


def test_party_delta_below_one_is_rejected():
    graph = _graph(Constraint("c_party", "party_size", "gte", 2, hardness="hard"))
    result = compile_proposal(
        {"patches": [{"op": "delta", "field": "party_size", "delta": -2}]}, graph
    )
    assert result.accepted == []
    assert any("人数增量小于 1" in reason for reason in result.rejected)


def test_party_delta_of_one_is_accepted():
    graph = _graph(Constraint("c_party", "party_size", "gte", 2, hardness="hard"))
    result = compile_proposal(
        {"patches": [{"op": "delta", "field": "party_size", "delta": 1}]}, graph
    )
    assert len(result.accepted) == 1
    assert result.accepted[0].value == 3


# --- confidence handling ---


def test_delta_confidence_that_is_not_a_number_falls_back_to_zero():
    """A string confidence must not crash; it degrades to the low bar and so
    becomes a question on a hard field instead of a silent accept."""
    result = compile_proposal(
        {"patches": [{"op": "delta", "field": "budget_cny", "delta": 100, "confidence": "high"}]},
        _graph(),
    )
    assert result.accepted == []
    assert any("置信度" in text for text in result.unresolved)


def test_delta_confidence_must_be_finite():
    result = compile_proposal(
        {"patches": [{"op": "delta", "field": "budget_cny", "delta": 100, "confidence": float("nan")}]},
        _graph(),
    )
    assert result.accepted == []
    assert any("confidence is not finite" in reason for reason in result.rejected)


def test_upsert_confidence_that_is_not_a_number_is_rejected():
    result = compile_proposal(
        {"patches": [{"op": "upsert", "field": "preferences", "value": ["golden"], "confidence": "high"}]},
        _graph(),
    )
    assert result.accepted == []
    assert any("confidence is not a number" in reason for reason in result.rejected)


# --- proposal shape ---


def test_a_null_list_field_is_a_valid_upsert():
    """None clears must_include/avoid/preferences/styles; for other fields it
    fails the type check above."""
    result = compile_proposal(
        {"patches": [{"op": "upsert", "field": "must_include", "value": None}]}, _graph()
    )
    assert len(result.accepted) == 1
    assert result.accepted[0].value is None


def test_a_proposal_that_is_not_a_dict_is_rejected():
    result = compile_proposal([1, 2, 3], _graph())
    assert result.accepted == []
    assert any("proposal must contain a patches list" in reason for reason in result.rejected)


def test_patches_that_is_not_a_list_is_rejected():
    result = compile_proposal({"patches": "upsert budget_cny 1800"}, _graph())
    assert result.accepted == []
    assert any("proposal must contain a patches list" in reason for reason in result.rejected)


def test_a_patch_that_is_not_an_object_is_rejected():
    result = compile_proposal({"patches": [42]}, _graph())
    assert result.accepted == []
    assert any("not an object" in reason for reason in result.rejected)


def test_an_unknown_op_is_rejected():
    result = compile_proposal(
        {"patches": [{"op": "explode", "field": "city", "value": "xian"}]}, _graph()
    )
    assert result.accepted == []
    assert any("unknown op" in reason for reason in result.rejected)


def test_removing_a_hard_constraint_is_rejected():
    # The value has to type-check first; a bare remove carries none, so the
    # patch names the value it would delete.
    result = compile_proposal(
        {"patches": [{"op": "remove", "field": "city", "value": "xian"}]}, _graph()
    )
    assert result.accepted == []
    assert any("不允许删除硬约束" in reason for reason in result.rejected)


# --- plausibility guard, called directly with hostile types ---


def test_plausible_value_rejects_unfloatable_hours():
    assert _plausible_value("hours", "abc") is False


def test_plausible_value_rejects_unfloatable_budget():
    assert _plausible_value("budget_cny", None) is False


def test_plausible_value_rejects_unfloatable_party_size():
    assert _plausible_value("party_size", object()) is False
