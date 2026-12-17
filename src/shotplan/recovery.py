"""The other half of "robust": not absorbing the delay, surviving it.

``robustness.py`` measures the delay a plan absorbs **without being changed**.
That number is honest and it is also the pessimistic one: a packed schedule
scores zero there and still has twenty minutes of runway if someone is allowed
to re-plan. Reporting only the first number makes every plan look equally
fragile, which is the same failure as reporting only the average.

This module measures the second number. Same perturbation, same validator, one
extra question: after the delay, is there a repair that brings the plan back
under every hard rule? The answer is the largest delay with a repair, the repair
that achieves it, and what that repair costs in shooting minutes and score.

Deliberately excluded from the repair set: shortening the block that overran.
If the make-up ran long, the make-up is not a knob -- treating it as one would
let the schedule "recover" from a delay it never actually absorbed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from dataclasses import replace as _replace
from math import inf
from typing import Any

from .agents.validator import validate
from .domain.constraints import min_shoot_block_minutes
from .domain.models import Plan, PlanRequest, to_minutes
from .knowledge.tools import KnowledgeTools
from .robustness import (
    CHANNEL_OVERTIME,
    absorb_into_block,
    fragility,
    perturb,
    shift_from,
    shorten_block,
)

# Above this the question stops being "can we recover" and becomes "write a new
# plan". Reported as a cap rather than silently treated as unrecoverable.
#
# 60 -> 120 when the repair set learned to *give something up*: sliding and
# trimming keep every block, dropping one does not, and only dropping gets you
# past roughly an hour. A horizon that stops before the last repair is available
# would report "unrecoverable" for a case that has an answer.
DEFAULT_HORIZON = 120


@dataclass(frozen=True)
class Recovery:
    """One fragile point, before and after allowing a repair."""

    slot_index: int
    label: str
    frozen: float
    repairable: float
    action: str = ""
    shoot_minutes_lost: int = 0
    score_delta: float = 0.0
    # 上界：允许任意删减后续环节时，这块延误最多能救到多久。见 repair_upper_bound。
    bound: float = 0.0

    @property
    def gain(self) -> float:
        if self.repairable == inf:
            return inf
        return max(0.0, self.repairable - self.frozen)

    def to_dict(self) -> dict[str, Any]:
        return {
            "slot_index": self.slot_index,
            "label": self.label,
            "frozen": None if self.frozen == inf else round(self.frozen, 2),
            "repairable": None if self.repairable == inf else round(self.repairable, 2),
            "gain": None if self.gain == inf else round(self.gain, 2),
            "action": self.action,
            "shoot_minutes_lost": self.shoot_minutes_lost,
            "score_delta": round(self.score_delta, 4),
            "bound": round(self.bound, 1),
        }


@dataclass
class RecoveryReport:
    plan_id: str = ""
    hard_pass: bool = True
    radius: float = 0.0
    repairable_radius: float = 0.0
    worst: Recovery | None = None
    points: list[Recovery] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def improved(self) -> list[Recovery]:
        return [p for p in self.points if p.gain > 0]

    @property
    def gain_median(self) -> float:
        gains = sorted(p.gain for p in self.improved)
        if not gains:
            return 0.0
        middle = len(gains) // 2
        if len(gains) % 2:
            return float(gains[middle])
        return round((gains[middle - 1] + gains[middle]) / 2, 2)

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "hard_pass": self.hard_pass,
            "radius": None if self.radius == inf else round(self.radius, 2),
            "repairable_radius": (
                None if self.repairable_radius == inf else round(self.repairable_radius, 2)
            ),
            "worst": self.worst.to_dict() if self.worst else None,
            "point_count": len(self.points),
            "improved_count": len(self.improved),
            "gain_median": round(self.gain_median, 2),
            "points": [p.to_dict() for p in self.points],
            "notes": list(self.notes),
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


def _next_shoot(plan: Plan, index: int) -> int | None:
    return next(
        (j for j in range(index + 1, len(plan.slots)) if plan.slots[j].activity == "shoot"),
        None,
    )


def _drop(plan: Plan, index: int) -> Plan | None:
    """放弃一块拍摄：保大放小，是延误超出时间手段之后的最后一招。

    只在还有别的拍摄块时可用——把最后一块拍摄也删掉，方案就不再是方案了。
    必去地点由校验器把关：删掉了它，MISSING_REQUIRED_LOCATION 会直接拒绝。
    """
    shoots = [i for i, s in enumerate(plan.slots) if s.activity == "shoot"]
    if index not in shoots or len(shoots) <= 1:
        return None
    slots = [slot for position, slot in enumerate(plan.slots) if position != index]
    return _replace(plan, slots=slots)


def _repairs(
    plan: Plan,
    request: PlanRequest,
    index: int,
    delta: int,
) -> list[tuple[str, Plan]]:
    """Repairs worth trying after block ``index`` overran by ``delta``.

    Ordered cheapest-first in the sense that matters to the client: pushing the
    rest of the day costs no shooting time, cutting a shoot costs quality. The
    overrunning block itself is never touched -- see the module docstring.

    The compound option (push everything, then cut the tail) is what actually
    buys headroom: pushing alone spends the booking's grace and pushing often
    cannot be afforded at all, while cutting the tail pays for the push with
    shooting minutes. Without it the answer collapses to the grace period.
    """
    floor = min_shoot_block_minutes(request.hours)
    out: list[tuple[str, Plan]] = []
    shifted = shift_from(plan, index, delta)
    if shifted is not None:
        out.append(("顺延后续行程", shifted))

    nxt = _next_shoot(plan, index)
    if nxt is not None:
        # Absorb the delay *into* the next shoot: it starts later and still ends
        # on its original clock, so the overrun is paid for out of that block's
        # own minutes and the rest of the day is untouched. The old version only
        # pulled the next block's ``end`` earlier, which left its ``start`` in
        # place -- the overlap with the delayed block survived, so the candidate
        # was offered 13506 times across the offline suite and validated 0.
        absorbed = absorb_into_block(plan, index, nxt, delta, floor)
        if absorbed is not None:
            out.append(("压缩下一段拍摄", absorbed))

    last = len(plan.slots) - 1
    # `last` may be the very same block as `nxt`; excluding it there was why a
    # shoot overrun stalled at the grace period instead of reaching the floor.
    if shifted is not None and last > index and plan.slots[last].activity == "shoot":
        paid = shorten_block(shifted, last, delta, floor)
        if paid is not None:
            out.append(("顺延并压缩收尾拍摄", paid))

    # Last resort, and the most expensive: give up a shoot. Tried only after the
    # time-based repairs fail, because "we kept the schedule together" is worth
    # more than "we kept both locations" -- until it isn't.
    target = _next_shoot(plan, index) if nxt is not None else None
    if target is not None:
        dropped = _drop(shifted if shifted is not None else plan, target)
        if dropped is not None:
            out.append(("放弃后一段拍摄", dropped))
    return out


def recovery_headroom(
    plan: Plan,
    request: PlanRequest,
    tools: KnowledgeTools | None = None,
    *,
    horizon: int = DEFAULT_HORIZON,
) -> RecoveryReport:
    """Largest delay at each boundary that a repair can still bring back."""
    base = validate(plan, request, tools)
    report = RecoveryReport(plan_id=plan.plan_id, hard_pass=base.hard_pass)
    if not base.hard_pass:
        report.notes.append("基线方案本身未通过硬约束：先修好再谈可修复性")
        return report
    if not plan.slots:
        report.notes.append("空方案：没有可扰动的环节")
        return report

    frozen = fragility(plan, request, tools, certify=False)
    report.radius = frozen.radius_minutes
    best_overall: Recovery | None = None

    for point in frozen.points:
        if point.channel != CHANNEL_OVERTIME or point.slot_index is None:
            continue
        index = point.slot_index
        label = point.label
        reachable = point.limit
        action = ""
        cost = 0
        delta_score = 0.0

        start = int(point.limit) + 1
        if start <= horizon:
            for delay in range(start, horizon + 1):
                delayed = perturb(plan, CHANNEL_OVERTIME, delay, index)
                saved = None
                for name, candidate in _repairs(delayed, request, index, delay):
                    validation = validate(candidate, request, tools)
                    if validation.hard_pass:
                        saved = (name, candidate, validation)
                        break
                if saved is None:
                    break
                name, candidate, validation = saved
                reachable = delay
                action = name
                # Measured against the delayed schedule, not the original: the
                # overrun itself already added minutes, and counting it as a
                # saving would report a cost of -15 for a repair that cost 0.
                cost = _shoot_minutes(delayed) - _shoot_minutes(candidate)
                delta_score = validation.score - base.score

        record = Recovery(
            slot_index=index,
            label=label,
            frozen=point.limit,
            repairable=reachable,
            action=action,
            shoot_minutes_lost=cost,
            score_delta=delta_score,
            bound=repair_upper_bound(plan, request, index, tools),
        )
        report.points.append(record)
        if best_overall is None or record.repairable < best_overall.repairable:
            best_overall = record

    report.worst = best_overall
    report.repairable_radius = best_overall.repairable if best_overall else 0.0
    if report.points and report.radius <= 0 < report.repairable_radius:
        report.notes.append(
            "不重排扛不住，但允许重排就能扛：这两个数必须分开报，否则「稳」是含糊的"
        )
    if any(p.shoot_minutes_lost > 0 for p in report.points):
        report.notes.append("修复的代价是拍摄时长，不是放宽规则——每一次恢复都记了少了多少分钟")
    structural = [p for p in report.points if p.bound > p.repairable]
    if structural:
        worst = min(structural, key=lambda p: (p.repairable / p.bound) if p.bound else 1.0)
        report.notes.append(
            f"结构的价格：{worst.label} 保住行程能扛 {worst.repairable:g} 分钟，"
            f"允许删掉后半段则能扛 {worst.bound:g} 分钟——差额买的是「行程不被改写」"
        )
    if any("放弃" in p.action for p in report.points):
        # 这条不是修复的胜利，是评分器的缺口：丢掉一个拍摄点几乎没有分数代价，
        # 所以「放弃」在分数上看起来比「压缩」还划算。必须写出来，否则报表会
        # 暗示「少去一个地方」是个免费的好主意。
        report.notes.append(
            "有一档修复是「放弃拍摄」：分数模型几乎不惩罚少拍一个地点，"
            "所以它在得分上看起来比压缩更划算——这是打分器的已知缺口，不是修复的胜利"
        )
    return report


def repair_upper_bound(
    plan: Plan,
    request: PlanRequest,
    index: int,
    tools: KnowledgeTools | None = None,
) -> float:
    """这一块延误，**理论上**最远能救到多少分钟。

    修复算子只有三档，任何「我们的修复是不是不够好」的说法都需要一个参照物。这里给一个
    上界：假设可以任意删减后续环节（只受校验器真正的约束限制——至少一个拍摄、必去地点要在），
    并且每块都压到它的下限，那么这一天最早能在什么时候结束。

    上界必然宽松：它允许删掉必须保留的转场、允许每块都压到地板。所以它只能用来回答
    「我们的修复用到了上界的百分之几」，不能当成「可修复余量」本身。
    """
    from itertools import combinations

    from .domain.constraints import MAX_OVERRUN_MINUTES, MIN_TRANSFER_MINUTES, min_shoot_block_minutes

    if not plan.slots or index < 0 or index >= len(plan.slots):
        return 0.0
    bounds = []
    for slot in plan.slots:
        try:
            bounds.append((to_minutes(slot.start), to_minutes(slot.end)))
        except ValueError:
            return 0.0

    day_start = min(s for s, _ in bounds)
    allowed = int(request.hours * 60) + MAX_OVERRUN_MINUTES
    _start_k, end_k = bounds[index]

    prefix = plan.slots[: index + 1]
    suffix = plan.slots[index + 1 :]
    required = {str(item).strip().lower() for item in request.must_include if str(item).strip()}
    floor = min_shoot_block_minutes(request.hours)

    def minimal_span(kept: list[Any]) -> float:
        """把这一组保留下来时的最短跨度（每块压到下限 + 跨地点转场）。"""
        total = 0.0
        previous_shoot: Any = None
        for slot in kept:
            if slot.activity == "shoot":
                total += floor
                if previous_shoot is not None and previous_shoot.location_id != slot.location_id:
                    total += MIN_TRANSFER_MINUTES
                previous_shoot = slot
            elif slot.activity == "travel":
                total += max(0, to_minutes(slot.end) - to_minutes(slot.start))
            elif slot.activity == "makeup":
                total += to_minutes(slot.end) - to_minutes(slot.start)
        return total

    # 穷举后续块的所有子集（2^n，n 为后续块数）：比写一个更聪明的剪枝更不容易错。
    best = inf
    for size in range(len(suffix) + 1):
        for kept in combinations(suffix, size):
            kept_list = list(kept)
            have_shoot = any(s.activity == "shoot" for s in prefix) or any(
                s.activity == "shoot" for s in kept_list
            )
            if not have_shoot:
                continue
            locations = {s.location_id for s in prefix} | {s.location_id for s in kept_list}
            if required and not required <= locations:
                continue
            span = (end_k - day_start) + minimal_span(kept_list)
            # 延误只加在 index 这一块上，所以后缀的最短跨度就是 kept 的下限和。
            best = min(best, span)
    if best == inf:
        return 0.0
    return max(0.0, float(allowed - best))


def replay_recovery(
    plan: Plan,
    request: PlanRequest,
    recovery: Recovery,
    tools: KnowledgeTools | None = None,
    *,
    delay: int | None = None,
) -> Plan | None:
    """Rebuild the repaired plan at ``delay`` (default: the reported maximum).

    Same contract as the radius witnesses and the closure substitutes: a claim
    that cannot be re-executed is not evidence. Returns None when no repair
    survives, which is also how a caller detects stale reports.
    """
    d = int(recovery.repairable if delay is None else delay)
    if d <= recovery.frozen:
        return None
    delayed = perturb(plan, CHANNEL_OVERTIME, d, recovery.slot_index)
    for _, candidate in _repairs(delayed, request, recovery.slot_index, d):
        if validate(candidate, request, tools).hard_pass:
            return candidate
    return None


def format_recovery(report: RecoveryReport) -> str:
    """Human-readable block: what it takes to survive, not just whether it survives."""

    def minutes(value: float) -> str:
        return "∞" if value == inf else f"{value:g} 分"

    if not report.points:
        return "\n".join(f"  注意：{note}" for note in report.notes) or "  （没有可评估的环节）"
    lines = ["", "可修复余量：延误之后还能不能救回来", "-" * 88]
    lines.append(
        f"  最弱环节：不重排 {minutes(report.radius)}  →  允许重排 {minutes(report.repairable_radius)}"
    )
    if report.improved:
        # The headline is the minimum, which is right for a guarantee; the
        # distribution is what stops it from reading like "repair buys nothing".
        lines.append(
            f"  可改善环节 {len(report.improved)}/{len(report.points)}，"
            f"提升中位数 {report.gain_median:g} 分"
        )
    for point in sorted(report.points, key=lambda p: (p.repairable, p.slot_index)):
        if point.gain <= 0:
            verdict = "修复换不回更多" if point.frozen > 0 else "修复也救不回"
            lines.append(f"  ✗ {point.label:<28} {minutes(point.frozen)}（{verdict}）")
            continue
        detail = f"+{point.action or '重排'}"
        if point.shoot_minutes_lost:
            detail += f"，少拍 {point.shoot_minutes_lost} 分"
        if point.score_delta:
            detail += f"，得分 {point.score_delta:+.3f}"
        bound = f"，上界 {point.bound:g} 分" if point.bound > point.repairable else ""
        lines.append(
            f"  ✓ {point.label:<28} {minutes(point.frozen)} → {minutes(point.repairable)}  "
            f"（{detail}{bound}）"
        )
    lines.append("-" * 88)
    for note in report.notes:
        lines.append(f"  注意：{note}")
    return "\n".join(lines)
