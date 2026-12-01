"""P2: a follow-up must be expressible as a typed graph patch."""

from shotplan.domain.models import PlanRequest
from shotplan.followup_graph import apply_followup_with_graph
from shotplan.ir.constraints import ConstraintGraph
from shotplan.ir.patch import ConstraintPatch, apply_patches
from shotplan.ir.travel import constraints_from_request


def _previous(**overrides):
    values = dict(city="xian", date="2026-10-04", hours=6, budget_cny=1500,
                  styles=["tang"], preferences=[])
    values.update(overrides)
    return PlanRequest(**values)


def test_budget_change_is_a_graph_patch_not_a_new_request():
    result = apply_followup_with_graph(_previous(), "预算加到两千")
    assert result.followup.recognized is True
    assert any(patch.field == "budget_cny" and patch.value == 2000 for patch in result.patches)
    assert result.graph.by_field("budget_cny")[0].value == 2000


def test_untouched_constraints_keep_their_provenance():
    previous = _previous()
    graph = apply_followup_with_graph(previous, "换到杭州").graph
    city = graph.by_field("city")[0]
    assert city.provenance.startswith("followup:")
    budget = graph.by_field("budget_cny")[0]
    assert budget.provenance == "user"


def test_guard_produces_no_patch_and_leaves_graph_alone():
    result = apply_followup_with_graph(_previous(), "预算你看着办")
    assert result.followup.recognized is False
    assert result.patches == []
    assert result.graph.by_field("budget_cny")[0].value == 1500


def test_patch_version_increments_and_remove_works():
    graph = ConstraintGraph(constraints=constraints_from_request(_previous()))
    version = graph.version
    patched = apply_patches(graph, [ConstraintPatch("remove", "avoid")])
    assert patched.version == version + 1
    assert patched.by_field("avoid") == []


def test_style_patch_replaces_the_constraint_value():
    result = apply_followup_with_graph(_previous(), "唐制不要了，换宋制")
    assert result.graph.by_field("styles")[0].value == ["song"]
