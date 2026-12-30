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
    # 1.5h is the shortest bookable session and can only shoot in the styling
    # studio: 60 min styling + 30 min shoot leaves nothing for a transfer. The
    # boundary budget is therefore the studio floor (xian / tang: 400 + 400 +
    # 50 = 850), not the round 350.
    brief = PlanRequest(hours=1.5, budget_cny=850)
    assert check_feasibility(brief, tools).feasible is True


def test_a_minimum_booking_can_only_shoot_in_the_studio_and_pays_for_it(tools):
    """1.5h = 90 min: 妆造 60 + 最短拍摄 30 已经用满，20 分钟转场放不下 → 只能影棚自拍。

    影棚费 400 元必须进地板；此前预检按 350 放行，生成端交回 850 元
    BUDGET_EXCEEDED。195 / 2520 例（1.5h × 预算 400/800）是这个形状。
    """
    brief = PlanRequest(hours=1.5, budget_cny=350)
    report = check_feasibility(brief, tools)
    assert report.feasible is False
    assert "BUDGET_BELOW_MINIMUM" in reason_codes(report)
    assert report.minimums["min_budget_cny"] == 750
    reason = next(r for r in report.reasons if r.code == "BUDGET_BELOW_MINIMUM")
    assert "影棚" in reason.message
    assert reason.shortfall == "还差 400 元"


def test_a_required_place_needs_time_to_get_there_from_the_studio(tools):
    """杭州 1.5h 唐制 + 必去灵隐寺：妆造 60 + 转场 40 + 最短拍摄 30 = 130 > 90。

    旧检查只算「妆造 60 + 拍摄 30 = 90」就放行，生成端交出 17:52–17:42
    的负时长拍摄块（PIPELINE_ERROR）。
    """
    brief = PlanRequest(
        city="hangzhou",
        hours=1.5,
        budget_cny=1500,
        styles=["tang"],
        must_include=["lingyin_temple"],
    )
    report = check_feasibility(brief, tools)
    assert report.feasible is False
    assert "TIME_BELOW_REQUIRED_LOCATIONS" in reason_codes(report)
    reason = next(r for r in report.reasons if r.code == "TIME_BELOW_REQUIRED_LOCATIONS")
    assert reason.shortfall == "还差 40 分钟"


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
def test_a_booking_that_cannot_fit_before_its_deadline_is_refused(tools):
    """西安 6 小时唐制、1500 元、10:00 前结束：最早 09:00 开始只有 60 分钟窗口。

    预检此前从不读 preferences 里的截止时间，放行后生成端从 min(日落, 截止)
    倒排、又被 09:00 夹住，交出结束早于开始的拍摄块（PIPELINE_ERROR）。
    最省的形状是留在影棚拍：妆造 126 分钟 + 最短拍摄 60 分钟 = 186 > 60。
    """
    request = PlanRequest(
        hours=6, budget_cny=1500, styles=["tang"], preferences=["10:00前结束"]
    )
    report = check_feasibility(request, tools)
    assert report.feasible is False
    assert "TIME_BELOW_DEADLINE" in reason_codes(report)
    reason = next(r for r in report.reasons if r.code == "TIME_BELOW_DEADLINE")
    assert "09:00" in reason.message and "10:00" in reason.message
    assert "还差 126 分钟" == reason.shortfall
    result = run_plan(request, tools=tools, max_repairs=0)
    assert result.status == "infeasible"


def test_a_deadline_that_fits_the_booking_still_generates(tools):
    """4 小时 + 14:00 前结束（窗口 5 小时）仍然可行，且方案真的在 14:00 前收尾。"""
    request = PlanRequest(
        hours=4, budget_cny=1500, styles=["tang"], preferences=["14:00前结束"]
    )
    assert check_feasibility(request, tools).feasible is True
    result = run_plan(request, tools=tools, max_repairs=0)
    assert result.status == "ok" and result.validation.hard_pass
    assert result.plan.slots
    assert max(slot.end for slot in result.plan.slots) <= "14:00"


def test_a_deadline_shorter_than_the_booking_is_laid_out_in_the_window(tools):
    """6 小时 + 14:00 前结束：窗口 300 分钟装不下 360 分钟，但不装不下「方案」。

    生成端按 end_limit - cursor 的实际窗口（span）排其余时间块，6 小时的单
    缩短到窗口内收尾，而不是按 360 分钟排完再被截止时间截成负时长块。
    """
    request = PlanRequest(
        hours=6, budget_cny=1500, styles=["tang"], preferences=["14:00前结束"]
    )
    assert check_feasibility(request, tools).feasible is True
    result = run_plan(request, tools=tools, max_repairs=0)
    assert result.status == "ok" and result.validation.hard_pass
    slots = result.plan.slots
    assert slots[0].start == "09:00"
    assert max(slot.end for slot in slots) <= "14:00"
    assert "TIME_OVERLAP" not in [issue.code for issue in result.validation.issues]


def test_a_free_venue_transfer_can_make_the_window_too_short(tools):
    """开封宋制 6h/400 元/12:00 前结束：预算 350 妆造 + 50 转场后为 0，

    唯一去得起的是 28 分钟外的鼓楼街；100 妆造 + 28 转场 + 60 最短拍摄 = 188，
    窗口只有 180，影棚 380 元又买不起，所以必须拒绝而不是判可行。
    """
    request = PlanRequest(
        city="kaifeng",
        date="2026-10-04",
        hours=6,
        budget_cny=400,
        styles=["song"],
        preferences=["12:00前结束"],
    )
    report = check_feasibility(request, tools)
    assert report.feasible is False
    assert "TIME_BELOW_DEADLINE" in reason_codes(report)
    reason = next(r for r in report.reasons if r.code == "TIME_BELOW_DEADLINE")
    assert "还差 8 分钟" == reason.shortfall


def test_a_deadline_before_the_earliest_start_is_refused(tools):
    """08:00 前结束早于最早开工时间，同样报 TIME_BELOW_DEADLINE。"""
    report = check_feasibility(PlanRequest(preferences=["08:00前结束"]), tools)
    assert report.feasible is False
    assert "TIME_BELOW_DEADLINE" in reason_codes(report)


def test_a_deadline_with_the_studio_avoided_is_still_refused(tools):
    """avoid 掉室内影棚后，规划器在首个外景点妆造并原地拍（无转场）。

    旧的截止预检只在 studio 存在时算可执行形状，avoid 影棚时 shapes 为空
    直接跳过：北京 6h + 10:00前结束 预检放行，生成端交出 09:00–10:45 妆造 +
    10:45–10:00 拍摄（PIPELINE_ERROR）。随机 fuzz 1500 例里 5 例都是这个形状。
    """
    brief = PlanRequest(
        city="beijing",
        hours=6,
        budget_cny=500,
        styles=["weijin"],
        preferences=["10:00前结束"],
        avoid=["indoor_studio_bj"],
    )
    report = check_feasibility(brief, tools)
    assert report.feasible is False
    assert "TIME_BELOW_DEADLINE" in reason_codes(report)


def test_a_morning_finish_brief_really_ends_by_noon(tools):
    """「上午收工」不是光线提示：此前 4 小时 brief 的排期是 14:26–18:26，
    空着黄金窗口不报 LIGHT_MISUSE，却没人要求方案真的在中午前收工。"""
    request = PlanRequest(
        hours=4, budget_cny=1500, styles=["tang"], preferences=["上午收工"]
    )
    assert check_feasibility(request, tools).feasible is True
    result = run_plan(request, tools=tools, max_repairs=0)
    assert result.status == "ok" and result.validation.hard_pass
    slots = result.plan.slots
    assert slots[0].start == "09:00"
    assert max(slot.end for slot in slots) <= "12:00"


def test_a_morning_finish_brief_too_long_for_the_morning_is_refused(tools):
    """6 小时唐制 + 中午前：妆造 126 + 最短拍摄 60 = 186，窗口 09:00–12:00 只有 180。"""
    request = PlanRequest(
        hours=6, budget_cny=1500, styles=["tang"], preferences=["中午前"]
    )
    report = check_feasibility(request, tools)
    assert report.feasible is False
    assert "TIME_BELOW_DEADLINE" in reason_codes(report)
    reason = next(r for r in report.reasons if r.code == "TIME_BELOW_DEADLINE")
    assert "09:00" in reason.message and "12:00" in reason.message
    assert reason.shortfall == "还差 6 分钟"


def test_the_earlier_of_noon_and_an_explicit_deadline_wins(tools):
    """「上午收工」+「10:00前结束」按更早的 10:00 算；写 17:00 也压回 12:00。"""
    from shotplan.domain.constraints import finish_by_minutes

    assert finish_by_minutes(["上午收工"]) == 12 * 60
    assert finish_by_minutes(["上午收工", "17:00前结束"]) == 12 * 60
    assert finish_by_minutes(["上午收工", "10:00前结束"]) == 10 * 60
    assert finish_by_minutes(["晨光"]) is None
    early = PlanRequest(
        hours=4, budget_cny=1500, styles=["tang"],
        preferences=["上午收工", "10:00前结束"],
    )
    report = check_feasibility(early, tools)
    assert report.feasible is False
    reason = next(r for r in report.reasons if r.code == "TIME_BELOW_DEADLINE")
    assert "10:00" in reason.message and "只有 60 分钟" in reason.message

def test_required_stops_are_part_of_the_deadline_shape(tools):
    """上午收工 + 两个必去景点：窗口 180 分钟装不下 妆造 + 两段转场 + 两段拍摄。

    截止预检的 shapes 原来只看「影棚自拍 / 去一个外景」两种单点形状，
    西安 7h + 上午收工 + 必去书院门/大唐芙蓉园 被放行，生成端交出
    12:30–12:00 的负时长拍摄块（扩展 fuzz 2000 例里 19 例都是这个形状）。
    """
    brief = PlanRequest(
        city="xian",
        date="2026-04-12",
        hours=7,
        budget_cny=3000,
        styles=["ming", "song", "weijin"],
        preferences=["上午收工"],
        must_include=["shuyuanmen", "datang_furong_garden"],
    )
    report = check_feasibility(brief, tools)
    assert report.feasible is False
    assert "TIME_BELOW_DEADLINE" in reason_codes(report)
