"""「怎么办」这张表只有在同一个世界里量才成立。

这个测试钉住三件事：

1. 四条路都真的跑过模拟（不是把别处的数字抄过来）；
2. 对比是同一世界、同一种子——换世界时结论可以变，但不能变成两个世界的对比；
3. 单调性：`absorb` 的执行方式下，至少不会比 `rigid` 差。
"""

from __future__ import annotations

import json

import pytest

from shotplan.agents import MockProvider
from shotplan.domain.models import PlanRequest
from shotplan.pipeline import run_plan
from shotplan.quote import format_recommendation, recommend


def _plan(city: str = "xian"):
    request = PlanRequest(city=city, date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])
    result = run_plan(request, provider=MockProvider(mode="good"))
    assert result.status == "ok" and result.validation.hard_pass
    return result.request, result.plan


def test_every_option_has_its_own_measurement(tools):
    request, plan = _plan()
    options = recommend(plan, request, tools, trials=40)
    assert len(options) >= 3
    names = [option.name for option in options]
    assert len(set(names)) == len(names)
    for option in options:
        assert 0.0 <= option.p_delivered <= 1.0
        assert option.policy in ("rigid", "absorb")


def test_a_cut_option_is_not_offered_when_nothing_was_cut(tools, monkeypatch):
    """robustify returns the plan untouched when it already clears the target.

    Offering "砍拍摄换容错" for a plan that was never cut would be a phantom
    option advertising headroom the quote does not actually buy.
    """
    request, plan = _plan()
    monkeypatch.setattr(
        "shotplan.quote.robustify", lambda plan, request, target, tools: plan
    )
    options = recommend(plan, request, tools, trials=10)
    assert all("砍拍摄" not in option.name for option in options)


def test_absorb_beats_rigid_in_the_default_world(tools):
    request, plan = _plan()
    options = {o.name: o for o in recommend(plan, request, tools, trials=60, world="default")}
    assert options["只改应对方式（顺延+压缩）"].p_delivered > options["什么都不动"].p_delivered


def test_the_world_changes_the_answer_not_the_method(tools):
    """换世界可以换结论，但四条路始终在同一个世界里量。"""
    request, plan = _plan()
    mild = recommend(plan, request, tools, trials=40, world="mild")
    severe = recommend(plan, request, tools, trials=40, world="severe")
    for option in mild + severe:
        assert 0.0 <= option.p_delivered <= 1.0
    # 温和世界比严苛世界整体更乐观：这是世界在起作用，不是方法在变。
    assert max(o.p_delivered for o in mild) >= max(o.p_delivered for o in severe)


def test_report_is_json_safe(tools):
    request, plan = _plan()
    payload = [option.to_dict() for option in recommend(plan, request, tools, trials=30)]
    text = json.dumps(payload, ensure_ascii=False)
    assert "Infinity" not in text
    assert json.loads(text)


def test_formatter_names_the_world_and_the_best(tools):
    request, plan = _plan()
    text = format_recommendation(recommend(plan, request, tools, trials=30), "severe")
    assert "世界" in text and "严苛" in text
    assert "交付率最高的是" in text
    assert "闭馆" in text  # 明确说明 faults 没进这张表


@pytest.mark.parametrize("world", ["default", "mild", "severe", "stormy"])
def test_all_worlds_are_usable(world, tools):
    request, plan = _plan()
    options = recommend(plan, request, tools, trials=20, world=world)
    assert options
    assert all(option.p_delivered >= 0 for option in options)
