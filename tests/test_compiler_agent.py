"""Provider -> proposal -> compiler -> graph must be a safe path."""

from shotplan.domain.models import PlanRequest
from shotplan.ir.agent import RuleProposalProvider, apply_compiled_turn
from shotplan.ir.constraints import ConstraintGraph
from shotplan.ir.travel import constraints_from_request


def _base():
    return PlanRequest(city="xian", date="2026-10-04", hours=6, budget_cny=1500,
                       styles=["tang"], preferences=[])


def test_rule_provider_compiles_a_budget_change():
    request = _base()
    graph = ConstraintGraph(constraints=constraints_from_request(request))
    result = apply_compiled_turn(RuleProposalProvider(), graph, request, "预算加到两千")
    assert result.recognized is True
    assert result.request.budget_cny == 2000


def test_invalid_proposal_is_not_applied():
    class Bad:
        def propose(self, request, graph, text, *, deadline=None):
            return {"patches": [{"op": "upsert", "field": "budget_cny", "value": "很多"}]}

    request = _base()
    graph = ConstraintGraph(constraints=constraints_from_request(request))
    result = apply_compiled_turn(Bad(), graph, request, "预算很多")
    assert result.recognized is False
    assert result.request.budget_cny == 1500
    assert result.compiled.rejected


def test_low_confidence_proposal_becomes_unresolved():
    class Unsure:
        def propose(self, request, graph, text, *, deadline=None):
            return {"patches": [{"op": "upsert", "field": "budget_cny", "value": 2000,
                                 "confidence": 0.2}]}

    request = _base()
    graph = ConstraintGraph(constraints=constraints_from_request(request))
    result = apply_compiled_turn(Unsure(), graph, request, "预算两千吧")
    assert result.recognized is False
    assert result.compiled.unresolved
