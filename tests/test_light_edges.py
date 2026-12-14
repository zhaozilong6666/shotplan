"""The "keep the plan" answers of the golden-window aligner.

The happy path lives in test_light.py. These cover the branches that must
return None: nothing to align, no window to name, a window shorter than the
block, a shift that would leave the shooting day, and degenerate zero-length
blocks that a model can emit.
"""

from __future__ import annotations

import pytest

from shotplan.domain.errors import KnowledgeError
from shotplan.domain.models import Plan, PlanRequest, TimeSlot, to_minutes
from shotplan.knowledge.tools import get_tools
from shotplan.light import align_light_window

KB = get_tools()


def _req(**kwargs) -> PlanRequest:
    base = dict(city="xian", date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])
    base.update(kwargs)
    return PlanRequest(**base)


def _morning_plan(req: PlanRequest) -> Plan:
    """A plausible plan whose only shoot sits at 09:50, well outside 16:00-18:00."""
    slots = [
        TimeSlot("08:00", "09:30", "makeup", "indoor_studio", "妆造", 400),
        TimeSlot("09:30", "09:50", "travel", "city_wall", "转场", 50),
        TimeSlot("09:50", "11:20", "shoot", "city_wall", "城墙拍摄", 120),
    ]
    return Plan(city=req.city, date=req.date, slots=slots, total_cost_cny=570)


class _StubKB:
    """A knowledge base with one fixed window (and an optional failure)."""

    def __init__(self, window: tuple[str, str], raises: BaseException | None = None):
        self.window = window
        self.raises = raises

    def location(self, city: str, location_id: str) -> dict[str, object]:
        return {"indoor": False}

    def light_window(self, date_str: str, city: str | None = None) -> tuple[str, str]:
        if self.raises is not None:
            raise self.raises
        return self.window


def test_plan_without_slots_has_nothing_to_align():
    req = _req()
    empty = Plan(city=req.city, date=req.date, slots=[], total_cost_cny=0)
    assert align_light_window(empty, req, KB) is None


@pytest.mark.parametrize(
    "error",
    [KnowledgeError("unknown city"), ValueError("unparseable date")],
)
def test_unnameable_window_keeps_the_plan(error):
    # The docstring promises None (keep the plan), not a raised error.
    req = _req()
    assert align_light_window(_morning_plan(req), req, _StubKB(("16:00", "18:00"), raises=error)) is None


def test_window_shorter_than_the_minimum_block_is_refused():
    # 30-minute window vs the 60-minute minimum shoot block: shifting would not
    # buy a usable window, so the plan is left alone.
    req = _req()
    assert align_light_window(_morning_plan(req), req, _StubKB(("16:00", "16:30"))) is None


def test_block_longer_than_the_window_is_pinned_to_its_start():
    # A 90-minute block cannot fit a 60-minute window; it is kept whole and
    # starts at the window, which is what the docstring promises.
    req = _req()
    plan = _morning_plan(req)
    aligned = align_light_window(plan, req, _StubKB(("16:00", "17:00")))
    assert aligned is not None
    last = aligned.slots[-1]
    assert to_minutes(last.start) == to_minutes("16:00")
    assert last.end == "17:30"
    assert plan.slots[-1].start == "09:50", "the original plan must not be mutated"


def test_shift_that_leaves_the_shooting_day_is_refused():
    slots = [
        TimeSlot("06:00", "07:00", "makeup", "indoor_studio", "妆造", 400),
        TimeSlot("07:00", "08:30", "shoot", "city_wall", "城墙拍摄", 120),
    ]
    req = _req()
    plan = Plan(city=req.city, date=req.date, slots=slots, total_cost_cny=520)
    # Moving this plan to 05:00-06:00 would start it before 06:00.
    assert align_light_window(plan, req, _StubKB(("05:00", "06:00"))) is None


def test_zero_length_shoot_starting_at_the_window_is_not_shifted():
    # start == end is a degenerate block a model can emit: there is nothing to
    # move, so the aligner declines instead of inventing a shift.
    slots = [
        TimeSlot("09:00", "10:00", "makeup", "indoor_studio", "妆造", 400),
        TimeSlot("16:26", "16:26", "shoot", "city_wall", "城墙拍摄", 0),
    ]
    req = _req(hours=8)
    plan = Plan(city=req.city, date=req.date, slots=slots, total_cost_cny=400)
    assert align_light_window(plan, req, KB) is None


def test_zero_length_shoot_outside_the_window_is_not_kept():
    slots = [
        TimeSlot("09:00", "10:00", "makeup", "indoor_studio", "妆造", 400),
        TimeSlot("10:00", "10:00", "shoot", "city_wall", "城墙拍摄", 0),
    ]
    req = _req()
    plan = Plan(city=req.city, date=req.date, slots=slots, total_cost_cny=400)
    aligned = align_light_window(plan, req, KB)
    # The shift is refused because a zero-length shoot never overlaps a window.
    assert aligned is None
