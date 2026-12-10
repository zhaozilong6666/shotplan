"""Which assumption, if it turns out false, takes the whole plan with it.

The radius in ``robustness.py`` measures a *continuous* failure: how many minutes
of delay the schedule absorbs. This module measures a *discrete* one: a place
closes, and there is either a replacement or there is not.

The difference matters for the same reason a single delay and a venue closure do:
they are not the same risk. A plan can absorb twenty minutes of overrun and still
have exactly one closed temple between it and total failure. Reporting only the
continuous number hides that, and "we have a rainy-day alternative" hides it
worst of all -- in this knowledge base every city has exactly one indoor studio,
so every plan's fallback points at the same single point of failure.

Method: for each place the plan depends on, remove it, look for the best
replacement, re-time what has to move, and hand the result to the real validator.
A replacement that cannot be validated is not a replacement. What is left is the
list of places whose closure has no answer -- each with the reason, because
"no substitute" and "a substitute exists but the budget does not" are different
problems to fix.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from .agents.validator import validate
from .domain.models import Plan, PlanRequest
from .knowledge.tools import KnowledgeTools, get_tools
from .robustness import shift_from

# How far the rest of the day may slide to accommodate a longer transfer. Beyond
# this the plan is not "adjusted", it is a different plan -- and the caller
# should be told so rather than shown a miracle.
MAX_ACCOMMODATION_MINUTES = 15

# A substitute that keeps every hard rule but destroys the quality score is not a
# substitute either: 0.25 is roughly one hard-rule's worth of score, so anything
# worse than that is reported as a failure with the reason attached.
MAX_SCORE_LOSS = 0.25

# "indoor"/"outdoor" are properties, not purposes. Treating them as the thing two
# places have in common let a museum stand in for a styling studio, which is
# technically indoor and practically nonsense.
WEAK_TAGS = frozenset({"indoor", "outdoor"})


@dataclass(frozen=True)
class FaultPoint:
    """One place the plan depends on, and what happens if it closes."""

    location_id: str
    activity: str
    slot_index: int
    label: str
    substitute: str | None = None
    # "same" = shares a purpose tag with the closed place; "weak" = only a
    # property tag in common (a museum is indoor and climate-controlled, which is
    # not the same thing as a styling studio). Reported rather than hidden.
    match: str = ""
    extra_cost_cny: int = 0
    shift_minutes: int = 0
    score_delta: float = 0.0
    reason: str = ""
    verified: bool = False

    @property
    def is_single_point(self) -> bool:
        return self.substitute is None

    def to_dict(self) -> dict[str, Any]:
        return {
            "location_id": self.location_id,
            "activity": self.activity,
            "slot_index": self.slot_index,
            "label": self.label,
            "substitute": self.substitute,
            "match": self.match,
            "extra_cost_cny": self.extra_cost_cny,
            "shift_minutes": self.shift_minutes,
            "score_delta": round(self.score_delta, 4),
            "reason": self.reason,
            "verified": self.verified,
            "single_point": self.is_single_point,
        }


@dataclass
class FaultReport:
    plan_id: str = ""
    hard_pass: bool = True
    points: list[FaultPoint] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def single_points(self) -> list[FaultPoint]:
        return [p for p in self.points if p.is_single_point]

    @property
    def weak_matches(self) -> list[FaultPoint]:
        return [p for p in self.points if p.match == "weak"]

    @property
    def same_matches(self) -> list[FaultPoint]:
        return [p for p in self.points if p.match == "same"]

    @property
    def verified(self) -> bool:
        return bool(self.points) and all(p.verified for p in self.points)

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "hard_pass": self.hard_pass,
            "single_point_count": len(self.single_points),
            "weak_match_count": len(self.weak_matches),
            "same_match_count": len(self.same_matches),
            "verified": self.verified,
            "points": [p.to_dict() for p in self.points],
            "notes": list(self.notes),
        }


def _swap(plan: Plan, indices: list[int], target: dict[str, Any], tools: KnowledgeTools) -> Plan:
    """Replace every block that used a closed place with the candidate.

    The block's cost is the venue's entry fee plus whatever the session costs
    (the offline planner puts the photographer fee on the last shoot). Swapping
    the venue therefore adjusts the cost by the difference between the two
    entry fees, not by replacing the whole number.
    """
    city = plan.city
    slots = list(plan.slots)
    total_delta = 0
    for index in indices:
        slot = slots[index]
        before = tools.location(city, slot.location_id)
        old_fee = int(before["cost_cny"]) if before else 0
        new_fee = int(target["cost_cny"])
        total_delta += new_fee - old_fee
        slots[index] = replace(
            slot,
            location_id=target["id"],
            cost_cny=max(0, slot.cost_cny + new_fee - old_fee),
            source_refs=[f"locations.json#{target['id']}"],
        )
    # 方案级的 source_refs 也要清：地点关门了，引用它的那条溯源已经失效。
    # 不清理的话，替代方案在「关门的世界」里仍会撞上 UNKNOWN_SOURCE_REF——
    # 也就是说，之前所谓「替代可行」是在没关门的世界里验的。
    closed_refs = {f"locations.json#{plan.slots[i].location_id}" for i in indices}
    keep_refs = [ref for ref in plan.source_refs if ref not in closed_refs]
    keep_refs.append(f"locations.json#{target['id']}")
    return replace(
        plan,
        slots=slots,
        total_cost_cny=max(0, plan.total_cost_cny + total_delta),
        source_refs=keep_refs,
    )


def _accommodate(
    plan: Plan,
    request: PlanRequest,
    indices: list[int],
    tools: KnowledgeTools,
) -> tuple[Plan | None, int]:
    """Slide the rest of the day far enough for the longer transfer.

    Returns the first accommodation that passes every hard rule. Only forward
    shifts are tried: moving a shoot earlier is not a schedule change a venue
    closure can ask for.
    """
    anchor = max(indices)
    for extra in range(0, MAX_ACCOMMODATION_MINUTES + 1):
        shifted = shift_from(plan, anchor, extra) if extra else plan
        if shifted is None:
            return None, extra
        if validate(shifted, request, tools).hard_pass:
            return shifted, extra
    return None, MAX_ACCOMMODATION_MINUTES


def _candidates(
    plan: Plan,
    request: PlanRequest,
    closed: dict[str, Any],
    need_indoor: bool,
    tools: KnowledgeTools,
) -> list[dict[str, Any]]:
    """Places that could stand in for ``closed``, best first.

    Ordering is tag overlap, then price, then id: deterministic, and it prefers
    the venue that keeps the style rather than the one that happens to be free.
    """
    blocked = {str(item).strip().lower() for item in request.avoid}
    wanted = set(closed["tags"]) - WEAK_TAGS
    scored: list[tuple[int, int, str, dict[str, Any]]] = []
    for item in tools.locations(plan.city):
        if item["id"] == closed["id"] or item["id"] in blocked:
            continue
        if need_indoor and not item["indoor"]:
            continue
        overlap = len(wanted & (set(item["tags"]) - WEAK_TAGS))
        if wanted and overlap == 0:
            # A museum is not a styling studio. Without a shared purpose tag the
            # only thing two places have in common is being indoors, and calling
            # that a substitute is how "we have a backup" stops meaning anything.
            continue
        scored.append((-overlap, int(item["cost_cny"]), item["id"], item))
    scored.sort()
    return [item for *_, item in scored]


def fault_tolerance(
    plan: Plan,
    request: PlanRequest,
    tools: KnowledgeTools | None = None,
) -> FaultReport:
    """For every place in the plan: close it, find the best replacement, validate."""
    kb = tools or get_tools()
    base = validate(plan, request, kb)
    report = FaultReport(plan_id=plan.plan_id, hard_pass=base.hard_pass)
    if not base.hard_pass:
        report.notes.append("基线方案本身未通过硬约束：先修好再谈单点故障")
        return report
    if not plan.slots:
        report.notes.append("空方案：没有可关闭的地点")
        return report

    seen: dict[str, list[int]] = {}
    for index, slot in enumerate(plan.slots):
        if slot.location_id in ("", "-", "none"):
            continue
        seen.setdefault(slot.location_id, []).append(index)

    for location_id, indices in seen.items():
        closed = kb.location(plan.city, location_id)
        first = plan.slots[indices[0]]
        point = FaultPoint(
            location_id=location_id,
            activity=first.activity,
            slot_index=indices[0],
            label=f"{first.start}-{first.end} {first.label or first.activity}",
        )
        if closed is None:
            report.points.append(replace(point, reason="知识库里没有这个地点，无法评估替代"))
            continue

        need_indoor = any(plan.slots[i].activity == "makeup" for i in indices)
        options = _candidates(plan, request, closed, need_indoor, kb)
        if not options:
            kind = "室内棚" if need_indoor else "地点"
            report.points.append(
                replace(
                    point,
                    reason=f"该城市没有用途相同的{kind}（标签无重合，闭馆即无解）",
                )
            )
            continue

        wanted = set(closed["tags"]) - WEAK_TAGS
        best_failure = ""
        for candidate in options:
            swapped = _swap(plan, indices, candidate, kb)
            fitted, shift = _accommodate(swapped, request, indices, kb)
            if fitted is None:
                if not best_failure:
                    codes = sorted({i.code for i in validate(swapped, request, kb).hard_issues})
                    best_failure = (
                        f"替代 {candidate['id']} 后顺延 {MAX_ACCOMMODATION_MINUTES} 分钟仍违反 "
                        f"{', '.join(codes) or '硬约束'}"
                    )
                continue
            validation = validate(fitted, request, kb)
            delta = validation.score - base.score
            if delta < -MAX_SCORE_LOSS:
                best_failure = best_failure or (
                    f"替代 {candidate['id']} 后硬约束通过，但得分掉 {abs(delta):.3f}，等于换了一份方案"
                )
                continue
            overlap = len(wanted & (set(candidate["tags"]) - WEAK_TAGS))
            report.points.append(
                replace(
                    point,
                    substitute=candidate["id"],
                    match="same" if overlap >= 2 else "weak",
                    # The swap moves *every* block at this location (see _swap),
                    # so the honest price of the substitution is the fee delta
                    # per block times the number of blocks moved -- reporting one
                    # block's delta alone understates a two-shoot location.
                    extra_cost_cny=(
                        int(candidate["cost_cny"]) - int(closed["cost_cny"])
                    ) * len(indices),
                    shift_minutes=shift,
                    score_delta=delta,
                    reason="可替代" if overlap >= 2 else "仅属性相近，需人工确认是否可用",
                    verified=True,
                )
            )
            break
        else:
            report.points.append(
                replace(point, reason=best_failure or "所有候选替代都无法通过硬约束")
            )

    if len(report.single_points) == len(report.points) and report.points:
        report.notes.append("每一处依赖都没有替代：这份方案是单点结构")
    indoor = [p for p in report.points if p.activity == "makeup" and p.is_single_point]
    if indoor:
        report.notes.append(
            "妆造依赖的室内棚是该城市唯一一处，所以「雨天备选」也指向同一个单点——"
            "备选存在，但备选自己没有备选"
        )
    return report


class ClosedWorld:
    """把「某个地点今天关门」变成校验器能看见的世界。

    闭馆不是一个新规则，而是**知识库少了一条**：任何一个还在用它的方案都会撞上
    `UNKNOWN_LOCATION`。用代理实现这一点，而不是另写一条判断——规则只有一份。
    """

    def __init__(self, tools: KnowledgeTools, closed: str) -> None:
        self._tools = tools
        self._closed = closed

    def location(self, city_id: str, location_id: str) -> dict[str, Any] | None:
        if location_id == self._closed:
            return None
        return self._tools.location(city_id, location_id)

    def location_ids(self, city_id: str) -> set[str]:
        return self._tools.location_ids(city_id) - {self._closed}

    def __getattr__(self, name: str) -> Any:
        return getattr(self._tools, name)


def substitute_for(
    plan: Plan,
    request: PlanRequest,
    venue: str,
    tools: KnowledgeTools | None = None,
) -> str | None:
    """今天这个地点关门了，最好的替代是哪一个；没有就返回 None。"""
    report = fault_tolerance(plan, request, tools)
    for point in report.points:
        if point.location_id == venue and point.substitute:
            return point.substitute
    return None


def substitute_plan(
    plan: Plan,
    request: PlanRequest,
    point: FaultPoint,
    tools: KnowledgeTools | None = None,
) -> Plan | None:
    """Rebuild the plan the report claims survives this closure.

    The same contract as the robustness witnesses: a claim that cannot be
    re-executed is not evidence. Returns None for a single point of failure (by
    definition there is nothing to rebuild with) or when the world moved under
    the report (knowledge base edited since), so callers can tell "stale" from
    "impossible".
    """
    if point.substitute is None:
        return None
    kb = tools or get_tools()
    closed = kb.location(plan.city, point.location_id)
    target = kb.location(plan.city, point.substitute)
    if closed is None or target is None:
        return None
    indices = [i for i, slot in enumerate(plan.slots) if slot.location_id == point.location_id]
    if not indices:
        return None
    swapped = _swap(plan, indices, target, kb)
    anchor = max(indices)
    shifted = shift_from(swapped, anchor, point.shift_minutes) if point.shift_minutes else swapped
    if shifted is None:
        return None
    return shifted if validate(shifted, request, kb).hard_pass else None


def format_faults(report: FaultReport) -> str:
    """Human-readable block: which assumption has no answer."""
    if not report.points:
        return "\n".join(f"  注意：{note}" for note in report.notes) or "  （没有可评估的地点）"
    lines = ["", "单点故障：关掉一个地点，这份方案还有没有救", "-" * 88]
    single = report.single_points
    weak = report.weak_matches
    same = report.same_matches
    # Three outcomes, not two: "no substitute" and "a museum standing in for a
    # styling studio" are both failures, but only one of them is obvious.
    lines.append(
        f"  用途相同替代 {len(same)} ｜ 仅属性相近 {len(weak)} ｜ 无替代 {len(single)}"
        f"  ——  共 {len(report.points)} 处依赖"
    )
    for point in sorted(report.points, key=lambda p: (not p.is_single_point, p.location_id)):
        if point.is_single_point:
            lines.append(f"  ✗ {point.location_id:<24} {point.reason}")
            continue
        marker = "✓" if point.match == "same" else "⚠"
        detail = f"→ {point.substitute}"
        if point.shift_minutes:
            detail += f"，顺延 {point.shift_minutes} 分"
        if point.extra_cost_cny:
            detail += f"，{'多花' if point.extra_cost_cny > 0 else '省下'} {abs(point.extra_cost_cny)} 元"
        if point.score_delta:
            detail += f"，得分 {point.score_delta:+.3f}"
        lines.append(f"  {marker} {point.location_id:<24} {detail}")
    lines.append("-" * 88)
    verified = sum(1 for p in report.points if p.verified)
    lines.append(f"  替代方案复核：{verified}/{len(report.points)} 项在真校验器上通过")
    for note in report.notes:
        lines.append(f"  注意：{note}")
    return "\n".join(lines)
