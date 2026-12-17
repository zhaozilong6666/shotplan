"""The repair loop, written against the IR instead of against travel.

`recovery.py` answers "how late can this block run and still be repaired", but it
answers it for photo shoots: it filters ``slot.activity == "shoot"``, it charges
every repair in shooting minutes, and its floor comes from
``min_shoot_block_minutes``. None of that survives a room booking, where the
currency is people and teardown rather than minutes of shooting.

This module is the same loop with the three travel-specific facts lifted out:

    what counts as the object being protected   -> ``targets``
    which actions a delay actually disturbs     -> ``successors``
    what a repair costs                         -> ``cost``

Everything else -- the incremental search, the cheapest-first ordering, the
refusal to touch the block that overran -- is shared. The travel side keeps
``recovery.py`` untouched; the cross-domain lab runs both and compares the
frozen radius, so "shared" is a measurement rather than a claim.

Two invariants carried over deliberately, because they were expensive to learn:

* **The overrunning action is never a knob.** If the meeting itself ran long,
  shortening the meeting is not a repair -- it erases the very disturbance being
  repaired. Only what comes after it may move.
* **The search is incremental, not bisected.** Failure sets in real domains are
  not monotone (a longer delay can land in a gap between two bookings), so a
  bisection reports an upper bound that is silently wrong. ``horizon`` caps the
  search and the cap is reported as a cap.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from ..domain.models import ValidationReport
from .model import Interval, PlanIR

DEFAULT_HORIZON = 120

# Below this an action stops being the thing the domain promised to deliver.
DEFAULT_FLOOR = 30

Verifier = Callable[[PlanIR], ValidationReport]
Successors = Callable[[PlanIR, int], Sequence[int]]
Gap = Callable[[PlanIR, int, int], int]


def _no_gap(ir: PlanIR, before: int, after: int) -> int:
    """Default: actions may touch. True for travel, where the transfer buffer is
    already inside the interval -- the validator would reject an illegal
    adjacency anyway, so this only decides how optimistic a candidate is."""
    return 0


@dataclass(frozen=True)
class RepairCandidate:
    """One way to bring a delayed IR back under every hard rule."""

    name: str
    ir: PlanIR
    cost: int = 0
    lost: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "cost": self.cost, "lost": list(self.lost)}


@dataclass
class RepairPoint:
    """One delayed action: how far it absorbs, how far it recovers."""

    action_id: str
    label: str
    frozen: float = 0.0
    repairable: float = 0.0
    action: str = ""
    cost: int = 0
    capped: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "action_id": self.action_id,
            "label": self.label,
            "frozen": round(self.frozen, 2),
            "repairable": round(self.repairable, 2),
            "action": self.action,
            "cost": self.cost,
            "capped": self.capped,
        }


@dataclass
class RepairReport:
    domain: str = ""
    radius: float = 0.0
    repairable_radius: float = 0.0
    points: list[RepairPoint] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def worst(self) -> RepairPoint | None:
        return min(self.points, key=lambda p: p.repairable, default=None)

    def to_dict(self) -> dict[str, Any]:
        return {
            "domain": self.domain,
            "radius": round(self.radius, 2),
            "repairable_radius": round(self.repairable_radius, 2),
            "points": [p.to_dict() for p in self.points],
            "notes": list(self.notes),
        }


def _all_successors(ir: PlanIR, index: int) -> Sequence[int]:
    """Travel semantics: a delay pushes everything that comes after it."""
    return range(index + 1, len(ir.actions))


def _same_room_successors(ir: PlanIR, index: int) -> Sequence[int]:
    """Meeting semantics: only later bookings in the same room and date move.

    A different room at the same time is not a conflict, so pushing it would
    invent a constraint the domain does not have -- and then "repair" a problem
    that never existed.
    """
    action = ir.actions[index]
    room = action.resource_ids[0] if action.resource_ids else ""
    date = str(action.attributes.get("date", ""))
    out: list[int] = []
    for position in range(index + 1, len(ir.actions)):
        other = ir.actions[position]
        other_room = other.resource_ids[0] if other.resource_ids else ""
        if other_room == room and str(other.attributes.get("date", "")) == date:
            out.append(position)
    return out


def _shift(ir: PlanIR, index: int, successors: Iterable[int], delta: int) -> PlanIR | None:
    """Move the disturbed actions later by ``delta``; None if the day runs out."""
    moves = set(successors)
    actions = list(ir.actions)
    for position in moves:
        action = actions[position]
        start = action.interval.start_min + delta
        end = action.interval.end_min + delta
        try:
            actions[position] = replace(action, interval=Interval(start, end))
        except ValueError:
            return None
    return replace(ir, actions=actions)


def _absorb(
    ir: PlanIR,
    index: int,
    successors: Sequence[int],
    delta: int,
    floor: int,
    gap: Gap = _no_gap,
) -> PlanIR | None:
    """Pay for the overrun out of the next disturbed action's own minutes.

    It starts later and still ends on its original clock, so the rest of the day
    never moves. This is the operator that actually buys headroom: shifting
    alone spends whatever grace exists, and shifting often cannot be afforded.

    ``gap`` is the slack the domain needs *between* two actions. Without it this
    operator packs the next action against the previous one's last minute, which
    the meeting pack rejects as ROOM_OVERLAP: the room still needs its teardown
    and the next booking still needs its setup. Travel never exposed the bug
    because its transfer buffer was already inside the interval, so "adjacent"
    was legal there. The parameter exists because "adjacent" is a domain fact,
    not a universal one.
    """
    if not successors:
        return None
    target = successors[0]
    action = ir.actions[target]
    original = action.interval
    # Never pull an action earlier or stretch it: ``max`` keeps the original
    # start when there is still slack, so this operator can only shorten the
    # next action from the front. Without it, a far-away booking would be
    # dragged backwards and silently become three times as long -- a "repair"
    # that changes the promise instead of protecting it.
    new_start = max(original.start_min, ir.actions[index].interval.end_min + gap(ir, index, target))
    new_end = original.end_min
    if new_start == original.start_min:
        # There was already enough slack, so this operator has nothing to do.
        # Reporting it anyway would label a no-op as "costs one action's
        # minutes" and let the search claim a repair it never performed.
        return None
    if new_end - new_start < floor or new_start >= new_end:
        return None
    actions = list(ir.actions)
    try:
        actions[target] = replace(action, interval=Interval(new_start, new_end))
    except ValueError:
        return None
    return replace(ir, actions=actions)


def _shorten_tail(
    ir: PlanIR,
    index: int,
    successors: Sequence[int],
    delta: int,
    floor: int,
) -> PlanIR | None:
    """Shift the day, then pay for the shift with the last disturbed action."""
    shifted = _shift(ir, index, successors, delta)
    if shifted is None or not successors:
        return None
    tail = successors[-1]
    action = shifted.actions[tail]
    end = action.interval.end_min - delta
    if end - action.interval.start_min < floor:
        return None
    actions = list(shifted.actions)
    try:
        actions[tail] = replace(action, interval=Interval(action.interval.start_min, end))
    except ValueError:
        return None
    return replace(shifted, actions=actions)


def _drop(
    ir: PlanIR,
    index: int,
    successors: Sequence[int],
    must_keep: Iterable[str],
) -> PlanIR | None:
    """Give up the next disturbed action -- last resort, and the most expensive.

    Refused when it is the only action left, or when it is something the request
    declared it cannot lose: deleting a required resource is not a repair, and
    the verifier would reject it anyway. Refusing here keeps the candidate out of
    the search instead of letting it fail validation on every probe.
    """
    if not successors:
        return None
    protected = set(must_keep)
    target = successors[0]
    victim = ir.actions[target]
    if protected & set(victim.resource_ids):
        return None
    remaining = [action for position, action in enumerate(ir.actions) if position != target]
    if not remaining:
        return None
    # Dependencies pointing at the dropped action must go with it. Leaving them
    # makes the IR structurally invalid, so `verify` raises IRValidationError
    # instead of returning "fails" -- and the search treats a raise as a crash,
    # not as a rejected candidate. Travel never hit this because shifting always
    # won before dropping was reached; the meeting domain reaches it.
    kept = {action.id for action in remaining}
    dependencies = [dep for dep in ir.dependencies if dep.before in kept and dep.after in kept]
    return replace(ir, actions=remaining, dependencies=dependencies)


def repairs_for(
    ir: PlanIR,
    index: int,
    delta: int,
    *,
    successors: Successors = _all_successors,
    floor: int = DEFAULT_FLOOR,
    gap: Gap = _no_gap,
    must_keep: Iterable[str] = (),
) -> list[RepairCandidate]:
    """Repairs worth trying after ``ir.actions[index]`` overran by ``delta``.

    Ordered cheapest-first in the sense the client cares about: pushing costs
    nothing that was promised, absorbing costs one action's minutes, dropping
    costs an action outright.
    """
    affected = list(successors(ir, index))
    out: list[RepairCandidate] = []

    shifted = _shift(ir, index, affected, delta)
    if shifted is not None:
        out.append(RepairCandidate("顺延后续动作", shifted, cost=0))

    absorbed = _absorb(ir, index, affected, delta, floor, gap)
    if absorbed is not None:
        out.append(RepairCandidate("压缩下一段动作", absorbed, cost=delta))

    paid = _shorten_tail(ir, index, affected, delta, floor)
    if paid is not None:
        out.append(RepairCandidate("顺延并压缩收尾动作", paid, cost=delta))

    dropped = _drop(ir, index, affected, must_keep)
    if dropped is not None:
        lost = ir.actions[affected[0]].id if affected else ""
        out.append(
            RepairCandidate("放弃下一段动作", dropped, cost=ir.actions[affected[0]].interval.duration, lost=(lost,))
        )
    return out


def _frozen_radius(
    ir: PlanIR,
    index: int,
    verify: Verifier,
    horizon: int,
) -> float:
    """Largest delay absorbed with no repair at all."""
    limit = float(horizon)
    for delta in range(1, horizon + 1):
        moved = _shift(ir, index, (index,), delta)
        if moved is None:
            return float(delta - 1)
        if not verify(moved).hard_pass:
            return float(delta - 1)
    return limit


def repair_headroom(
    ir: PlanIR,
    verify: Verifier,
    *,
    successors: Successors = _all_successors,
    horizon: int = DEFAULT_HORIZON,
    floor: int = DEFAULT_FLOOR,
    gap: Gap = _no_gap,
    must_keep: Iterable[str] = (),
    only: Iterable[int] | None = None,
) -> RepairReport:
    """For every action, the largest delay a repair can still bring back.

    ``verify`` is the only thing that decides what "back under every hard rule"
    means, so this function has no opinion about the domain. That is the whole
    point of P3: the loop is shared, the judgement is plugged in.
    """
    report = RepairReport(domain=ir.domain)
    base = verify(ir)
    if not base.hard_pass:
        report.notes.append("基线本身未通过硬校验：先修好再谈可修复性")
        return report
    if not ir.actions:
        report.notes.append("空方案：没有可扰动的动作")
        return report

    indices = list(only) if only is not None else list(range(len(ir.actions)))
    for index in indices:
        if not 0 <= index < len(ir.actions):
            continue
        action = ir.actions[index]
        frozen = _frozen_radius(ir, index, verify, horizon)
        reachable = frozen
        name = ""
        cost = 0
        capped = frozen >= horizon

        for delta in range(int(frozen) + 1, horizon + 1):
            delayed = _shift(ir, index, (index,), delta)
            if delayed is None:
                break
            saved = None
            for candidate in repairs_for(
                delayed,
                index,
                delta,
                successors=successors,
                floor=floor,
                gap=gap,
                must_keep=must_keep,
            ):
                if verify(candidate.ir).hard_pass:
                    saved = candidate
                    break
            if saved is None:
                break
            reachable = float(delta)
            name = saved.name
            cost = saved.cost

        report.points.append(
            RepairPoint(
                action_id=action.id,
                label=action.label or action.kind,
                frozen=frozen,
                repairable=reachable,
                action=name,
                cost=cost,
                capped=capped,
            )
        )

    finite = [p.frozen for p in report.points]
    report.radius = min(finite) if finite else float(horizon)
    worst = min(report.points, key=lambda p: p.repairable, default=None)
    report.repairable_radius = worst.repairable if worst else 0.0
    if report.points and report.radius <= 0 < report.repairable_radius:
        report.notes.append("不重排扛不住，但允许重排就能扛：这两个数必须分开报")
    if any(p.capped for p in report.points):
        report.notes.append(f"有动作在 {horizon} 分以内没有失败——记为上界，不当成无穷")
    if any("放弃" in p.action for p in report.points):
        report.notes.append("有一档修复是「放弃动作」：这是代价最高的一档，不是免费的胜利")
    return report


def format_repair(report: RepairReport) -> str:
    """One readable block, identical in shape for every domain."""
    if not report.points:
        return f"领域 {report.domain}：（没有可分析的动作）"
    lines = [
        "",
        f"领域 {report.domain}：IR 上的修复半径（单位 分）",
        "-" * 88,
    ]
    for point in report.points:
        flag = "✗" if point.repairable <= 0 else " "
        capped = "（上界）" if point.capped else ""
        action = point.action or "—"
        lines.append(
            f"  {flag} {point.label:<16} 不重排 {point.frozen:g}｜可修复 {point.repairable:g}{capped}"
            f"｜用「{action}」代价 {point.cost} 分"
        )
    lines.append("-" * 88)
    lines.append(f"  最弱一环：{report.repairable_radius:g} 分（不重排 {report.radius:g} 分）")
    for note in report.notes:
        lines.append(f"  注：{note}")
    return "\n".join(lines)
