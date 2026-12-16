"""Feasibility is decided before generation and must be structured, not an exception."""

from __future__ import annotations

from shotplan.domain.feasibility import check_feasibility
from shotplan.domain.models import PlanRequest
from shotplan.pipeline import run_plan
from shotplan.storage import RunStore


def reason_codes(report):
    return {reason.code for reason in report.reasons}


def test_standard_brief_is_feasible(tools):
    report = check_feasibility(PlanRequest(), tools)
    assert report.feasible is True
    assert report.reasons == []
    assert report.minimums["min_budget_cny"] == 350
    assert report.minimums["min_hours"] == 1.5


def test_budget_below_minimum_is_refused(tools):
    report = check_feasibility(PlanRequest(budget_cny=100), tools)
    assert report.feasible is False
    assert "BUDGET_BELOW_MINIMUM" in reason_codes(report)
    assert "250" in report.reasons[0].shortfall
    assert report.reasons[0].suggestion


def test_time_below_minimum_is_refused(tools):
    report = check_feasibility(PlanRequest(hours=1.0), tools)
    assert "TIME_BELOW_MINIMUM" in reason_codes(report)


def test_unsupported_city_is_refused(tools):
    report = check_feasibility(PlanRequest(city="atlantis"), tools)
    assert "UNSUPPORTED_CITY" in reason_codes(report)
    assert "xian" in report.reasons[0].shortfall


def test_conflicting_constraints_are_refused(tools):
    brief = PlanRequest(must_include=["city_wall"], avoid=["city_wall"])
    assert "CONFLICTING_CONSTRAINTS" in reason_codes(check_feasibility(brief, tools))


def test_unknown_required_location_is_refused(tools):
    brief = PlanRequest(must_include=["invented_palace"])
    report = check_feasibility(brief, tools)
    assert report.feasible is False
    assert "UNKNOWN_REQUIRED_LOCATION" in reason_codes(report)


def test_excluding_every_location_is_refused(tools):
    brief = PlanRequest(avoid=[item["id"] for item in tools.locations("xian")])
    report = check_feasibility(brief, tools)
    assert report.feasible is False
    assert "ALL_LOCATIONS_EXCLUDED" in reason_codes(report)


def test_the_budget_floor_ignores_locations_the_brief_excludes(tools):
    """The floor was computed over every location in the city, not the usable ones.

    This is the exact shape `negotiation.tradeoffs()` produces: "keep only 西安城墙
    as the outdoor spot". The cheapest usable venue is then 120 CNY, so the floor
    is 300 (styling) + 120 + 50 (transfer) = 470, not the 350 the old code
    computed over the whole city. Preflight still said "feasible" at 400, the
    option was offered as *verified*, and generation then failed
    BUDGET_EXCEEDED at 470. A preflight that certifies an option the pipeline
    cannot deliver is worse than offering nothing.
    """
    keep = "city_wall"
    avoid = [item["id"] for item in tools.locations("xian") if item["id"] != keep]
    assert len(avoid) > 1, "this test depends on Xi'an having several other venues"

    brief = PlanRequest(city="xian", hours=3, budget_cny=400, styles=["tang"], avoid=avoid)
    report = check_feasibility(brief, tools)

    assert report.feasible is False
    assert "BUDGET_BELOW_MINIMUM" in reason_codes(report)
    assert report.minimums["min_budget_cny"] == 470


def test_a_required_venue_is_charged_even_when_cheaper_ones_exist(tools):
    """`must_include` pins the venue, so the floor is that venue's price."""
    brief = PlanRequest(
        city="xian", hours=3, budget_cny=400, styles=["tang"], must_include=["city_wall"]
    )
    report = check_feasibility(brief, tools)

    assert report.feasible is False
    assert report.minimums["min_budget_cny"] == 470


def test_a_required_free_venue_keeps_the_floor_at_the_styling_minimum(tools):
    """The opposite direction: a required free venue must not inflate the floor."""
    brief = PlanRequest(
        city="xian",
        hours=3,
        budget_cny=400,
        styles=["tang"],
        must_include=["qinglong_temple"],
    )
    report = check_feasibility(brief, tools)

    assert report.feasible is True
    assert report.minimums["min_budget_cny"] == 350


def test_required_places_that_do_not_fit_are_refused(tools):
    """Two 90-minute places plus styling and transfers exceed a three-hour booking.

    The planner used to generate a plan that silently dropped the second
    required place and then failed MISSING_REQUIRED_LOCATION: a plausible plan
    that did not do what the client asked. Arithmetic belongs before generation.
    """
    brief = PlanRequest(
        city="chengdu",
        hours=2,
        styles=["tang"],
        must_include=["wuhouci", "dongjiao_memory"],
    )
    report = check_feasibility(brief, tools)
    assert report.feasible is False
    assert "TIME_BELOW_REQUIRED_LOCATIONS" in reason_codes(report)


def test_the_same_places_fit_when_the_booking_is_longer(tools):
    brief = PlanRequest(
        city="chengdu",
        hours=6,
        styles=["tang"],
        must_include=["wuhouci", "dongjiao_memory"],
    )
    assert check_feasibility(brief, tools).feasible is True


def test_all_reasons_are_reported_at_once(tools):
    report = check_feasibility(PlanRequest(hours=1.0, budget_cny=0), tools)
    assert {"BUDGET_BELOW_MINIMUM", "TIME_BELOW_MINIMUM"} <= reason_codes(report)
    assert len(report.reasons) == 2


def test_boundary_values_are_still_feasible(tools):
    brief = PlanRequest(hours=1.5, budget_cny=350)
    assert check_feasibility(brief, tools).feasible is True


def test_an_unpadded_date_is_refused_before_generation(tools):
    """`strptime("%Y-%m-%d")` accepted "2026-5-1", which reached the solar model
    as a `KnowledgeError` (HTTP 500) instead of a structured refusal."""
    report = check_feasibility(PlanRequest(date="2026-5-1"), tools)
    assert "DATE_INVALID" in reason_codes(report)


def test_the_accepted_date_format_does_not_depend_on_the_interpreter(tools):
    """3.11+ accepts "20261004" and "2026-W01-1"; 3.10 does not.

    ADR 0006 forbids scores and verdicts from varying across 3.10-3.13, so the
    shape is pinned rather than delegated to `date.fromisoformat`.
    """
    for value in ("20261004", "2026-W01-1", "2026-10-4", "26-10-04", ""):
        assert "DATE_INVALID" in reason_codes(check_feasibility(PlanRequest(date=value), tools)), value
    for value in ("2026-10-04", "2026-01-01", "2028-02-29"):
        assert "DATE_INVALID" not in reason_codes(check_feasibility(PlanRequest(date=value), tools)), value


def test_a_real_but_impossible_day_is_refused(tools):
    assert "DATE_INVALID" in reason_codes(check_feasibility(PlanRequest(date="2026-02-30"), tools))


class _ExplodingProvider:
    """Any call here means the pipeline generated a plan it should have refused."""

    name = "exploding"
    prompt_version = "test"

    def generate(self, request, context, repair_hint=None):
        raise AssertionError("provider must not be called for an infeasible brief")


def test_infeasible_pipeline_never_calls_the_provider(tools):
    result = run_plan(
        PlanRequest(hours=1.0, budget_cny=0),
        provider=_ExplodingProvider(),
        tools=tools,
        max_repairs=0,
    )
    assert result.status == "infeasible"
    assert result.plan.slots == []
    assert result.validation.issues[0].code == "INFEASIBLE"
    assert result.validation.hard_pass is False
    assert [event.name for event in result.trace.events] == ["preflight"]
    assert result.trace.success is False
    assert result.feasibility["feasible"] is False
    assert len(result.feasibility["reasons"]) == 2


def test_infeasible_result_serialises_and_persists(tools, tmp_path):
    store = RunStore(tmp_path / "runs.db")
    result = run_plan(
        PlanRequest(city="atlantis"), provider=_ExplodingProvider(),
        tools=tools, store=store, max_repairs=0,
    )
    payload = result.to_dict()
    assert payload["status"] == "infeasible"
    assert payload["feasibility"]["headline"]
    assert store.get(result.trace.run_id)["status"] == "infeasible"


def test_feasible_run_has_ok_status(tools):
    result = run_plan(PlanRequest(), tools=tools, max_repairs=0)
    assert result.status == "ok"
    assert "feasibility" not in result.to_dict()
