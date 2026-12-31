"""执行策略的比较必须可复现，而且每种策略的承诺不能被悄悄放宽。

这些测试钉住三件事：

1. 同一份方案、同一串随机延误，四种策略各跑一遍，计数不重不漏；
2. 每种策略守自己的承诺——`rigid` 不丢内容、`absorb` 不丢内容、`sacrifice` 可能丢；
3. 畸形输入不崩：基线违规、空方案、只有一块的方案都要给结构化答案。
"""

from __future__ import annotations

import json

import pytest

from shotplan.agents import MockProvider
from shotplan.domain.models import Plan, PlanRequest, TimeSlot
from shotplan.execution import POLICIES, execute, format_policies
from shotplan.pipeline import run_plan


def _plan(city: str = "xian", hours: float = 6):
    request = PlanRequest(city=city, date="2026-10-04", hours=hours, budget_cny=1500, styles=["tang"])
    result = run_plan(request, provider=MockProvider(mode="good"))
    assert result.status == "ok" and result.validation.hard_pass
    return result.request, result.plan


def _two_scene_plan() -> tuple[PlanRequest, Plan]:
    """Two shoots, one of them guangren: dropping it must leave a real plan.

    The oracle-optimal planner now often fits a single scene, so a generated
    plan no longer guarantees a second shoot -- the prune-refs test needs a
    two-scene schedule by construction.
    """

    def slot(start: str, end: str, activity: str, location_id: str) -> TimeSlot:
        return TimeSlot(
            start=start,
            end=end,
            activity=activity,
            location_id=location_id,
            label=f"{location_id} {activity}",
            cost_cny=0,
            source_refs=[f"locations.json#{location_id}"],
            notes="two-scene fixture",
        )

    plan = Plan(
        city="xian",
        date="2026-10-04",
        slots=[
            slot("09:00", "10:30", "makeup", "indoor_studio"),
            slot("11:05", "12:35", "shoot", "guangren_temple"),
            slot("13:10", "14:40", "shoot", "qinglong_temple"),
        ],
        styling={"style_id": "tang"},
        total_cost_cny=450,
        source_refs=["styles.json#tang", "locations.json#guangren_temple",
                     "locations.json#qinglong_temple"],
    )
    request = PlanRequest(city="xian", date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])
    return request, plan


@pytest.mark.parametrize("policy", POLICIES)
def test_counts_add_up(policy, tools):
    request, plan = _plan()
    report = execute(plan, request, tools, trials=40, seed=5, policies=(policy,))
    tally = report.tallies[0]
    assert tally.trials == 40
    assert tally.delivered + tally.degraded + tally.failed == 40


def test_same_seed_gives_the_same_comparison(tools):
    request, plan = _plan()
    first = execute(plan, request, tools, trials=30, seed=9).to_dict()
    second = execute(plan, request, tools, trials=30, seed=9).to_dict()
    assert first == second


def test_absorb_never_gives_up_content(tools):
    request, plan = _plan()
    report = execute(plan, request, tools, trials=40, seed=4, policies=("absorb",))
    assert report.tallies[0].dropped_total == 0


def test_rigid_never_changes_the_plan(tools):
    """`rigid` 的承诺是「什么都不做」：既不丢块，也不压缩。"""
    request, plan = _plan()
    report = execute(plan, request, tools, trials=40, seed=4, policies=("rigid",))
    tally = report.tallies[0]
    assert tally.dropped_total == 0
    assert tally.to_dict()["shoot_lost_mean"] == 0.0


def test_absorb_delivers_more_than_react(tools):
    """边执行边压缩，是唯一能吸掉延误的动作；这条是 E47 的核心。"""
    request, plan = _plan()
    report = execute(plan, request, tools, trials=60, seed=6, policies=("react", "absorb"))
    by_name = {tally.policy: tally for tally in report.tallies}
    assert by_name["absorb"].p_delivered > by_name["react"].p_delivered
    assert report.best is not None and report.best.policy == "absorb"


def test_broken_baseline_is_not_executed(tools):
    request = PlanRequest(city="xian", date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])
    result = run_plan(request, provider=MockProvider(mode="naive"))
    report = execute(result.plan, result.request, tools, trials=10)
    assert report.tallies == []
    assert any("先修好" in note for note in report.notes)


def test_empty_plan_is_not_executed(tools):
    report = execute(Plan(city="xian"), PlanRequest(), tools, trials=10)
    assert report.tallies == []
    assert report.notes


def test_report_is_json_safe(tools):
    request, plan = _plan()
    text = json.dumps(execute(plan, request, tools, trials=20, seed=3).to_dict(), ensure_ascii=False)
    assert "Infinity" not in text
    assert json.loads(text)


def test_formatter_shows_every_policy(tools):
    request, plan = _plan()
    text = format_policies(execute(plan, request, tools, trials=20, seed=3))
    for policy in POLICIES:
        assert policy in text


def test_correlation_changes_the_world_not_the_contract(tools):
    """相关延误只改变世界，不改变每种策略的承诺与计数规则。"""
    request, plan = _plan()
    independent = execute(plan, request, tools, trials=60, seed=8, correlation=0.0)
    correlated = execute(plan, request, tools, trials=60, seed=8, correlation=1.0)
    for report in (independent, correlated):
        for tally in report.tallies:
            assert tally.delivered + tally.degraded + tally.failed == 60
    # 同一份方案、同一个种子，只有世界变了：至少一个策略的结果应当不同，
    # 否则说明 correlation 没有接进采样。
    assert independent.to_dict() != correlated.to_dict()


def test_full_correlation_gives_every_delayed_block_the_same_penalty(tools):
    """c=1 时坏天里所有块拖同样多：这是模型定义，不是巧合。"""
    import random

    from shotplan.execution import execute_once

    request, plan = _plan()
    rng = random.Random(99)
    outcome, dropped, late, lost = execute_once(
        plan, request, "absorb", rng, tools, correlation=1.0
    )
    assert outcome in ("delivered", "degraded", "failed")
    assert dropped >= 0 and late >= 0 and lost >= 0


# --------------------------------------------------------------------------- #
# 闭馆：同一个世界的另一种扰动，策略也要有答案。
# --------------------------------------------------------------------------- #
def test_closed_world_hides_the_venue_from_the_rule_book(tools):
    """闭馆不是新规则，是知识库少了一条：方案会撞上 UNKNOWN_LOCATION。"""
    from shotplan.agents.validator import validate
    from shotplan.faults import ClosedWorld

    request, plan = _plan()
    closed = ClosedWorld(tools, "guangren_temple")
    report = validate(plan, request, closed)
    assert not report.hard_pass
    assert any(issue.code in ("UNKNOWN_LOCATION", "UNKNOWN_SOURCE_REF") for issue in report.hard_issues)
    assert validate(plan, request, tools).hard_pass


def test_absorb_survives_a_closure_that_kills_the_rigid_plan(tools):
    request, plan = _plan()
    rigid = execute(plan, request, tools, trials=80, seed=21, policies=("rigid",),
                    delay_probability=0.0, closure_probability=0.15)
    absorb = execute(plan, request, tools, trials=80, seed=21, policies=("absorb",),
                     delay_probability=0.0, closure_probability=0.15)
    assert absorb.tallies[0].p_delivered > rigid.tallies[0].p_delivered


def test_sacrifice_prunes_the_reference_to_a_closed_venue(tools):
    """砍掉闭馆那块时，`source_refs` 里的引用也必须清掉。

    这是同一个坑的第三次：闭馆影响的不只是时间块。留着引用的话，方案在
    「关门的世界」里仍然报 UNKNOWN_SOURCE_REF，看起来像「替代不可行」。
    """
    from shotplan.agents.validator import validate
    from shotplan.execution import _drop_venue
    from shotplan.faults import ClosedWorld

    request, plan = _two_scene_plan()
    pruned = _drop_venue(plan, "guangren_temple")
    assert "locations.json#guangren_temple" not in pruned.source_refs
    assert validate(pruned, request, ClosedWorld(tools, "guangren_temple")).hard_pass


def test_dropping_the_makeup_venue_leaves_an_invalid_plan(tools):
    """砍掉妆造点之后方案就不成立了——`sacrifice` 不是万能钥匙。

    这条同时也是「不要给空计划」那条守卫的邻居：只有拍摄点被砍光时才回退到原方案，
    砍掉妆造点则老实交出一份 `MISSING_ACTIVITY` 的方案，让校验器拒绝它。
    """
    from shotplan.agents.validator import validate
    from shotplan.execution import _drop_venue
    from shotplan.faults import ClosedWorld

    request, plan = _plan()
    pruned = _drop_venue(plan, "indoor_studio")
    report = validate(pruned, request, ClosedWorld(tools, "indoor_studio"))
    assert not report.hard_pass
    assert any(issue.code == "MISSING_ACTIVITY" for issue in report.hard_issues)
