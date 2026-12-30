"""妆造档位：升级买到的必须是时长和价格，不是标签。

`styles.json` 的 `price_cny` 是 `[min, max]` 区间，但 2026-12-15 的
`tradeoff_lab` 量到「预算 +300 不增加妆造时长」——管线只取区间下界、
再按 35% 时长上限压缩，区间上界从来没有对应的可购买档位。

本次把档位做成请求级开关（`preferences` 里的 `PREMIUM_STYLING`）：
`styling_upgrades()` 报价、`check_feasibility()` 按档位算地板价与时长、
`MockProvider` 按档位排妆造。这个文件守四条边界。
"""

from __future__ import annotations

from shotplan.agents import MockProvider
from shotplan.agents.validator import validate
from shotplan.brief import understand
from shotplan.domain.constraints import PREMIUM_STYLING
from shotplan.domain.feasibility import check_feasibility
from shotplan.domain.models import PlanRequest, fmt_minutes, to_minutes
from shotplan.knowledge.tools import get_tools
from shotplan.negotiation import negotiate, styling_upgrades
from shotplan.pipeline import run_plan

CITY = "xian"
DATE = "2026-10-04"


def _base(**overrides: object) -> PlanRequest:
    kwargs: dict[str, object] = dict(
        city=CITY, date=DATE, hours=6, budget_cny=1500, styles=["tang"]
    )
    kwargs.update(overrides)
    return PlanRequest(**kwargs)  # type: ignore[arg-type]


def test_the_upgrade_raises_the_floor_by_the_price_range() -> None:
    """西安 6h/1500/唐制：标准档地板 350，升级档按区间上界涨到 700。

    350 = 最便宜风格 300 + 免费场地 0 + 转场 50；700 = 650 + 0 + 50。
    这个数字同时是 tests/test_feasibility.py 里默认 brief 的锚点，
    升级只能另开档位，不许动标准档的下界。
    """
    kb = get_tools()
    standard = check_feasibility(_base(), kb)
    premium = check_feasibility(_base(preferences=[PREMIUM_STYLING]), kb)

    assert standard.minimums["min_budget_cny"] == 350
    assert standard.minimums["styling_tier"] == "standard"
    assert premium.minimums["min_budget_cny"] == 700
    assert premium.minimums["min_styling_cny"] == 650
    assert premium.minimums["styling_tier"] == PREMIUM_STYLING


def test_the_upgrade_delivers_minutes_not_a_label() -> None:
    """升级档生成的方案必须多买到妆造分钟，且档位标记写进计划。"""
    kb = get_tools()
    base = _base()
    standard = run_plan(base, provider=MockProvider(mode="good"), max_repairs=1)
    assert standard.status == "ok"
    assert standard.validation.hard_pass

    options = styling_upgrades(base, tools=kb)
    assert len(options) == 1
    assert options[0].verified

    premium = run_plan(
        options[0].request, provider=MockProvider(mode="good"), max_repairs=1
    )
    assert premium.status == "ok"
    assert premium.validation.hard_pass, [i.code for i in premium.validation.issues]
    assert premium.plan.styling["tier"] == PREMIUM_STYLING
    assert premium.plan.styling["makeup_minutes"] > standard.plan.styling["makeup_minutes"]
    assert premium.plan.total_cost_cny > standard.plan.total_cost_cny


def test_a_two_hour_premium_brief_is_refused_with_a_way_out() -> None:
    """两小时装不下完整档（130 分钟妆造 + 拍摄），预检要拒绝并给降档选项。"""
    kb = get_tools()
    request = _base(hours=2, preferences=[PREMIUM_STYLING])
    report = check_feasibility(request, kb)
    assert not report.feasible
    assert "TIME_BELOW_PREMIUM_STYLING" in [i.code for i in report.reasons]

    downgrades = [
        option
        for option in negotiate(request, tools=kb)
        if option.verified and PREMIUM_STYLING not in option.request.preferences
    ]
    assert downgrades, "拒绝升级之外，必须给出可交付的降档选项"

    result = run_plan(
        downgrades[0].request, provider=MockProvider(mode="good"), max_repairs=1
    )
    assert result.status == "ok"
    assert result.validation.hard_pass
    assert result.plan.slots


def test_styling_upgrades_quotes_the_style_the_planner_would_pick() -> None:
    """报价用规划器实际会选的风格（西安唐制 400 → 900），已升级则不再重复报价。"""
    kb = get_tools()
    options = styling_upgrades(_base(), tools=kb)
    assert len(options) == 1
    assert "400" in options[0].label
    assert "900" in options[0].label
    assert styling_upgrades(options[0].request, tools=kb) == []


def test_the_tier_is_read_only_when_the_brief_states_it() -> None:
    """档位是客户掏钱的决定，只能从原文读，不能从风格或预算推断。"""
    stated = understand("西安 6 小时 1500 元拍唐制，妆造升级")
    assert PREMIUM_STYLING in stated.request.preferences

    implied = understand("西安 6 小时 1500 元拍唐制")
    assert PREMIUM_STYLING not in implied.request.preferences


def test_the_upgraded_plan_passes_the_tier_honesty_rule() -> None:
    """正常升级方案不得触发 STYLING_TIER_MISMATCH（新规则的假阳性基线）。"""
    request = _base(preferences=[PREMIUM_STYLING])
    result = run_plan(request, provider=MockProvider(mode="good"), max_repairs=1)
    assert result.status == "ok"
    codes = [issue.code for issue in result.validation.issues]
    assert "STYLING_TIER_MISMATCH" not in codes


def test_a_premium_plan_with_a_standard_tier_label_is_rejected() -> None:
    """升级 brief 下 tier 标签写回标准档，必须硬失败（ADR 0032 末条）。"""
    kb = get_tools()
    request = _base(preferences=[PREMIUM_STYLING])
    plan = run_plan(request, provider=MockProvider(mode="good"), max_repairs=1).plan
    plan.styling["tier"] = "standard"

    report = validate(plan, request, kb)
    assert "STYLING_TIER_MISMATCH" in [issue.code for issue in report.issues]
    assert not report.hard_pass


def test_a_premium_plan_scheduled_compressed_is_rejected_despite_the_label() -> None:
    """标签写对、妆造块却按压缩档排：分钟数是执行证据，同样拦。"""
    kb = get_tools()
    request = _base(preferences=[PREMIUM_STYLING])
    plan = run_plan(request, provider=MockProvider(mode="good"), max_repairs=1).plan
    makeup = next(slot for slot in plan.slots if slot.activity == "makeup")
    makeup.end = fmt_minutes(to_minutes(makeup.end) - 30)

    report = validate(plan, request, kb)
    assert "STYLING_TIER_MISMATCH" in [issue.code for issue in report.issues]
    assert not report.hard_pass


def test_a_premium_plan_without_a_style_id_is_rejected() -> None:
    """升级 brief 但方案不写风格：没有完整档分钟可核对，不能静默放行。"""
    kb = get_tools()
    request = _base(preferences=[PREMIUM_STYLING])
    plan = run_plan(request, provider=MockProvider(mode="good"), max_repairs=1).plan
    del plan.styling["style_id"]

    report = validate(plan, request, kb)
    assert "STYLING_TIER_MISMATCH" in [issue.code for issue in report.issues]
    assert not report.hard_pass


def test_a_premium_plan_with_an_unknown_style_is_rejected() -> None:
    """风格 id 不在知识库里，同样拿不到完整档分钟，等同缺证据。"""
    kb = get_tools()
    request = _base(preferences=[PREMIUM_STYLING])
    plan = run_plan(request, provider=MockProvider(mode="good"), max_repairs=1).plan
    plan.styling["style_id"] = "no_such_style"

    report = validate(plan, request, kb)
    assert "STYLING_TIER_MISMATCH" in [issue.code for issue in report.issues]
    assert not report.hard_pass


def test_a_standard_plan_labelled_premium_is_rejected() -> None:
    """客户没买升级，方案却自报升级档：标签卖出的是没付钱的档位。"""
    kb = get_tools()
    request = _base()
    plan = run_plan(request, provider=MockProvider(mode="good"), max_repairs=1).plan
    assert validate(plan, request, kb).hard_pass

    plan.styling["tier"] = PREMIUM_STYLING
    report = validate(plan, request, kb)
    assert "STYLING_TIER_MISMATCH" in [issue.code for issue in report.issues]
    assert not report.hard_pass


def test_a_two_hour_upgrade_is_refused_when_the_studio_fee_breaks_the_budget() -> None:
    """两小时升级：完整妆造 85 分钟只剩 35 分钟，转场都不够，只能留在影棚拍。

    影棚费因此是硬成本：杭州 2h/800 买民国旗装升级 650 元，影棚 400 元
    加转场 50 元已到 1100，预算 800 装不下——预检不能再盖章「可行」。
    """
    kb = get_tools()
    request = PlanRequest(
        city="hangzhou",
        date=DATE,
        hours=2,
        budget_cny=800,
        styles=["tang"],
        preferences=[PREMIUM_STYLING],
    )
    report = check_feasibility(request, kb)
    assert not report.feasible
    assert "BUDGET_BELOW_MINIMUM" in [reason.code for reason in report.reasons]
    assert any("影棚" in reason.message for reason in report.reasons)


def test_a_three_hour_upgrade_reserves_the_studio_fee_before_photography() -> None:
    """三小时唐制升级 1500 元：完整妆造 130 分钟 + 拍摄 45 分钟只剩 5 分钟。

    拍摄留在影棚（400 元），摄影费必须在影棚费之后算：150 元而不是满档 300，
    总价 900 + 400 + 150 + 50 = 1500。旧实现按空场地算满 300，总价 1650 超预算。
    """
    kb = get_tools()
    request = PlanRequest(
        city=CITY,
        date=DATE,
        hours=3,
        budget_cny=1500,
        styles=["tang"],
        preferences=[PREMIUM_STYLING],
    )
    assert check_feasibility(request, kb).feasible
    result = run_plan(request, provider=MockProvider(mode="good"), max_repairs=0)
    assert result.status == "ok" and result.validation.hard_pass
    assert result.plan is not None
    assert result.plan.total_cost_cny <= 1500
    assert result.plan.styling["tier"] == PREMIUM_STYLING
    makeup = next(slot for slot in result.plan.slots if slot.activity == "makeup")
    assert to_minutes(makeup.end) - to_minutes(makeup.start) == 130


def test_a_premium_brief_too_short_for_the_transfer_to_a_required_place_is_refused() -> None:
    """杭州 2h/800 必去灵隐寺 + 升级：民国旗装完整妆造 85 分钟，
    转场到灵隐寺 40 分钟、最短拍摄 30 分钟，共 155 分钟装不进 120 分钟。

    旧预检按压缩档 60 分钟、且「一个必去地点零转场」算成 90 分钟，放行后
    生成端交出结束早于开始的拍摄块（PIPELINE_ERROR）。
    """
    kb = get_tools()
    request = PlanRequest(
        city="hangzhou",
        date=DATE,
        hours=2,
        budget_cny=800,
        styles=["tang"],
        must_include=["lingyin_temple"],
        preferences=[PREMIUM_STYLING],
    )
    report = check_feasibility(request, kb)
    assert not report.feasible
    assert "TIME_BELOW_PREMIUM_STYLING" in [reason.code for reason in report.reasons]
    result = run_plan(request, provider=MockProvider(mode="good"), max_repairs=0)
    assert result.status == "infeasible"
