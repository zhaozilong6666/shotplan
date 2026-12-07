"""Repairability is a separate claim from robustness, so it gets its own tests.

"Absorbs 5 minutes" and "can be brought back after 30 minutes if you let someone
re-plan" are different promises. The first one is tested in test_fragility; this
file pins the second, including the rule that the repair may never touch the
block that overran (otherwise the schedule "recovers" from a delay it never
absorbed).
"""

from __future__ import annotations

import json

import pytest

from shotplan.agents import MockProvider
from shotplan.domain.models import Plan, PlanRequest
from shotplan.pipeline import run_plan
from shotplan.recovery import (
    DEFAULT_HORIZON,
    format_recovery,
    recovery_headroom,
    replay_recovery,
)

CITIES = ["xian", "hangzhou", "nanjing"]


def _plan(city: str = "xian"):
    request = PlanRequest(city=city, date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])
    result = run_plan(request, provider=MockProvider(mode="good"))
    assert result.status == "ok" and result.validation.hard_pass
    return result.request, result.plan


@pytest.mark.parametrize("city", CITIES)
def test_repairable_is_never_worse_than_frozen(city, tools):
    request, plan = _plan(city)
    report = recovery_headroom(plan, request, tools)
    assert report.points
    for point in report.points:
        assert point.repairable >= point.frozen
        assert point.gain >= 0


@pytest.mark.parametrize("city", CITIES)
def test_every_claimed_recovery_can_be_replayed(city, tools):
    """At the reported maximum a repair exists; one minute later it does not."""
    request, plan = _plan(city)
    report = recovery_headroom(plan, request, tools)
    for point in report.improved:
        assert replay_recovery(plan, request, point, tools) is not None, (city, point.label)
        if point.repairable < DEFAULT_HORIZON:
            assert replay_recovery(plan, request, point, tools, delay=int(point.repairable) + 1) is None, (
                city,
                point.label,
                "claimed maximum is not maximal",
            )


def test_repair_never_shortens_the_block_that_overran(tools):
    """Makeup overran; makeup is not a knob."""
    request, plan = _plan("xian")
    report = recovery_headroom(plan, request, tools)
    makeup = next(p for p in report.points if p.slot_index == 0)
    rebuilt = replay_recovery(plan, request, makeup, tools)
    assert rebuilt is not None
    before = plan.slots[makeup.slot_index].minutes()
    after = rebuilt.slots[makeup.slot_index].minutes()
    assert after == before + int(makeup.repairable)  # it overran, it was not trimmed back


def test_giving_up_content_is_flagged_as_a_scoring_gap(tools):
    """「放弃一段拍摄」是最后一档修复，但它不该被当成免费的胜利。

    分数模型不惩罚少拍一个地点，于是放弃在得分上可能比压缩更划算。报表必须
    明说这是打分器的缺口，否则工具会暗示「少去一个地方」是个好主意。
    """
    request, plan = _plan("xian")
    report = recovery_headroom(plan, request, tools)
    dropped = [p for p in report.points if "放弃" in p.action]
    assert dropped, "drop repair should be reachable within the 120-minute horizon"
    assert any("打分器的已知缺口" in note for note in report.notes)
    for point in dropped:
        assert point.shoot_minutes_lost > 0


def test_repair_cost_is_measured_against_the_delayed_schedule(tools):
    request, plan = _plan("xian")
    report = recovery_headroom(plan, request, tools)
    assert any(point.shoot_minutes_lost > 0 for point in report.points), (
        "the offline plan pays for recovery with shooting minutes; if this is 0 the "
        "cost accounting regressed to measuring against the original plan"
    )
    for point in report.points:
        assert point.shoot_minutes_lost >= 0


def test_broken_baseline_is_not_analysed(tools):
    request = PlanRequest(city="xian", date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])
    result = run_plan(request, provider=MockProvider(mode="naive"))
    report = recovery_headroom(result.plan, result.request, tools)
    assert report.points == []
    assert any("先修好" in note for note in report.notes)


def test_empty_plan_reports_nothing(tools):
    report = recovery_headroom(Plan(city="xian"), PlanRequest(), tools)
    assert report.points == []
    assert report.notes


def test_report_is_json_safe_and_deterministic(tools):
    request, plan = _plan("xian")
    first = recovery_headroom(plan, request, tools).to_dict()
    second = recovery_headroom(plan, request, tools).to_dict()
    assert first == second
    text = json.dumps(first, ensure_ascii=False)
    assert "Infinity" not in text
    assert json.loads(text) == first


def test_formatter_shows_both_numbers(tools):
    request, plan = _plan("xian")
    text = format_recovery(recovery_headroom(plan, request, tools))
    assert "不重排" in text and "允许重排" in text
    assert "可改善环节" in text


def test_upper_bound_is_never_below_the_repair_set(tools):
    """上界允许删掉一切、压到地板，所以它不可能比我们的修复更保守。"""
    request, plan = _plan("xian")
    report = recovery_headroom(plan, request, tools)
    assert report.points
    for point in report.points:
        assert point.bound >= point.repairable - 1e-9, (point.label, point.bound, point.repairable)
        assert point.bound >= 0


def test_upper_bound_is_strictly_looser_somewhere(tools):
    """如果上界处处等于修复结果，那这个上界没有信息量。"""
    request, plan = _plan("xian")
    report = recovery_headroom(plan, request, tools)
    assert any(point.bound > point.repairable for point in report.points)


def test_upper_bound_on_a_broken_plan_is_zero(tools):
    from shotplan.recovery import repair_upper_bound

    broken = Plan(city="xian", slots=[])
    assert repair_upper_bound(broken, PlanRequest(), 0) == 0.0
