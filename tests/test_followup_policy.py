"""Policy dispatch: rules must stay free, shadow must never change the answer."""

import json

from shotplan.domain.models import PlanRequest
from shotplan.followup_policy import apply_policy


class CountingProvider:
    def __init__(self, hours=5, confidence=0.95):
        self.calls = 0
        self.hours = hours
        self.confidence = confidence

    def propose(self, request, graph, text, *, deadline=None):
        self.calls += 1
        return {
            "patches": [{"op": "upsert", "field": "hours", "value": self.hours,
                         "confidence": self.confidence}],
            "unresolved": [],
        }


def _base():
    return PlanRequest(city="xian", hours=6, budget_cny=1500, styles=["tang"])


def test_rules_policy_never_calls_the_model():
    provider = CountingProvider()
    outcome = apply_policy(_base(), "四小时", policy="rules", provider=provider)
    assert provider.calls == 0
    assert outcome.used_model is False
    assert outcome.result.followup.request.hours == 4


def test_model_policy_uses_the_provider_even_when_rules_could_answer():
    provider = CountingProvider(hours=5)
    outcome = apply_policy(_base(), "四小时", policy="model", provider=provider)
    assert provider.calls == 1
    assert outcome.used_model is True
    assert outcome.result.followup.request.hours == 5


def test_shadow_answers_with_rules_but_records_the_difference(tmp_path):
    provider = CountingProvider(hours=5)
    log = tmp_path / "shadow.jsonl"
    outcome = apply_policy(_base(), "四小时", policy="shadow", provider=provider,
                           shadow_path=log)
    assert outcome.result.followup.request.hours == 4  # rules' answer, not the model's
    assert outcome.used_model is False
    payload = json.loads(log.read_text(encoding="utf-8").strip())
    assert payload["diff"]["agree"] is False
    assert payload["diff"]["fields"] == ["hours"]


def test_unknown_policy_falls_back_to_rules():
    provider = CountingProvider()
    outcome = apply_policy(_base(), "四小时", policy="nope", provider=provider)
    assert provider.calls == 0
    assert outcome.policy == "rules"
    assert any("未知 policy" in note for note in outcome.notes)


def test_model_policy_falls_back_when_the_proposal_is_rejected():
    provider = CountingProvider(hours=5, confidence=0.2)
    outcome = apply_policy(_base(), "四小时", policy="model", provider=provider)
    assert outcome.result.followup.request.hours == 4
    assert any("退回 rules" in note for note in outcome.notes)


def test_policy_without_a_provider_is_rules():
    outcome = apply_policy(_base(), "四小时", policy="model", provider=None)
    assert outcome.policy == "rules"
    assert any("未配置模型" in note for note in outcome.notes)
