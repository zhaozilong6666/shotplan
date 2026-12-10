"""Honesty contracts the follow-up chain must keep.

Each test here pins a defect found by review: a silent no-op reported as
success, a dead branch, missing evidence, or mislabelled provenance.
"""

from shotplan.domain.models import PlanRequest
from shotplan.followup_graph import apply_turn, replay_graph
from shotplan.followup_policy import apply_policy


class CountingProvider:
    def __init__(self, hours=5, budget_cny=2000):
        self.calls = 0
        self.hours = hours
        self.budget_cny = budget_cny

    def propose(self, request, graph, text, *, deadline=None):
        self.calls += 1
        return {
            "patches": [
                {"op": "upsert", "field": "hours", "value": self.hours},
                {"op": "upsert", "field": "budget_cny", "value": self.budget_cny},
            ],
            "unresolved": [],
        }


class RemoveProvider:
    """Proposes removing a soft field, the way a model would for "不用去了"."""

    def propose(self, request, graph, text, *, deadline=None):
        return {"patches": [{"op": "remove", "field": "must_include"}], "unresolved": []}


def _base():
    return PlanRequest(city="xian", date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])


def test_model_remove_of_a_soft_field_is_not_silently_undone():
    base = PlanRequest(city="xian", hours=6, budget_cny=1500, styles=["tang"],
                       must_include=["daxingsha"])
    outcome = apply_policy(base, "不用去大雁塔了", policy="model", provider=RemoveProvider())
    assert outcome.result.followup.recognized is True
    # The removal must reach the materialised request; falling back to the old
    # value while reporting success is the silent lie this pins.
    assert outcome.result.followup.request.must_include == []
    assert outcome.result.request is not None
    assert outcome.result.request.must_include == []


def test_hybrid_ambiguity_reports_the_ambiguity_not_a_refusal():
    outcome = apply_policy(_base(), "五小时加一千五", policy="hybrid", provider=CountingProvider())
    assert outcome.used_model is True
    # The fast path classified this as ambiguous; the user must hear that,
    # not "the old rules did not understand the sentence at all".
    assert outcome.result.followup.message.startswith("旧规则识别到歧义")


def test_shadow_without_a_path_says_so_instead_of_silently_skipping():
    outcome = apply_policy(_base(), "四小时", policy="shadow", provider=CountingProvider())
    assert any("未配置 shadow_path" in note for note in outcome.notes)


def test_unknown_policy_is_reported_not_silently_swallowed():
    outcome = apply_policy(_base(), "四小时", policy="MODEL", provider=CountingProvider())
    assert outcome.policy == "rules"
    assert any("未知 policy" in note for note in outcome.notes)


def test_model_provenance_survives_the_policy_layer():
    outcome = apply_policy(_base(), "四小时", policy="model", provider=CountingProvider())
    hours = [c for c in outcome.result.graph.constraints if c.field == "hours"]
    assert hours and hours[0].provenance.startswith("model")


def test_unrecognised_turn_still_gets_conflicts_checked():
    from shotplan.followup_graph import apply_followup_with_graph
    from shotplan.ir.constraints import ConstraintGraph
    from shotplan.ir.travel import constraints_from_request

    graph = ConstraintGraph(constraints=constraints_from_request(_base()))
    result = apply_turn(graph, _base(), "预算你看着办")
    assert result.followup.recognized is False
    assert result.conflicts == []  # computed, not silently dropped
    direct = apply_followup_with_graph(_base(), "预算你看着办")
    assert direct.conflicts == []


def test_replay_keeps_a_record_of_the_turns_that_did_not_take_effect():
    final = replay_graph(_base(), ["预算你看着办"])
    assert final.notes
    assert "第 1 轮" in final.notes[0]
