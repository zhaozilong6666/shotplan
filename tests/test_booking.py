"""容错有两个价格：少拍，或者多订。第二个价格也要能被验证。

`booking.py` 声称「延长预约就能买到 δ，不用砍拍摄」。这个声称只有在延长后的
预约时长下、用真校验器复核过才算数，所以每个可购买的点都在这里重建一次。
"""

from __future__ import annotations

import json

import pytest

from shotplan.agents import MockProvider
from shotplan.agents.validator import validate
from shotplan.booking import (
    BOOKING_ROUNDING_MINUTES,
    MAX_BOOKING_HOURS,
    booking_for,
    booking_headroom,
    format_booking,
    pad_gaps,
)
from shotplan.domain.models import Plan, PlanRequest, TimeSlot, to_minutes
from shotplan.pipeline import run_plan

CITIES = ["xian", "hangzhou"]


def _plan(city: str = "xian", hours: float = 6):
    request = PlanRequest(city=city, date="2026-10-04", hours=hours, budget_cny=1500, styles=["tang"])
    result = run_plan(request, provider=MockProvider(mode="good"))
    assert result.status == "ok" and result.validation.hard_pass
    return result.request, result.plan


@pytest.mark.parametrize("delta", [5, 10, 20])
def test_pad_gaps_leaves_every_seam_at_least_delta(delta, tools):
    request, plan = _plan()
    padded = pad_gaps(plan, delta)
    for left, right in zip(padded.slots, padded.slots[1:], strict=False):
        assert to_minutes(right.start) - to_minutes(left.end) >= delta


def test_padding_past_midnight_is_refused_not_clamped(tools):
    """补到 26:13 不是「尽力而为」，是这一天装不下，必须说出来。"""
    request, plan = _plan()
    assert pad_gaps(plan, 600) is None
    assert pad_gaps(plan, 10) is not None


def test_padding_refuses_an_unparseable_plan(tools):
    broken = Plan(slots=[TimeSlot("25:00", "10:00", "shoot", "qinglong_temple", "x")])
    assert pad_gaps(broken, 5) is None


def test_padding_does_not_change_what_the_plan_contains(tools):
    request, plan = _plan()
    padded = pad_gaps(plan, 10)
    assert [s.activity for s in padded.slots] == [s.activity for s in plan.slots]
    assert [s.location_id for s in padded.slots] == [s.location_id for s in plan.slots]
    assert [s.cost_cny for s in padded.slots] == [s.cost_cny for s in plan.slots]


def test_required_hours_is_monotone_in_the_target(tools):
    request, plan = _plan()
    hours = [booking_for(plan, request, t).required_hours for t in (5, 10, 15, 20, 30)]
    assert hours == sorted(hours)
    assert all(value >= request.hours for value in hours)


def test_every_quoted_option_survives_the_validator(tools):
    request, plan = _plan()
    report = booking_headroom(plan, request, tools)
    assert report.points
    for option in report.points:
        assert option.achievable == option.hard_pass
        if not option.achievable:
            continue
        longer = PlanRequest(**{**request.__dict__, "hours": option.required_hours})
        assert validate(pad_gaps(plan, option.target), longer, tools).hard_pass
        assert option.required_hours * 60 % BOOKING_ROUNDING_MINUTES == 0


def test_unreachable_targets_are_reported_not_rounded_away(tools):
    request, plan = _plan()
    report = booking_headroom(plan, request, tools, targets=(MAX_BOOKING_HOURS * 60,))
    option = report.points[0]
    assert not option.achievable
    assert "上限" in option.note


def test_a_tight_booking_is_quoted_in_half_hours(tools):
    request, plan = _plan(hours=3)
    report = booking_headroom(plan, request, tools)
    for option in report.points:
        if option.achievable:
            assert option.required_hours >= 3
            assert option.added_minutes >= 0


def test_broken_baseline_is_not_quoted(tools):
    request = PlanRequest(city="xian", date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])
    result = run_plan(request, provider=MockProvider(mode="naive"))
    report = booking_headroom(result.plan, result.request, tools)
    assert report.points == []
    assert any("先修好" in note for note in report.notes)


def test_empty_plan_reports_nothing(tools):
    report = booking_headroom(Plan(city="xian"), PlanRequest(), tools)
    assert report.points == []
    assert report.notes


def test_report_is_json_safe_and_deterministic(tools):
    request, plan = _plan()
    first = booking_headroom(plan, request, tools).to_dict()
    second = booking_headroom(plan, request, tools).to_dict()
    assert first == second
    text = json.dumps(first, ensure_ascii=False)
    assert "Infinity" not in text
    assert json.loads(text) == first


def test_formatter_states_the_price_in_time(tools):
    request, plan = _plan()
    text = format_booking(booking_headroom(plan, request, tools))
    assert "时间报价" in text
    assert "订" in text
