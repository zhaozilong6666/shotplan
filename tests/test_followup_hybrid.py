"""Hybrid policy must not call the provider when the fast path already works."""

from shotplan.domain.models import PlanRequest
from shotplan.followup_hybrid import apply_followup_hybrid


class CountingProvider:
    def __init__(self):
        self.calls = 0

    def propose(self, request, graph, text, *, deadline=None):
        self.calls += 1
        return {"patches": [{"op": "upsert", "field": "preferences",
                             "value": ["19:00前结束"], "confidence": 0.95}], "unresolved": []}


def _base():
    return PlanRequest(city="xian", hours=6, budget_cny=1500, styles=["tang"])


def test_recognised_fast_path_does_not_call_provider():
    provider = CountingProvider()
    result = apply_followup_hybrid(_base(), "预算加到两千", provider)
    assert result.used_model is False
    assert provider.calls == 0


def test_unrecognised_fast_path_falls_back_to_model():
    provider = CountingProvider()
    result = apply_followup_hybrid(_base(), "时间点还没敲定", provider)
    assert result.used_model is True
    assert provider.calls == 1
    assert result.followup.recognized is True
    assert "19:00前结束" in result.followup.request.preferences  # from CountingProvider


def test_delta_arithmetic_is_reported_with_the_old_value():
    class DeltaProvider:
        def propose(self, request, graph, text, *, deadline=None):
            return {"patches": [{"op": "delta", "field": "budget_cny", "delta": -300,
                                 "confidence": 0.95}], "unresolved": []}

    result = apply_followup_hybrid(_base(), "预算动一档", DeltaProvider())
    assert result.used_model is True
    assert result.followup.request.budget_cny == 1200


def test_uncertain_fast_path_hands_over_to_the_model():
    """A recognised-but-ambiguous answer must not be final."""
    provider = CountingProvider()
    result = apply_followup_hybrid(_base(), "五小时加一千五", provider)
    assert result.used_model is True
    assert provider.calls == 1


def test_confident_fast_path_still_costs_nothing():
    provider = CountingProvider()
    result = apply_followup_hybrid(_base(), "四小时", provider)
    assert result.used_model is False
    assert provider.calls == 0
