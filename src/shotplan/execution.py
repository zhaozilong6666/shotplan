"""执行策略：同一天，四种应对方式，交付结果不一样。

前面所有模块都假设「方案定下来，出问题再修」。真实的一天不是这样：你 14:52 才发现妆造
超了 20 分钟，此刻要决定**接下来怎么办**，而不是回头重排一张已经过去的时间表。

所以这一层把「策略」当成被测对象，而不是把「方案」当成唯一变量：

- `rigid`：不动。后面的块照原计划开始——现实里就是重叠；
- `react`：只顺延，不砍任何东西。硬约束保住了，但一天可能超时；
- `absorb`：顺延 + 压缩尾段拍摄。用拍摄时长把日子装回去；
- `sacrifice`：顺延 + 放弃后一段拍摄。用内容换可交付。

四种策略在同一份方案、同一个世界里跑同样的随机延误，比的是**交付率与代价**。
这里没有任何「最优策略」的先验答案——`absorb` 和 `sacrifice` 谁更好，取决于世界有多糟、
客户更在乎什么，所以只报数，不推荐。

实现上刻意复用既有算子（`shift_from` / `shorten_block` / `_drop`），不另写一套时间逻辑：
如果执行层和修复层对「顺延」的理解不一致，两边的数字就没法互相解释。
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field, replace
from typing import Any

from .agents.validator import validate
from .domain.constraints import min_shoot_block_minutes
from .domain.models import Plan, PlanRequest, fmt_minutes, to_minutes
from .faults import ClosedWorld, fault_tolerance, substitute_plan
from .knowledge.tools import KnowledgeTools, get_tools
from .recovery import _drop
from .robustness import shift_from, shorten_block

POLICIES = ("rigid", "react", "absorb", "sacrifice")

# 「世界」在这里指延误的分布与相关性，和执行策略正交。
# 客户面对的是哪一种世界，决定了哪一种策略最划算。
EXEC_WORLDS: dict[str, dict[str, Any]] = {
    "default": {"delay_probability": 0.55, "delay_minutes": (5, 30), "correlation": 0.0},
    "mild": {"delay_probability": 0.30, "delay_minutes": (1, 10), "correlation": 0.0},
    "severe": {"delay_probability": 0.70, "delay_minutes": (10, 45), "correlation": 0.5},
    "stormy": {"delay_probability": 0.55, "delay_minutes": (5, 30), "correlation": 1.0},
}
WORLD_LABELS = {
    "default": "默认（55% / 5–30 分 / 独立）",
    "mild": "温和（30% / 1–10 分 / 独立）",
    "severe": "严苛（70% / 10–45 分 / 半相关）",
    "stormy": "坏天（55% / 5–30 分 / 全相关）",
}

# 与 simulation 保持同一组默认假设：两个模块比的是同一类世界，否则数字没法互相参照。
DEFAULT_DELAY_PROBABILITY = 0.55
DEFAULT_DELAY_MINUTES = (5, 30)


@dataclass
class PolicyTally:
    policy: str = ""
    trials: int = 0
    delivered: int = 0  # 硬约束通过，且一块没丢
    degraded: int = 0  # 硬约束通过，但丢了内容
    failed: int = 0
    dropped_total: int = 0
    late_total: int = 0
    shoot_lost_total: int = 0

    @property
    def p_delivered(self) -> float:
        return round(self.delivered / self.trials, 4) if self.trials else 0.0

    @property
    def p_any(self) -> float:
        return round((self.delivered + self.degraded) / self.trials, 4) if self.trials else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "policy": self.policy,
            "trials": self.trials,
            "delivered": self.delivered,
            "degraded": self.degraded,
            "failed": self.failed,
            "p_delivered": self.p_delivered,
            "p_any": self.p_any,
            "dropped_mean": round(self.dropped_total / self.trials, 2) if self.trials else 0.0,
            "late_mean_minutes": round(self.late_total / self.trials, 1) if self.trials else 0.0,
            "shoot_lost_mean": round(self.shoot_lost_total / self.trials, 1) if self.trials else 0.0,
        }


@dataclass
class PolicyReport:
    plan_id: str = ""
    tallies: list[PolicyTally] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def best(self) -> PolicyTally | None:
        return max(self.tallies, key=lambda t: (t.p_delivered, t.p_any), default=None)

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "best": self.best.policy if self.best else None,
            "tallies": [t.to_dict() for t in self.tallies],
            "notes": list(self.notes),
        }


def _replace_venue(work: Plan, closed: str, target: dict[str, Any], tools: KnowledgeTools | None) -> Plan:
    """把用到 ``closed`` 的块换成 ``target``（与 faults._swap 同一口径：只调整场地费）。"""
    slots = list(work.slots)
    for index, slot in enumerate(slots):
        if slot.location_id != closed:
            continue
        old_fee = 0
        if tools is not None:
            old = tools.location(work.city, closed)
            old_fee = int(old["cost_cny"]) if old else 0
        new_fee = int(target["cost_cny"])
        slots[index] = replace(
            slot,
            location_id=target["id"],
            cost_cny=max(0, slot.cost_cny + new_fee - old_fee),
            source_refs=[f"locations.json#{target['id']}"],
        )
    return replace(work, slots=slots)


def _drop_venue(work: Plan, closed: str) -> Plan:
    """整段砍掉去那个地方的部分：闭馆时 `sacrifice` 的选择。

    如果砍完连一个拍摄都不剩，那就不叫「降级交付」，叫「没有方案」——原样返回，
    让它老实失败，而不是交出一份空计划。
    """
    keeps = [
        slot
        for slot in work.slots
        if slot.location_id != closed and not (slot.activity == "travel" and slot.location_id == closed)
    ]
    if not any(slot.activity == "shoot" for slot in keeps):
        return work
    # 引用也要清：闭馆的店还挂在 source_refs 里，方案在「关门的世界」里照样是伪造溯源。
    # 这是同一个坑的第三次——闭馆影响的不只是时间块。
    stale = f"locations.json#{closed}"
    return replace(
        work,
        slots=keeps,
        source_refs=[ref for ref in work.source_refs if ref != stale],
    )


def _retime(plan: Plan, index: int, actual_start: int, new_end: int, policy: str) -> Plan:
    """把这一块**实际**的开始与结束写回去，并按策略调整后面。

    必须写实际开始时间：写计划开始时间会让这一块看起来比现实更早结束，
    和上一块的重叠被抹掉，校验器于是放过一个现实中不可能的一天。
    """
    slots = list(plan.slots)
    slot = slots[index]
    slots[index] = replace(
        slot,
        start=fmt_minutes(min(actual_start, 23 * 60 + 58)),
        end=fmt_minutes(min(new_end, 23 * 60 + 59)),
    )
    plan = replace(plan, slots=slots)
    if policy == "rigid" or index >= len(slots) - 1:
        return plan

    # 后面第一块不能早于这一块结束——这是所有策略的最小共识（现实里你不会穿越）。
    gap = new_end - to_minutes(slots[index + 1].start)
    if gap > 0:
        shifted = shift_from(plan, index, gap)
        plan = shifted if shifted is not None else plan
    return plan


def _pay_the_day(plan: Plan, request: PlanRequest, policy: str) -> Plan:
    """日子装不下了：`absorb` 用拍摄时长、`sacrifice` 用内容把它装回去。"""
    if policy not in ("absorb", "sacrifice"):
        return plan
    floor = min_shoot_block_minutes(request.hours)
    allowed = int(request.hours * 60) + 15  # 与校验器的 MAX_OVERRUN 口径一致
    bounds = [(to_minutes(s.start), to_minutes(s.end)) for s in plan.slots]
    overrun = max(e for _, e in bounds) - min(s for s, _ in bounds) - allowed
    if overrun <= 0:
        return plan

    shoots = [i for i, s in enumerate(plan.slots) if s.activity == "shoot"]
    if not shoots:
        return plan

    if policy == "absorb":
        for index in reversed(shoots):
            trimmed = shorten_block(plan, index, overrun, floor)
            if trimmed is not None:
                return trimmed
        return plan

    # sacrifice：先丢最后一段拍摄（内容最少的一块通常是收尾），丢不动再压缩。
    for index in reversed(shoots):
        dropped = _drop(plan, index)
        if dropped is not None:
            return dropped
    for index in reversed(shoots):
        trimmed = shorten_block(plan, index, overrun, floor)
        if trimmed is not None:
            return trimmed
    return plan


def execute_once(
    plan: Plan,
    request: PlanRequest,
    policy: str,
    rng: random.Random,
    tools: KnowledgeTools | None = None,
    *,
    delay_probability: float = DEFAULT_DELAY_PROBABILITY,
    delay_minutes: tuple[int, int] = DEFAULT_DELAY_MINUTES,
    correlation: float = 0.0,
    closure_probability: float = 0.0,
) -> tuple[str, int, int, int]:
    """跑一天。返回 (结果, 丢了几块, 迟了多少分钟, 少了多少分钟拍摄)。

    ``correlation`` 是「这些延误彼此有多像」：

    - 0 = 每块独立（默认）：妆造超时和拍摄超时是两件不相干的事；
    - 1 = 只有「好天 / 坏天」两种：坏天里所有妆造与拍摄同时拖同样多。

    这不是严谨的 copula，只是一个可以讲清楚的场景模型。真实世界大概在两者之间：
    下雨会让所有转场变慢，但某一次妆造磨蹭是它自己的事。
    """
    work = replace(plan, slots=[replace(s) for s in plan.slots])
    if not work.slots:
        return "failed", 0, 0, 0
    planned = len(work.slots)
    cursor = to_minutes(work.slots[0].start)
    index = 0

    # 闭馆与延误是同一个世界里的两种扰动，所以也由策略来应对：
    # `absorb` 换一家，`sacrifice` 砍掉，`rigid`/`react` 什么都不做（于是撞上
    # `UNKNOWN_LOCATION`——闭馆不是新规则，是知识库少了一条）。
    # 必须把知识库解析出来：`tools` 为 None 时以前会直接跳过闭馆，
    # 于是「闭馆 10%」跑出来 rigid 100%——扰动根本没发生。
    kb = tools if tools is not None else get_tools()
    venues = sorted({s.location_id for s in work.slots if s.activity == "shoot"})
    local_tools: KnowledgeTools | ClosedWorld = kb
    if closure_probability > 0 and venues and rng.random() < closure_probability:
        closed = rng.choice(venues)
        if policy == "absorb":
            # 走 `substitute_plan` 而不是自己拼：替代是否可行、要不要顺延，
            # 已经在那里用真校验器判定过一次。这里只要结果。
            point = next(
                (
                    item
                    for item in fault_tolerance(plan, request, kb).points
                    if item.location_id == closed and item.substitute
                ),
                None,
            )
            if point is not None:
                swapped = substitute_plan(plan, request, point, kb)
                if swapped is not None:
                    work = replace(swapped, slots=[replace(slot) for slot in swapped.slots])
        elif policy == "sacrifice":
            work = _drop_venue(work, closed)
        local_tools = ClosedWorld(kb, closed)
    tools = local_tools  # type: ignore[assignment]
    bad_day_delay = 0
    if correlation > 0 and rng.random() < delay_probability * correlation:
        bad_day_delay = rng.randint(*delay_minutes)

    while index < len(work.slots):
        slot = work.slots[index]
        length = to_minutes(slot.end) - to_minutes(slot.start)
        if slot.activity in ("makeup", "shoot"):
            if bad_day_delay:
                length += bad_day_delay
            elif rng.random() < delay_probability:
                length += rng.randint(*delay_minutes)
        start = max(cursor, to_minutes(slot.start))
        end = start + length
        work = _retime(work, index, start, end, policy)
        # 时钟按「实际发生过的结束时间」推进，而不是回头去读 slots[index]：
        # `_pay_the_day` 可能刚把这一块（或后面某一块）丢掉了，那一块的时间
        # 在现实里仍然发生过，不能被抹掉。
        cursor = end
        work = _pay_the_day(work, request, policy)
        index += 1

    if not work.slots:
        return "failed", planned, 0, 0
    report = validate(work, request, tools)
    bounds = [(to_minutes(s.start), to_minutes(s.end)) for s in work.slots]
    elapsed = max(e for _, e in bounds) - min(s for s, _ in bounds)
    late = max(0, elapsed - int(request.hours * 60))
    dropped = planned - len(work.slots)

    lost = max(0, _shoot_minutes(plan) - _shoot_minutes(work))
    if not report.hard_pass:
        return "failed", dropped, late, lost
    return ("degraded" if dropped else "delivered"), dropped, late, lost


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


def execute(
    plan: Plan,
    request: PlanRequest,
    tools: KnowledgeTools | None = None,
    *,
    trials: int = 100,
    seed: int = 13,
    policies: tuple[str, ...] = POLICIES,
    delay_probability: float = DEFAULT_DELAY_PROBABILITY,
    delay_minutes: tuple[int, int] = DEFAULT_DELAY_MINUTES,
    correlation: float = 0.0,
    closure_probability: float = 0.0,
) -> PolicyReport:
    """同一份方案、同一组随机延误，四种策略各跑一遍。"""
    base = validate(plan, request, tools)
    report = PolicyReport(plan_id=plan.plan_id)
    if not base.hard_pass:
        report.notes.append("基线方案本身未通过硬约束：先修好再比较执行策略")
        return report
    if not plan.slots:
        report.notes.append("空方案：没有可执行的环节")
        return report

    for policy in policies:
        tally = PolicyTally(policy=policy, trials=trials)
        for trial in range(trials):
            # 每个策略用同一串随机数：比的是策略，不是运气。
            rng = random.Random(seed * 100003 + trial)
            outcome, dropped, late, lost = execute_once(
                plan,
                request,
                policy,
                rng,
                tools,
                delay_probability=delay_probability,
                delay_minutes=delay_minutes,
                correlation=correlation,
                closure_probability=closure_probability,
            )
            setattr(tally, outcome, getattr(tally, outcome) + 1)
            tally.dropped_total += dropped
            tally.late_total += late
            tally.shoot_lost_total += lost
        report.tallies.append(tally)

    report.notes.append("四种策略用同一串随机数：比的是策略，不是运气")
    report.notes.append("`rigid` 的现实含义是「后面的块照旧开始」，所以在有延误的一天里它必然重叠")
    return report


def format_policies(report: PolicyReport) -> str:
    """表格：同一天，四种应对方式。"""
    if not report.tallies:
        return "\n".join(f"  注意：{note}" for note in report.notes) or "  （没有可比较的策略）"
    lines = ["", "执行策略：同一天，四种应对方式（同一串随机延误）", "-" * 88]
    lines.append(
        f"  {'策略':<12} {'完好交付':>8} {'还能用':>8} {'丢块/天':>8} {'丢失拍摄分/天':>14}"
    )
    best = report.best
    for tally in report.tallies:
        flag = "★" if tally is best else " "
        lines.append(
            f"{flag} {tally.policy:<12} {tally.p_delivered:>8.1%} {tally.p_any:>8.1%} "
            f"{tally.to_dict()['dropped_mean']:>8.2f} {tally.to_dict()['shoot_lost_mean']:>14.1f}"
        )
    lines.append("-" * 88)
    for note in report.notes:
        lines.append(f"  注意：{note}")
    return "\n".join(lines)
