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
from shotplan.agents.validator import validate
from shotplan.domain.constraints import min_shoot_block_minutes
from shotplan.domain.models import Plan, PlanRequest, TimeSlot, to_minutes
from shotplan.pipeline import run_plan
from shotplan.recovery import (
    DEFAULT_HORIZON,
    _next_shoot,
    _repairs,
    format_recovery,
    recovery_headroom,
    replay_recovery,
)
from shotplan.robustness import CHANNEL_OVERTIME, perturb, shift_from, shorten_block

CITIES = ["xian", "hangzhou", "nanjing"]


def _plan(city: str = "xian"):
    request = PlanRequest(city=city, date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])
    result = run_plan(request, provider=MockProvider(mode="good"))
    assert result.status == "ok" and result.validation.hard_pass
    return result.request, result.plan


def _tight_plan() -> tuple[PlanRequest, Plan]:
    """An over-committed plan built by hand: three shoots the 6-hour booking
    cannot hold. The oracle-optimal planner now fits a single scene into the
    booking comfortably, so a generated plan no longer exercises the
    drop-repair path -- the operator tests need an over-committed schedule
    by construction, not by planner luck."""

    def slot(start: str, end: str, activity: str, location_id: str) -> TimeSlot:
        return TimeSlot(
            start=start,
            end=end,
            activity=activity,
            location_id=location_id,
            label=f"{location_id} {activity}",
            cost_cny=0,
            source_refs=[f"locations.json#{location_id}"],
            notes="tight-plan fixture",
        )

    plan = Plan(
        city="xian",
        date="2026-10-04",
        slots=[
            slot("09:00", "10:30", "makeup", "indoor_studio"),
            slot("11:10", "12:40", "shoot", "qinglong_temple"),
            slot("13:20", "14:50", "shoot", "guangren_temple"),
        ],
        styling={"style_id": "tang"},
        total_cost_cny=450,
        source_refs=["styles.json#tang", "locations.json#qinglong_temple",
                     "locations.json#guangren_temple"],
    )
    request = PlanRequest(city="xian", date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])
    from shotplan.knowledge.tools import get_tools

    assert validate(plan, request, get_tools()).hard_pass, (
        "fixture must be hard-valid: recovery_headroom refuses broken baselines"
    )
    return request, plan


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


def test_trimming_the_next_block_alone_could_never_pass(tools):
    """The bug this operator had for its whole life, pinned as a test.

    ``压缩下一段拍摄`` used to only pull the next shoot's ``end`` earlier. The
    delay had pushed the *previous* block later, so the next block's unchanged
    ``start`` still overlapped it and the candidate was rejected every time --
    offered 13506 times across the offline suite, validated 0 times. A repair
    that only trims the tail cannot absorb a delay; it has to start later too.
    """
    request, plan = _plan("xian")
    index = 0
    delay = 20
    delayed = perturb(plan, CHANNEL_OVERTIME, delay, index)
    nxt = _next_shoot(plan, index)
    assert nxt is not None, "the fixture plan must have a shoot after the first block"

    # The block that actually collides with the overrun is the *travel* block
    # right after it, not the next shoot. That is the whole reason trimming the
    # shoot's end was useless: it repaired a block that was never overlapping.
    blocked = delayed.slots[index + 1]
    assert blocked.activity == "travel"
    assert to_minutes(blocked.start) < to_minutes(delayed.slots[index].end), (
        "sanity: the block after the overrun still starts inside it"
    )

    # Rebuild the old candidate exactly: pull the next shoot's end earlier and
    # leave everything else alone. It must still fail, and it must fail on the
    # block that was never touched.
    trimmed = shorten_block(delayed, nxt, delay, 1)
    assert trimmed is not None
    report = validate(trimmed, request, tools)
    assert not report.hard_pass
    assert any(issue.code == "TIME_OVERLAP" for issue in report.hard_issues), (
        "the trim-only candidate leaves the travel block inside the overrun"
    )


def test_the_absorb_operator_starts_the_next_shoot_later_and_ends_it_on_time(tools):
    """吸收延误的语义：中间块让路，下一段拍摄晚开工、按原时刻收工。"""
    from shotplan.agents.validator import validate

    request, plan = _plan("xian")
    index = 0
    delay = 20
    delayed = perturb(plan, CHANNEL_OVERTIME, delay, index)
    nxt = _next_shoot(plan, index)

    candidate = next(
        (plan_ for name, plan_ in _repairs(delayed, request, index, delay) if name == "压缩下一段拍摄"),
        None,
    )
    assert candidate is not None, "the absorb operator should be offered here"
    before, after = delayed.slots[nxt], candidate.slots[nxt]
    assert to_minutes(after.start) == to_minutes(before.start) + delay
    assert to_minutes(after.end) == to_minutes(before.end)
    assert to_minutes(after.start) >= to_minutes(candidate.slots[index].end), (
        "the next shoot must not start before the overrun ends -- that overlap was the bug"
    )
    assert candidate.slots[index].end == delayed.slots[index].end, (
        "the overrunning block itself is never touched"
    )
    assert validate(candidate, request, tools).hard_pass, (
        "the absorb operator is supposed to be a real repair, not a dead candidate"
    )


def test_giving_up_content_is_flagged_as_a_scoring_gap(tools):
    """「放弃一段拍摄」是最后一档修复，但它不该被当成免费的胜利。

    分数模型不惩罚少拍一个地点，于是放弃在得分上可能比压缩更划算。报表必须
    明说这是打分器的缺口，否则工具会暗示「少去一个地方」是个好主意。
    """
    request, plan = _tight_plan()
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


# --- One failing case and one regression case per operator -------------------
#
# ``docs/FRAMEWORK.md`` P2 asks that *every* operator has a failing case and a
# regression test. ``压缩下一段拍摄`` has both above; the other three did not,
# and the operator table in ``docs/repair-operators.md`` cannot supply them:
# a candidate that is refused by the operator's own guard never reaches the
# validator, so it never shows up as a "offered but rejected" row. The failure
# has to be pinned against the operator's boundary instead.


def test_shifting_the_rest_of_the_day_runs_out_of_grace(tools):
    """``顺延后续行程`` 的失败案例：它一分钟拍摄都不花，但只有 15 分钟宽限。

    延误 16 分钟时顺延出来的方案仍然总时长超标——总时长是从第一个块算到最后
    一个块的，把整段日程往后挪不会缩短它。这是这个算子的边界，也是
    ``顺延并压缩收尾拍摄`` 存在的原因。
    """
    request, plan = _plan("xian")
    grace = 15  # constraints.MAX_OVERRUN_MINUTES
    within = shift_from(perturb(plan, CHANNEL_OVERTIME, grace, 0), 0, grace)
    assert within is not None and validate(within, request, tools).hard_pass

    beyond = shift_from(perturb(plan, CHANNEL_OVERTIME, grace + 1, 0), 0, grace + 1)
    assert beyond is not None, "the shift itself is still constructible"
    report = validate(beyond, request, tools)
    assert not report.hard_pass
    assert any(issue.code == "TIME_OVERRUN" for issue in report.hard_issues), (
        "pushing the whole day later cannot shorten it -- that is the operator's limit"
    )


def test_giving_up_a_shoot_is_refused_when_it_would_leave_none(tools):
    """``放弃后一段拍摄`` 的失败案例：它保大放小，但拒绝删掉最后一段拍摄。

    删到只剩转场和妆造的方案已经不是一个拍摄方案了。这里直接对算子做断言，
    而不是通过 ``_repairs``——被自己守卫拒掉的候选不会出现在候选集里。
    """
    from shotplan.recovery import _drop

    only_shoot = Plan(
        city="xian",
        slots=[
            TimeSlot(
                start="16:51",
                end="18:26",
                activity="shoot",
                location_id="guangren_temple",
                label="广仁寺拍摄",
                cost_cny=300,
            )
        ],
    )
    assert _drop(only_shoot, 0) is None, "dropping the only shoot must not be offered"

    request, plan = _tight_plan()
    shoots = [i for i, slot in enumerate(plan.slots) if slot.activity == "shoot"]
    assert len(shoots) >= 2, "the fixture needs two shoots for the drop to be legal"
    dropped = _drop(plan, shoots[0])
    assert dropped is not None
    assert len(dropped.slots) == len(plan.slots) - 1


def test_dropping_a_must_include_venue_is_refused_by_the_validator(tools):
    """``放弃后一段拍摄`` 的另一个失败面：删掉必去地点，验证器直接拒。

    算子本身允许删（还剩别的拍摄块），是校验器在 ``MISSING_REQUIRED_LOCATION``
    上把它挡下来——这一层分工是 ``docs/repair-operators.md`` 里「修复集的边界」
    那段的实测依据。
    """
    request = PlanRequest(
        city="xian",
        date="2026-10-04",
        hours=6,
        budget_cny=1500,
        styles=["tang"],
        must_include=["qinglong_temple"],
    )
    _, plan = _tight_plan()
    delayed = perturb(plan, CHANNEL_OVERTIME, 20, 0)

    candidates = dict(_repairs(delayed, request, 0, 20))
    assert "放弃后一段拍摄" in candidates, "the drop is still offered -- the operator allows it"
    report = validate(candidates["放弃后一段拍摄"], request, tools)
    assert not report.hard_pass
    codes = {issue.code for issue in report.hard_issues}
    assert "MISSING_REQUIRED_LOCATION" in codes


def test_paying_for_the_push_with_the_tail_shoot_has_a_floor(tools):
    """``顺延并压缩收尾拍摄`` 的失败案例：收尾拍摄压不到地板以下。

    它靠砍最后一档拍摄的分钟来买顺延的空间，所以能救多远由那一块自己的分钟数
    决定（这里 95 分钟，地板 60，只能让出 35 分钟）。再多就只能放弃内容了。
    """
    request, plan = _plan("xian")
    last = len(plan.slots) - 1
    assert plan.slots[last].activity == "shoot"
    floor = min_shoot_block_minutes(request.hours)
    headroom = plan.slots[last].minutes() - floor

    assert shorten_block(plan, last, headroom, floor) is not None
    assert shorten_block(plan, last, headroom + 1, floor) is None, (
        "one minute past the floor must be refused"
    )

    # And the operator disappears from the candidate set exactly there.
    affordable = _repairs(perturb(plan, CHANNEL_OVERTIME, headroom, 0), request, 0, headroom)
    too_much = _repairs(perturb(plan, CHANNEL_OVERTIME, headroom + 1, 0), request, 0, headroom + 1)
    assert "顺延并压缩收尾拍摄" in dict(affordable)
    assert "顺延并压缩收尾拍摄" not in dict(too_much)
