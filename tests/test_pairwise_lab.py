"""回归：两两因子交互不得破坏预检-生成契约。

单变量变质测试与 preflight_gen_lab 的派生选项都没覆盖「同时改两个因子」。
2026-12-21 的 pairwise 探针抓到 kaifeng/song/6h/400：预检判可行（下界 350），
生成却是 467 元 BUDGET_EXCEEDED，且 max_repairs 0/1/2 都兜不住。根因是
`MockProvider._choose_points` 在 location_budget=0 时把含收费点的组合放行。
"""

from __future__ import annotations

from evals.pairwise_lab import _factors, _pairwise_cases, run_lab

from shotplan.agents import MockProvider
from shotplan.domain.feasibility import check_feasibility
from shotplan.domain.models import PlanRequest
from shotplan.knowledge.tools import get_tools
from shotplan.pipeline import run_plan


def _zero_budget_brief() -> PlanRequest:
    return PlanRequest(
        city="kaifeng", date="2026-10-04", hours=6, budget_cny=400, styles=["song"]
    )


def test_zero_location_budget_uses_a_free_single_point():
    """song 350 + transfer 50 leaves 0 for locations; a free spot still fits 400.

    Before the fix the planner forced two paid scenes (38 + 29) into a 0-CNY
    location budget and produced 467, so a brief preflight called feasible came
    back BUDGET_EXCEEDED — the same broken promise ADR 0024 fixed for `avoid`.
    """
    req = _zero_budget_brief()
    kb = get_tools()
    assert check_feasibility(req, kb).feasible

    result = run_plan(req, provider=MockProvider(mode="good"), max_repairs=0)
    assert result.status == "ok"
    assert result.validation.hard_pass, [i.code for i in result.validation.issues]
    assert result.plan.total_cost_cny <= req.budget_cny
    assert result.plan.slots


def test_pairwise_coverage_is_complete():
    """Every value pair of every factor pair is covered by a generated case."""
    kb = get_tools()
    factors = _factors(kb)
    chosen, pair_requirements = _pairwise_cases(factors)
    covered = set()
    for combo in chosen:
        for i in range(len(factors)):
            for j in range(i + 1, len(factors)):
                covered.add((i, combo[i], j, combo[j]))
    assert covered == {
        (i, vi, j, vj)
        for i in range(len(factors))
        for j in range(i + 1, len(factors))
        for vi in factors[i]
        for vj in factors[j]
    }
    assert pair_requirements == len(covered) and len(covered) > 0


def test_pairwise_lab_has_no_mismatch():
    """The committed invariant: preflight and generation agree on all cases."""
    result = run_lab()
    assert result["mismatches"] == [], result["mismatches"]
    assert result["total"] > 0
