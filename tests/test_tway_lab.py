"""回归：三因子交互不得破坏预检-生成契约。

pairwise 覆盖只保证任意两因子组合；2026-12-24 的 t=3 探针抓到三处两小时
brief（kaifeng/song/2h/400/avoid_free、chengdu/weijin/2h/800/avoid_free、
luoyang/song/2h/800）：预检判可行，生成却是 780/1130/1100 元
BUDGET_EXCEEDED。根因是风格挑选没为最便宜可用场地预留预算、外景兜底会
硬塞买不起的点、`fits()` 用固定 60 分钟而不是短预约的实际拍摄块、室内棚
兜底不计影棚费。
"""

from __future__ import annotations

import itertools

from evals.tway_lab import (
    STRENGTH,
    _factors,
    _request,
    _t_way_cases,
    _t_way_requirements,
    run_lab,
)

from shotplan.agents import MockProvider
from shotplan.domain.constraints import PREMIUM_STYLING
from shotplan.domain.feasibility import check_feasibility
from shotplan.domain.models import PlanRequest
from shotplan.knowledge.tools import get_tools
from shotplan.pipeline import run_plan


def _short_booking_briefs() -> list[PlanRequest]:
    return [
        PlanRequest(
            city="kaifeng",
            date="2026-10-04",
            hours=2,
            budget_cny=400,
            styles=["song"],
            avoid=["gulou_street"],
        ),
        PlanRequest(
            city="chengdu",
            date="2026-10-04",
            hours=2,
            budget_cny=800,
            styles=["weijin"],
            avoid=["jinli"],
        ),
        PlanRequest(
            city="luoyang", date="2026-10-04", hours=2, budget_cny=800, styles=["song"]
        ),
    ]


def test_the_short_booking_regressions_stay_consistent():
    """三处 t=3 抓到的 2 小时 brief 必须保持「预检可行 ⇒ 生成可交付」。"""
    kb = get_tools()
    provider = MockProvider(mode="good")
    for req in _short_booking_briefs():
        assert check_feasibility(req, kb).feasible, req
        result = run_plan(req, provider=provider, max_repairs=0)
        codes = [issue.code for issue in result.validation.issues]
        assert result.status == "ok" and result.validation.hard_pass, codes
        assert result.plan is not None
        assert result.plan.total_cost_cny <= req.budget_cny, codes
        assert result.plan.slots


def test_t_way_coverage_is_complete():
    """生成的 case 必须覆盖每个三因子取值的组合。"""
    factors = _factors(get_tools())
    chosen, requirement_count = _t_way_cases(factors, STRENGTH)
    covered = set()
    for combo in chosen:
        for idx in itertools.combinations(range(len(factors)), STRENGTH):
            covered.add(tuple((i, combo[i]) for i in idx))
    assert covered == _t_way_requirements(factors, STRENGTH)
    assert requirement_count == len(covered) and covered


def test_t_way_lab_has_no_mismatch():
    """已提交的不变量：全部 case 上预检与生成一致。"""
    result = run_lab()
    assert result["mismatches"] == [], result["mismatches"]
    assert result["total"] > 0
    assert result["strength"] == STRENGTH


def test_the_seventh_and_eighth_factors_are_tier_and_deadline():
    """2026-12-30：妆造档位与截止偏好先后进入覆盖数组，都由 preferences 承载。"""
    kb = get_tools()
    factors = _factors(kb)
    assert len(factors) == 8
    assert factors[6] == [None, PREMIUM_STYLING]
    assert factors[7] == [None, "14:00前结束", "上午收工"]
    upgraded = _request(
        kb, ("xian", "tang", 6, 1500, None, None, PREMIUM_STYLING, None)
    )
    assert upgraded.preferences == [PREMIUM_STYLING]
    standard = _request(kb, ("xian", "tang", 6, 1500, None, None, None, None))
    assert standard.preferences == []
    both = _request(
        kb, ("xian", "tang", 6, 1500, None, None, PREMIUM_STYLING, "14:00前结束")
    )
    assert both.preferences == [PREMIUM_STYLING, "14:00前结束"]
    morning = _request(kb, ("xian", "tang", 4, 1500, None, None, None, "上午收工"))
    assert morning.preferences == ["上午收工"]
