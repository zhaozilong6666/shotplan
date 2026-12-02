"""The real provider method returns a proposal dict, not a plan."""

import json

import pytest

from shotplan.agents.openai_compatible import OpenAICompatibleProvider
from shotplan.config import Settings
from shotplan.domain.errors import ProviderError
from shotplan.domain.models import PlanRequest
from shotplan.ir.constraints import ConstraintGraph
from shotplan.ir.travel import constraints_from_request


def _provider():
    return OpenAICompatibleProvider(Settings(
        provider="openai_compatible",
        llm_base_url="https://example.invalid/v1",
        llm_api_key="test-key",
        llm_model="fake-model",
    ))


def test_provider_returns_proposal_payload(monkeypatch):
    provider = _provider()
    monkeypatch.setattr(provider, "_post", lambda body, timeout: {
        "choices": [{"message": {"content": json.dumps({"patches": [], "unresolved": []})}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    })
    request = PlanRequest(city="xian", budget_cny=1500)
    graph = ConstraintGraph(constraints=constraints_from_request(request))
    proposal = provider.propose_constraints(request, graph, "预算加到两千")
    assert proposal["patches"] == []
    assert proposal["_prompt_version"] == "constraint-v1"


def test_provider_rejects_non_json(monkeypatch):
    provider = _provider()
    monkeypatch.setattr(provider, "_post", lambda body, timeout: {
        "choices": [{"message": {"content": "not json"}}],
    })
    with pytest.raises(ProviderError):
        provider.propose_constraints(PlanRequest(), ConstraintGraph(), "改一下")
