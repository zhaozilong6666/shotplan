"""交付概率是合成量，所以它必须可复现、可分解，而且不能自说自话。

模拟里唯一的不确定性是种子。同一份方案、同一组假设、同一个种子，结果必须逐位一致，
否则「86% 交付」这种数字谁也无法复核。另外三类断言：

1. 四类结果的计数必须刚好等于轮次（不重不漏）；
2. 基线违规 / 空方案要说「没法模拟」，不能硬跑出一个漂亮的百分比；
3. 留白提高交付率、砍拍摄降低交付率——这是 [E44]/[E45] 记下的结论，
   钉在测试里，改动一旦翻案就会红。
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from shotplan.agents import MockProvider
from shotplan.booking import booking_for, pad_gaps
from shotplan.domain.models import Plan, PlanRequest
from shotplan.pipeline import run_plan
from shotplan.robustness import robustify
from shotplan.simulation import DEFAULT_WORLD, format_simulation, simulate

CITIES = ["xian", "hangzhou"]


def _plan(city: str = "xian"):
    request = PlanRequest(city=city, date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])
    result = run_plan(request, provider=MockProvider(mode="good"))
    assert result.status == "ok" and result.validation.hard_pass
    return result.request, result.plan


@pytest.mark.parametrize("city", CITIES)
def test_counts_add_up(city, tools):
    request, plan = _plan(city)
    report = simulate(plan, request, tools, trials=60, seed=3)
    assert report.trials == 60
    assert report.delivered + report.repaired + report.degraded + report.failed == 60
    assert len(report.samples) <= 60


def test_a_reversed_delay_range_does_not_crash(tools):
    """Assumptions is caller-supplied; (60, 30) must normalise, not raise."""
    request, plan = _plan()
    report = simulate(
        plan,
        request,
        tools,
        trials=40,
        seed=3,
        assumptions=replace(DEFAULT_WORLD, delay_minutes=(60, 30)),
    )
    assert report.trials == 40
    assert report.delivered + report.repaired + report.degraded + report.failed == 40


def test_seed_makes_it_reproducible(tools):
    request, plan = _plan()
    first = simulate(plan, request, tools, trials=40, seed=5).to_dict()
    second = simulate(plan, request, tools, trials=40, seed=5).to_dict()
    assert first == second
    other = simulate(plan, request, tools, trials=40, seed=6).to_dict()
    assert other != first


def test_report_is_json_safe(tools):
    request, plan = _plan()
    text = json.dumps(simulate(plan, request, tools, trials=30, seed=1).to_dict(), ensure_ascii=False)
    assert "Infinity" not in text
    assert json.loads(text)


def test_broken_baseline_is_not_simulated(tools):
    request = PlanRequest(city="xian", date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])
    result = run_plan(request, provider=MockProvider(mode="naive"))
    report = simulate(result.plan, result.request, tools, trials=20)
    assert report.trials == 0
    assert any("先修好" in note for note in report.notes)


def test_empty_plan_is_not_simulated(tools):
    report = simulate(Plan(city="xian"), PlanRequest(), tools, trials=20)
    assert report.trials == 0
    assert report.notes


def test_padding_beats_cutting_on_delivery(tools):
    """E44/E45：同样的 δ，买法不同，交付率差 19 个百分点。

    这条钉住的是本章最重要的一次自我推翻：δ* 不能单独当优化目标。
    如果哪天改实现让它翻案，这个测试会先红。
    """
    request, plan = _plan("xian")
    base = simulate(plan, request, tools, trials=120, seed=11).p_delivered

    cut = robustify(plan, request, 5, tools)
    assert cut is not None
    cut_p = simulate(cut, request, tools, trials=120, seed=11).p_delivered

    quote = booking_for(plan, request, 5)
    padded = pad_gaps(plan, 5)
    assert padded is not None
    padded_request = PlanRequest(**{**request.__dict__, "hours": quote.required_hours})
    pad_p = simulate(padded, padded_request, tools, trials=120, seed=11).p_delivered

    assert pad_p > base, (pad_p, base)
    assert cut_p < base, (cut_p, base)
    assert pad_p - cut_p > 0.10


def test_formatter_states_the_caveat(tools):
    request, plan = _plan()
    text = format_simulation(simulate(plan, request, tools, trials=20, seed=2))
    assert "假设世界" in text
    assert "不是真实估计" in text
