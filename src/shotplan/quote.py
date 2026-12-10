"""客户只问一句：我该怎么办。

这一问题有四个可能的答案，而且它们必须**在同一个世界里量**才能比较：

1. 什么都不动（`rigid`）；
2. 方案不动、只改当天的应对方式（`absorb`：顺延 + 压缩）；
3. 砍拍摄换容错，再按 `absorb` 执行；
4. 多订留白换容错，再按 `absorb` 执行。

这里是唯一一个同时用到除了 `faults` 以外所有模块的地方：`robustify` 造第三条路，
`booking` 造第四条路，`execute` 给四条路同一个世界的评价。

**为什么不用 `simulation` 来比较**：`simulation` 的世界是「一天一次延误 + 事后一次性修复」，
`execution` 的世界是「每块独立延误 + 边执行边应对」。两张表放在一起会让人以为可以横向比，
而它们说的不是同一件事。所以这一层统一用 `execution` 的世界，宁可比得粗糙，也要比得成立。

`faults`（闭馆）没有进这张表：它需要「替代方案」这一整套逻辑，混进来会让「同一份方案」这个
前提失效。闭馆的结论单独看 `python -m shotplan.cli fragility`。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .booking import booking_for, pad_gaps
from .domain.models import Plan, PlanRequest
from .execution import EXEC_WORLDS, WORLD_LABELS, execute
from .knowledge.tools import KnowledgeTools
from .robustness import fragility, robustify

DEFAULT_TARGET = 5


@dataclass(frozen=True)
class Option:
    """一种「怎么办」，连同它的价格与交付率。"""

    name: str
    policy: str
    p_delivered: float
    radius: float
    extra_booking_minutes: int = 0
    shoot_minutes_lost: int = 0
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "policy": self.policy,
            "p_delivered": round(self.p_delivered, 4),
            "radius": None if self.radius == float("inf") else round(self.radius, 2),
            "extra_booking_minutes": self.extra_booking_minutes,
            "shoot_minutes_lost": self.shoot_minutes_lost,
            "note": self.note,
        }


def _shoot_minutes(plan: Plan) -> int:
    total = 0
    for slot in plan.slots:
        if slot.activity != "shoot":
            continue
        try:
            total += slot.minutes()
        except ValueError:
            continue
    return total


def _p_delivered(
    plan: Plan,
    request: PlanRequest,
    policy: str,
    world: str,
    trials: int,
    seed: int,
    tools: KnowledgeTools | None,
) -> float:
    params = EXEC_WORLDS[world]
    report = execute(
        plan,
        request,
        tools,
        trials=trials,
        seed=seed,
        policies=(policy,),
        delay_probability=params["delay_probability"],
        delay_minutes=params["delay_minutes"],
        correlation=params["correlation"],
    )
    return report.tallies[0].p_delivered if report.tallies else 0.0


def recommend(
    plan: Plan,
    request: PlanRequest,
    tools: KnowledgeTools | None = None,
    *,
    world: str = "default",
    trials: int = 100,
    seed: int = 13,
    target: int = DEFAULT_TARGET,
) -> list[Option]:
    """把四条路摆在一起，全部用同一个世界评价。"""
    options: list[Option] = [
        Option(
            name="什么都不动",
            policy="rigid",
            p_delivered=_p_delivered(plan, request, "rigid", world, trials, seed, tools),
            radius=fragility(plan, request, tools, certify=False).radius_minutes,
            note="方案与应对都不动：最省，也最脆",
        ),
        Option(
            name="只改应对方式（顺延+压缩）",
            policy="absorb",
            p_delivered=_p_delivered(plan, request, "absorb", world, trials, seed, tools),
            radius=fragility(plan, request, tools, certify=False).radius_minutes,
            note="一分钱不花，只改当天怎么处理延误",
        ),
    ]

    cut = robustify(plan, request, target, tools)
    # robustify returns the plan untouched when it already clears the target;
    # offering "砍拍摄换容错" for a plan that was never cut would be a phantom
    # option advertising headroom the quote does not actually buy.
    if cut is not None and cut.slots != plan.slots:
        options.append(
            Option(
                name=f"砍拍摄换 {target} 分钟容错",
                policy="absorb",
                p_delivered=_p_delivered(cut, request, "absorb", world, trials, seed, tools),
                radius=fragility(cut, request, tools, certify=False).radius_minutes,
                shoot_minutes_lost=_shoot_minutes(plan) - _shoot_minutes(cut),
                note="花的是修复要用的余量",
            )
        )

    quote = booking_for(plan, request, target)
    padded = pad_gaps(plan, target)
    if padded is not None and quote.achievable:
        longer = type(request)(**{**request.__dict__, "hours": quote.required_hours})
        options.append(
            Option(
                name=f"多订留白换 {target} 分钟容错",
                policy="absorb",
                p_delivered=_p_delivered(padded, longer, "absorb", world, trials, seed, tools),
                radius=fragility(padded, longer, tools, certify=False).radius_minutes,
                extra_booking_minutes=quote.added_minutes,
                note="花的是钱（更长的预约），不动内容",
            )
        )
    return options


def format_recommendation(options: list[Option], world: str) -> str:
    """客户视角的一张表：每条路的价钱和交付率，全部同一个世界。"""
    if not options:
        return "（没有可比较的方案）"
    lines = ["", f"怎么办：四条路的价钱与交付率（世界：{WORLD_LABELS[world]}）", "-" * 96]
    lines.append(f"  {'选项':<30} {'应对':<8} {'交付率':>8}  {'代价':<18} 说明")
    best = max(options, key=lambda o: o.p_delivered)
    for option in options:
        if option.extra_booking_minutes:
            price = f"多订 {option.extra_booking_minutes} 分钟"
        elif option.shoot_minutes_lost:
            price = f"少拍 {option.shoot_minutes_lost} 分钟"
        else:
            price = "——"
        flag = "★" if option is best else " "
        lines.append(
            f"{flag} {option.name:<30} {option.policy:<8} {option.p_delivered:>7.1%}  "
            f"{price:<18} {option.note}"
        )
    lines.append("-" * 96)
    lines.append(f"  交付率最高的是「{best.name}」。四条路在同一个世界里量，价格写在上面。")
    lines.append("  闭馆（无替代）没有算进这张表：那要看 `fragility` 的单点故障一节。")
    return "\n".join(lines)
