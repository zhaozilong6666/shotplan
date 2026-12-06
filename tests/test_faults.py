"""A substitute is a claim, so it has to be rebuildable.

The point of the fault list is not to say "there is probably another temple".
Each `✓` row means: close that place, put this one in, move the rest of the day
if needed, and the real validator still passes. These tests rebuild every claim
and check the ones that cannot be rebuilt are reported as failures rather than
silently dropped.
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from shotplan.agents import MockProvider
from shotplan.domain.models import Plan, PlanRequest
from shotplan.faults import (
    fault_tolerance,
    format_faults,
    substitute_plan,
)
from shotplan.knowledge.tools import get_tools
from shotplan.pipeline import run_plan

CITIES = ["xian", "hangzhou", "luoyang"]


def _plan(city: str = "xian", **kwargs):
    request = PlanRequest(city=city, date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"], **kwargs)
    result = run_plan(request, provider=MockProvider(mode="good"))
    assert result.status == "ok" and result.validation.hard_pass
    return result.request, result.plan


@pytest.mark.parametrize("city", CITIES)
def test_every_substitute_rebuilds_and_passes_the_validator(city, tools):
    request, plan = _plan(city)
    report = fault_tolerance(plan, request, tools)
    assert report.points, "a plan always depends on at least one place"
    for point in report.points:
        if point.substitute is None:
            assert point.reason, "a single point of failure has to say why"
            assert substitute_plan(plan, request, point, tools) is None
            continue
        rebuilt = substitute_plan(plan, request, point, tools)
        assert rebuilt is not None, (city, point.location_id, point.substitute)
        assert point.verified
        assert point.substitute != point.location_id


def test_the_styling_studio_is_a_single_point_of_failure_in_xian(tools):
    """One indoor studio per city means the rainy-day fallback has no fallback."""
    request, plan = _plan("xian")
    report = fault_tolerance(plan, request, tools)
    studio = next(p for p in report.points if p.activity == "makeup")
    assert studio.is_single_point
    assert "标签无重合" in studio.reason
    assert any("雨天备选" in note for note in report.notes)


def test_avoid_list_is_never_used_as_a_substitute(tools):
    request, plan = _plan("xian")
    base = fault_tolerance(plan, request, tools)
    blocked = {p.substitute for p in base.points if p.substitute}
    assert blocked, "fixture needs at least one substitute to block"
    guarded = replace(request, avoid=sorted(blocked))
    report = fault_tolerance(plan, guarded, tools)
    for point in report.points:
        assert point.substitute not in guarded.avoid


def test_weak_matches_are_reported_separately(tools):
    """A museum is indoor; that does not make it a styling studio."""
    request, plan = _plan("hangzhou")
    report = fault_tolerance(plan, request, tools)
    for point in report.weak_matches:
        assert point.substitute is not None
        assert point.match == "weak"
        assert point not in report.same_matches
    assert len(report.same_matches) + len(report.weak_matches) + len(report.single_points) == len(report.points)


def test_broken_baseline_is_not_analysed(tools):
    request = PlanRequest(city="xian", date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])
    result = run_plan(request, provider=MockProvider(mode="naive"))
    report = fault_tolerance(result.plan, result.request, tools)
    assert report.points == []
    assert not report.verified
    assert any("先修好" in note for note in report.notes)


def test_empty_plan_reports_nothing(tools):
    report = fault_tolerance(Plan(city="xian"), PlanRequest(), tools)
    assert report.points == []
    assert report.notes


def test_report_is_json_safe_and_deterministic(tools):
    request, plan = _plan("xian")
    first = fault_tolerance(plan, request, tools).to_dict()
    second = fault_tolerance(plan, request, tools).to_dict()
    assert first == second
    text = json.dumps(first, ensure_ascii=False)
    assert "Infinity" not in text
    assert json.loads(text) == first


def test_formatter_reads_at_a_glance(tools):
    request, plan = _plan("xian")
    text = format_faults(fault_tolerance(plan, request, tools))
    assert "单点故障" in text
    assert "无替代" in text
    assert "indoor_studio" in text


def test_tools_fixture_matches_the_module_default(tools):
    """The tests pass `tools` explicitly; the module must default to the same one."""
    request, plan = _plan("xian")
    assert fault_tolerance(plan, request, tools).to_dict() == fault_tolerance(plan, request).to_dict()
    assert get_tools() is tools
