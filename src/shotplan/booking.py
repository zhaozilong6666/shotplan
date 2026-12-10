"""容错不是只能靠少拍买到，它也可以靠时间买到。

`robustness.py` 的代价曲线换的是拍摄时长：不动预约，砍拍摄来换余量。
但客户手里还有另一个旋钮——**预约多长**。延长预约不需要砍任何一块，
只要明确留白，同样的方案就能吸收更多延误。

这个模块把第二个旋钮标价：给定目标半径 δ，需要把预约延长到几小时几分，
一分钟拍摄时长都不用少。两个旋钮合起来才是完整的前沿：
「少拍」和「多订」是两种不同的支付方式，客户应该看得见汇率再选。

方法上没有任何模型：把每个衔接处的 gap 补足到 δ，后面的块整体顺延，
算出新的总跨度，再用真校验器在「新预约时长」下复核。分数掉的只是黄金光线
（软约束），硬约束一条都不该破——如果破了，说明这个 δ 买不到，如实返回不可达。
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from math import ceil
from typing import Any

from .agents.validator import validate
from .domain.models import Plan, PlanRequest, fmt_minutes, to_minutes
from .knowledge.tools import KnowledgeTools

# 预约按半小时报价：算出 6 小时 07 分没有意义，客户能订的是 6 小时 30 分。
BOOKING_ROUNDING_MINUTES = 30
MAX_BOOKING_HOURS = 12.0


@dataclass(frozen=True)
class BookingOption:
    """买 δ 分钟容错，需要把预约延长到多久。"""

    target: int
    achievable: bool
    required_hours: float = 0.0
    added_minutes: int = 0
    score: float = 0.0
    hard_pass: bool = False
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "achievable": self.achievable,
            "required_hours": self.required_hours,
            "added_minutes": self.added_minutes,
            "score": round(self.score, 4),
            "hard_pass": self.hard_pass,
            "note": self.note,
        }


@dataclass
class BookingReport:
    plan_id: str = ""
    current_hours: float = 0.0
    elapsed_minutes: int = 0
    points: list[BookingOption] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def max_target(self) -> int:
        reached = [p.target for p in self.points if p.achievable]
        return max(reached) if reached else 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "current_hours": self.current_hours,
            "elapsed_minutes": self.elapsed_minutes,
            "max_target": self.max_target,
            "points": [p.to_dict() for p in self.points],
            "notes": list(self.notes),
        }


def _bounds(plan: Plan) -> list[tuple[int, int]] | None:
    """(start, end) minutes per slot, or None when a time cannot be read.

    A malformed plan must not be priced. Silently substituting (0, 0) used to
    make `booking_for` quote a confident "延长预约即可" for a plan whose times
    it had just failed to read.
    """
    out: list[tuple[int, int]] = []
    for slot in plan.slots:
        try:
            out.append((to_minutes(slot.start), to_minutes(slot.end)))
        except ValueError:
            return None
    return out


LAST_MINUTE = 23 * 60 + 59


def pad_gaps(plan: Plan, delta: int) -> Plan | None:
    """把每个衔接处的空隙补到至少 ``delta``，后面的块整体顺延。

    纯函数：只在时间上留白，不动地点、费用与引用。硬约束若因此被破，
    那是「这个 δ 买不到」，不是「顺手改坏」。

    返回 ``None`` 的情况有两种，都必须由调用方处理而不是静默降级：

    - 时间读不出来（方案本身已经畸形）；
    - 补完之后越过了午夜——这个承诺在这一天里做不到。
    """
    for slot in plan.slots:
        try:
            to_minutes(slot.start)
            to_minutes(slot.end)
        except ValueError:
            return None
    # 按时间排序而不是按索引：校验器只在 headroom 的基线里强制有序，
    # 直接调用本函数传入乱序槽位时，顺延必须跟时间走，否则会把后面的
    # 块往回推，产出一个"成功返回"的坏方案。
    slots = sorted(plan.slots, key=lambda slot: to_minutes(slot.start))
    for index in range(len(slots) - 1):
        gap = to_minutes(slots[index + 1].start) - to_minutes(slots[index].end)
        need = max(0, delta - gap)
        if not need:
            continue
        for later in range(index + 1, len(slots)):
            slot = slots[later]
            start_total = to_minutes(slot.start) + need
            end_total = to_minutes(slot.end) + need
            if end_total > LAST_MINUTE:
                return None
            slots[later] = replace(slot, start=fmt_minutes(start_total), end=fmt_minutes(end_total))
    return replace(plan, slots=slots)


def booking_for(plan: Plan, request: PlanRequest, target: int) -> BookingOption:
    """买 ``target`` 分钟容错要订多久；算不出来就说买不到，不猜。"""
    bounds = _bounds(plan)
    if bounds is None:
        return BookingOption(
            target=target, achievable=False, note="方案里有读不出来的时间，无法报价"
        )
    if not bounds:
        return BookingOption(target=target, achievable=False, note="空方案")

    elapsed = max(e for _, e in bounds) - min(s for s, _ in bounds)
    # 每个衔接都要 δ，所以要补的是「不足 δ 的那些」之和；补完总跨度就多这么多。
    deficits = sum(
        max(0, target - (bounds[index + 1][0] - bounds[index][1]))
        for index in range(len(bounds) - 1)
    )
    raw = elapsed + deficits
    rounded = ceil(raw / BOOKING_ROUNDING_MINUTES) * BOOKING_ROUNDING_MINUTES / 60
    required_hours = max(request.hours, rounded)
    if required_hours > MAX_BOOKING_HOURS:
        return BookingOption(
            target=target,
            achievable=False,
            required_hours=required_hours,
            note=f"需要 {required_hours:.2f} 小时，超出单日上限 {MAX_BOOKING_HOURS:g} 小时",
        )
    # 12 小时上限过了也不代表买得到：留白可能跨过午夜。headroom 事后会
    # 用真校验器复核，但 booking_for 是公开 API，单独调用时必须同样诚实。
    if pad_gaps(plan, target) is None:
        return BookingOption(
            target=target,
            achievable=False,
            required_hours=required_hours,
            note="留白会跨过午夜，这一天装不下",
        )
    return BookingOption(
        target=target,
        achievable=True,
        required_hours=required_hours,
        added_minutes=int(round((required_hours - request.hours) * 60)),
        note="延长预约即可，不用砍拍摄",
    )


def booking_headroom(
    plan: Plan,
    request: PlanRequest,
    tools: KnowledgeTools | None = None,
    *,
    targets: tuple[int, ...] = (5, 10, 15, 20, 30),
) -> BookingReport:
    """每个目标半径的「时间报价」，并用真校验器复核。"""
    bounds = _bounds(plan)
    elapsed = (max(e for _, e in bounds) - min(s for s, _ in bounds)) if bounds else 0
    report = BookingReport(
        plan_id=plan.plan_id, current_hours=request.hours, elapsed_minutes=elapsed
    )
    if not plan.slots:
        report.notes.append("空方案：没有可延长的环节")
        return report

    base = validate(plan, request, tools)
    if not base.hard_pass:
        report.notes.append("基线方案本身未通过硬约束：先修好再谈预约报价")
        return report

    for target in targets:
        option = booking_for(plan, request, target)
        if not option.achievable:
            report.points.append(option)
            continue
        padded = pad_gaps(plan, target)
        if padded is None:
            report.points.append(
                replace(option, achievable=False, hard_pass=False, note="留白会跨过午夜，这一天装不下")
            )
            continue
        validation = validate(padded, replace(request, hours=option.required_hours), tools)
        report.points.append(
            replace(
                option,
                score=validation.score,
                hard_pass=validation.hard_pass,
                achievable=validation.hard_pass,
                note=option.note if validation.hard_pass else "延长后仍破硬约束",
            )
        )

    if report.points and all(p.achievable for p in report.points):
        report.notes.append("在这批目标内，容错可以完全用时间买到，不需要牺牲拍摄时长")
    if any(p.added_minutes == 0 and p.achievable for p in report.points):
        report.notes.append("部分半径在当前预约内就买得到：那部分余量是白送的")
    return report


def format_booking(report: BookingReport) -> str:
    """表格：每分钟容错的价格，用时间结算。"""
    if not report.points:
        return "\n".join(f"  注意：{note}" for note in report.notes) or "  （没有可报价的目标）"
    lines = ["", "时间报价：不砍拍摄，容错要花多少预约时长", "-" * 88]
    lines.append(
        f"  当前预约 {report.current_hours:g} 小时，方案跨度 {report.elapsed_minutes} 分钟"
    )
    for option in report.points:
        if not option.achievable:
            lines.append(f"  ✗ {option.target:>2} 分钟容错 —— 买不到（{option.note}）")
            continue
        delta = f"+{option.added_minutes} 分" if option.added_minutes else "已包含"
        lines.append(
            f"  ✓ {option.target:>2} 分钟容错 → 订 {option.required_hours:g} 小时"
            f"（{delta}），得分 {option.score:.3f}"
        )
    lines.append("-" * 88)
    for note in report.notes:
        lines.append(f"  注意：{note}")
    return "\n".join(lines)
