"""The fragility radius must be reproduced by the validator, not asserted.

A number that says "this plan absorbs 8 minutes of delay" is worthless unless
something can fail. Every test here therefore runs the claim through the real
validator: pass at the limit, fail one step past it, and agree with a brute
force scan that knows nothing about the analytic bound.

This file is about *plan* robustness (how much delay a plan absorbs).
`test_robustness.py` is about *input* robustness (garbage in, structured answer
out) -- two different claims that used to share a word.
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from shotplan.agents import MockProvider
from shotplan.agents.validator import validate
from shotplan.domain.models import Plan, PlanRequest
from shotplan.pipeline import run_plan
from shotplan.robustness import (
    CHANNEL_BUDGET,
    CHANNEL_OVERTIME,
    CHANNEL_PRICE,
    CHANNEL_SHIFT,
    declared_cost,
    format_frontier,
    format_report,
    fragility,
    frontier,
    max_radius,
    perturb,
    robustify,
)

CITIES = ["xian", "luoyang", "hangzhou"]


def _plans():
    # One brief per city, plus one with a commitment time: the shift channel is
    # the only one that cannot exist without a deadline, and a test that skips
    # it silently would leave a quarter of the module unexercised.
    briefs = [
        PlanRequest(city=city, date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])
        for city in CITIES
    ] + [
        PlanRequest(
            city="xian", date="2026-10-04", hours=6, budget_cny=1500,
            styles=["tang"], preferences=["19:00前结束"],
        )
    ]
    for request in briefs:
        result = run_plan(request, provider=MockProvider(mode="good"))
        assert result.status == "ok" and result.validation.hard_pass, (request.city, result.status)
        yield result.request, result.plan


def _apply(plan: Plan, request: PlanRequest, weak, amount: float):
    """One perturbation of one channel, as the certificate claims it was applied."""
    if weak.channel == CHANNEL_BUDGET:
        return plan, replace(request, budget_cny=max(0, request.budget_cny - int(amount)))
    return perturb(plan, weak.channel, amount, weak.slot_index), request


@pytest.mark.parametrize("channel", [CHANNEL_OVERTIME, CHANNEL_BUDGET, CHANNEL_PRICE, CHANNEL_SHIFT])
def test_every_reported_limit_is_reproduced_by_the_validator(channel, tools):
    """The contract: at ``limit`` it still passes, at ``limit + step`` it fails."""
    checked = 0
    for request, plan in _plans():
        report = fragility(plan, request, tools)
        for weak in report.points:
            if weak.channel != channel or weak.limit < 0:
                continue
            ok_plan, ok_req = _apply(plan, request, weak, weak.limit)
            bad_plan, bad_req = _apply(plan, request, weak, weak.limit + weak.step)
            at_limit = validate(ok_plan, ok_req, tools)
            past = validate(bad_plan, bad_req, tools)
            assert at_limit.hard_pass, (channel, weak.label, at_limit.hard_issues)
            assert not past.hard_pass, (channel, weak.label, "certificate did not reproduce")
            assert weak.verified, (channel, weak.label)
            checked += 1
    assert checked, f"no {channel} channel was exercised"


@pytest.mark.parametrize("slot_index", [0, 1, 2])
def test_overtime_radius_matches_a_brute_force_scan(slot_index, valid_plan, brief, tools):
    """Independent check: scan minute by minute and compare the first failure."""
    report = fragility(valid_plan, brief, tools)
    weak = next(p for p in report.points if p.channel == CHANNEL_OVERTIME and p.slot_index == slot_index)

    def fails_at(delta: int) -> bool:
        shifted = perturb(valid_plan, CHANNEL_OVERTIME, delta, slot_index)
        return not validate(shifted, brief, tools).hard_pass

    first_failure = next((d for d in range(0, 181) if fails_at(d)), None)
    # Either the scan found the break exactly one step past the bound, or the
    # bound is beyond the scanned horizon (reported as a bigger number).
    assert first_failure is not None, "scan horizon too short for this fixture"
    assert first_failure == weak.limit + weak.step, (first_failure, weak)


def test_budget_radius_matches_a_brute_force_scan(valid_plan, brief, tools):
    report = fragility(valid_plan, brief, tools)
    first_failure = next(
        (
            cut
            for cut in range(0, brief.budget_cny + 1)
            if not validate(valid_plan, replace(brief, budget_cny=brief.budget_cny - cut), tools).hard_pass
        ),
        None,
    )
    if first_failure is None:
        assert report.radius_cny >= brief.budget_cny
    else:
        assert first_failure - 1 == report.radius_cny, (first_failure, report.radius_cny)


def test_shift_radius_appears_only_when_a_deadline_exists(valid_plan, brief, tools):
    assert not [p for p in fragility(valid_plan, brief, tools).points if p.channel == CHANNEL_SHIFT]

    fixed_brief = replace(brief, preferences=["17:00前结束"])
    weak = next(p for p in fragility(valid_plan, fixed_brief, tools).points if p.channel == CHANNEL_SHIFT)
    assert weak.limit >= 0
    assert weak.rule_code == "END_AFTER_DEADLINE"
    # valid_plan ends at 18:26, so a 17:00 deadline is already missed by 86 min.
    assert weak.limit == 0


def test_broken_baseline_is_never_certified(tools):
    """A plan that already fails hard rules cannot have a meaningful radius."""
    request = PlanRequest(city="xian", date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])
    result = run_plan(request, provider=MockProvider(mode="naive"))
    report = fragility(result.plan, result.request, tools)
    assert not report.hard_pass
    assert not report.verified
    assert any("基线方案本身未通过硬约束" in note for note in report.notes)


def test_empty_plan_reports_no_channels(tools):
    report = fragility(Plan(city="xian"), PlanRequest(), tools)
    assert report.points == []
    assert not report.verified  # nothing was proved, so nothing is claimed
    assert report.notes


def test_perturb_is_pure(valid_plan):
    before = valid_plan.to_dict()
    perturb(valid_plan, CHANNEL_OVERTIME, 5, 1)
    perturb(valid_plan, CHANNEL_SHIFT, 5)
    perturb(valid_plan, CHANNEL_PRICE, 0.1)
    assert valid_plan.to_dict() == before


def test_perturb_rejects_unknown_channels(valid_plan):
    with pytest.raises(ValueError):
        perturb(valid_plan, "earthquake", 1)
    with pytest.raises(ValueError):
        perturb(valid_plan, CHANNEL_OVERTIME, 1, 99)


def test_report_is_json_safe_and_deterministic(valid_plan, brief, tools):
    first = fragility(valid_plan, brief, tools).to_dict()
    second = fragility(valid_plan, brief, tools).to_dict()
    assert first == second
    # round(inf) is inf, and json.dumps writes `Infinity`, which no strict
    # parser accepts -- an unbounded channel must serialise as null.
    text = json.dumps(first, ensure_ascii=False)
    assert "Infinity" not in text
    assert "NaN" not in text
    assert json.loads(text) == first


def test_radius_never_exceeds_the_structural_spare(valid_plan, brief, tools):
    """The radius is spent out of the booking; it cannot invent time."""
    report = fragility(valid_plan, brief, tools)
    assert report.radius_minutes <= report.spare_minutes + 1e-9 or report.spare_minutes == 0


def test_formatter_names_the_weakest_slot(valid_plan, brief, tools):
    report = fragility(valid_plan, brief, tools)
    text = format_report(report)
    assert "鲁棒半径" in text
    assert report.weakest is not None
    assert report.weakest.label in text
    assert f"{report.weakest.breaks_at:g}" in text


# --------------------------------------------------------------------------- #
# Buying headroom: the curve has to be measured, monotone and valid.
# --------------------------------------------------------------------------- #
def test_robustify_reaches_the_requested_radius_and_stays_valid(tools):
    request, plan = next(_plans())
    raised = robustify(plan, request, 5, tools)
    assert raised is not None
    assert validate(raised, request, tools).hard_pass
    assert fragility(raised, request, tools).radius_minutes >= 5


def test_robustify_refuses_impossible_targets(tools):
    """No silent downgrade: an unreachable radius returns None."""
    request, plan = next(_plans())
    assert robustify(plan, request, 600, tools) is None


def test_frontier_is_monotone_deduplicated_and_every_point_is_certified(tools):
    request, plan = next(_plans())
    options = frontier(plan, request, tools)
    assert len(options) >= 2
    radii = [option.radius_minutes for option in options]
    assert radii == sorted(radii)
    assert len(set(radii)) == len(radii), "one row per achieved radius"

    for option in options:
        assert option.hard_pass
        assert validate(option.plan, request, tools).hard_pass
        # The advertised radius must be the certified one, not the target that
        # was asked for -- otherwise the curve is a wish list.
        report = fragility(option.plan, request, tools)
        assert report.verified
        assert report.radius_minutes == option.radius_minutes
        # Headroom is paid for out of shooting time, never invented.
        assert option.shoot_minutes <= options[0].shoot_minutes


def test_frontier_ends_at_the_reachable_ceiling(tools):
    request, plan = next(_plans())
    options = frontier(plan, request, tools)
    assert options[-1].radius_minutes == max_radius(plan, request, tools)


def test_robust_plan_is_deterministic(tools):
    request, plan = next(_plans())
    first = [option.to_dict() for option in frontier(plan, request, tools)]
    second = [option.to_dict() for option in frontier(plan, request, tools)]
    assert first == second


def test_frontier_formatter_reports_the_price(tools):
    request, plan = next(_plans())
    text = format_frontier(frontier(plan, request, tools))
    assert "代价曲线" in text
    assert "拍摄时长" in text


def test_price_channel_inflates_the_total_exactly(valid_plan, brief, tools):
    """Per-slot rounding is not the same as rounding the total.

    Rounding each slot independently drifts the sum by up to half a yuan per
    slot; with five slots that was enough to push a plan past its budget *at*
    the certified limit, so the witness failed to reproduce on 5 of the 69 eval
    cases. The channel now sets the total exactly and distributes the remainder.
    """
    cost = declared_cost(valid_plan)
    ratio = 0.35
    inflated = perturb(valid_plan, CHANNEL_PRICE, ratio)
    assert declared_cost(inflated) == int(cost * (1 + ratio))

    report = fragility(valid_plan, brief, tools)
    weak = next(p for p in report.points if p.channel == CHANNEL_PRICE)
    assert weak.verified
    assert validate(perturb(valid_plan, CHANNEL_PRICE, weak.limit), brief, tools).hard_pass
    assert not validate(
        perturb(valid_plan, CHANNEL_PRICE, weak.limit + weak.step), brief, tools
    ).hard_pass


def test_price_channel_is_a_no_op_on_a_free_plan(valid_plan, brief, tools):
    """A plan claiming to be free still has a knowledge-base price floor.

    declared_cost now includes the style fee and the shoot location's entry
    fee, so the ratio channel has a real bound instead of dividing by zero:
    the plan says 免费 but the knowledge base says 唐制 costs money. The
    protection that matters is that no channel crashes on a zero-cost plan.
    """
    free = replace(valid_plan, slots=[replace(s, cost_cny=0) for s in valid_plan.slots], total_cost_cny=0)
    free = replace(free, slots=[replace(s, activity=s.activity) for s in free.slots])
    floor = declared_cost(free, tools)
    assert floor > 0
    report = fragility(free, brief, tools)
    ratio = next(p for p in report.points if p.channel == CHANNEL_PRICE)
    # A "free" plan still has a knowledge-base price floor, so the channel
    # reports a real bound instead of infinity (and no channel crashes on a
    # zero-cost plan). perturb() scales the plan's own costs, which are all
    # zero here, so the bound is reported rather than reproducible by hand.
    assert ratio.limit > 0
    assert ratio.rule_code == "BUDGET_EXCEEDED"
    assert perturb(free, CHANNEL_PRICE, 0.5).total_cost_cny == 0
