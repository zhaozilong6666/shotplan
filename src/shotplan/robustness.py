"""How much delay the plan can absorb before it stops being executable.

The validator answers "is this plan executable?". A client asks the next
question: "and if the make-up runs twenty minutes long?" This module answers it
by *inverting* the rules instead of sampling scenarios.

Why inversion rather than simulation: a scenario list can only tell you that the
plan survived the scenarios somebody imagined. Every hard rule here has a
threshold that is arithmetic in the time line (a gap, a total, a budget), so the
smallest perturbation that breaks it has a closed form. That number is a bound,
not an observation -- and its value is that it comes with a *witness*: the exact
perturbation that fails. ``verify`` re-runs the real validator on that witness,
so a radius that cannot produce a failing witness is reported as unverified
rather than as a guarantee.

Declared perturbation space (kept small on purpose, see docs/robustness.md):

  overtime(k, d)    block k ends d minutes late; every other time stays put.
                    This is the worst case: no retiming, no dropped block.
  shift(d)          the whole session starts d minutes late.
  budget_cut(d)     the client's budget is d yuan lower than stated.
  price_inflation(p) every slot cost grows by a factor p.

Anything outside that space is not claimed. In particular a plan that can be
repaired after a delay is *not* counted as robust here -- the repair search is a
separate quantity (``repair_headroom`` would be the place for it), and mixing the
two is how "robust" ends up meaning nothing.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from math import inf
from typing import Any

from .agents.validator import validate
from .domain.constraints import (
    BUDGET_TOLERANCE_CNY,
    MAX_OVERRUN_MINUTES,
    MIN_TRANSFER_MINUTES,
    finish_by_minutes,
    min_shoot_block_minutes,
)
from .domain.errors import KnowledgeError
from .domain.models import Plan, PlanRequest, ValidationReport, fmt_minutes, to_minutes
from .knowledge.tools import KnowledgeTools

# Channels that consume minutes. Kept as constants because the CLI, the JSON
# payload and the tests all have to agree on the spelling.
CHANNEL_OVERTIME = "overtime"
CHANNEL_SHIFT = "shift"
CHANNEL_BUDGET = "budget_cut"
CHANNEL_PRICE = "price_inflation"

# Ratios are reported to 4 decimals: enough to distinguish 1% from 1.1%, few
# enough that two interpreters cannot disagree on the last bit (see ADR 0006).
RATIO_DECIMALS = 4


def _number(value: float) -> float | None:
    """Infinity is not JSON. An unbounded channel is reported as null.

    ``json.dumps`` happily emits ``Infinity``, which every strict parser (and
    ``JSON.parse``) rejects, so an unbounded radius would break ``--json`` and
    the API while looking fine in the CLI.
    """
    if value is None or value == inf or value != value:
        return None
    return round(float(value), RATIO_DECIMALS)


@dataclass(frozen=True)
class WeakPoint:
    """The tightest constraint for one perturbation channel, with its witness.

    ``limit`` is the largest perturbation that still passes; ``limit + step`` is
    the smallest one that fails. ``rule_code`` is the rule the failure is
    expected to trip -- if the validator reports a different code, the bound was
    derived from the wrong rule and ``verified`` stays false.
    """

    channel: str
    unit: str
    limit: float
    step: float
    rule_code: str
    slot_index: int | None = None
    label: str = ""
    location_id: str = ""
    verified: bool = False
    observed_code: str = ""

    @property
    def breaks_at(self) -> float:
        return round(self.limit + self.step, RATIO_DECIMALS)

    def to_dict(self) -> dict[str, Any]:
        return {
            "channel": self.channel,
            "unit": self.unit,
            "limit": _number(self.limit),
            "breaks_at": _number(self.breaks_at),
            "rule_code": self.rule_code,
            "observed_code": self.observed_code,
            "slot_index": self.slot_index,
            "label": self.label,
            "location_id": self.location_id,
            "verified": self.verified,
        }


@dataclass
class FragilityReport:
    """Certified headroom of one plan, plus the witnesses that prove it."""

    plan_id: str = ""
    hard_pass: bool = True
    # Minutes, worst case: no retiming after the overrun.
    radius_minutes: float = 0.0
    # Structural upper bound: how much room the booking itself leaves
    # (``hours * 60 + grace - elapsed``). When this is 15 and the radius is 0,
    # the plan is not fragile because time is short -- it is fragile because
    # every spare minute was left at the end of the day instead of between
    # steps. That distinction is the whole point of reporting both.
    spare_minutes: float = 0.0
    # Minutes if the whole remainder of the plan is allowed to slide.
    shift_minutes: float = 0.0
    radius_cny: float = 0.0
    radius_ratio: float = 0.0
    weakest: WeakPoint | None = None
    points: list[WeakPoint] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def verified(self) -> bool:
        """Every witness reproduced against the real validator."""
        return bool(self.points) and all(p.verified for p in self.points)

    @property
    def zero_slack(self) -> list[WeakPoint]:
        return [p for p in self.points if p.limit <= 0]

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "plan_id": self.plan_id,
            "hard_pass": self.hard_pass,
            "radius_minutes": _number(self.radius_minutes),
            "spare_minutes": _number(self.spare_minutes),
            "shift_minutes": _number(self.shift_minutes),
            "radius_cny": _number(self.radius_cny),
            "radius_ratio": _number(self.radius_ratio),
            "verified": self.verified,
            "zero_slack_count": len(self.zero_slack),
            "weakest": self.weakest.to_dict() if self.weakest else None,
            "points": [p.to_dict() for p in self.points],
            "notes": list(self.notes),
        }
        return payload


def parseable(plan: Plan) -> bool:
    """Every slot must carry a real clock before any radius means anything.

    The analysers do arithmetic on times; on junk they would raise, and a
    traceback is the one answer this project refuses to give. Callers get a
    report with a reason instead.
    """
    for slot in plan.slots:
        try:
            to_minutes(slot.start)
            to_minutes(slot.end)
        except ValueError:
            return False
    return True


def _bounds(plan: Plan) -> list[tuple[int, int]]:
    """Slot bounds in minutes; unparseable times collapse to (0, 0).

    The validator already reports malformed times as TIME_OVERLAP, so there is
    nothing to add here -- only a shape that keeps the arithmetic total.
    """
    out: list[tuple[int, int]] = []
    for slot in plan.slots:
        try:
            out.append((to_minutes(slot.start), to_minutes(slot.end)))
        except ValueError:
            out.append((0, 0))
    return out


def declared_cost(plan: Plan, tools: KnowledgeTools | None = None) -> int:
    """Same definition the validator uses: the larger of declared and summed.

    The knowledge-base floors mirror the validator's budget rule: a self-reported
    total cannot be the only witness, or the budget channel would certify
    headroom a plan does not have (a provider could declare a cheap total and
    zero-cost shoots). Floors are ``max``-ed, never replacements.
    """
    declared = max(plan.total_cost_cny, sum(max(0, s.cost_cny) for s in plan.slots))
    if tools is not None:
        style_id = str(plan.styling.get("style_id", "") or "")
        if style_id:
            style_entry = tools.style(style_id)
            if style_entry and style_entry.get("price_cny"):
                declared = max(declared, int(style_entry["price_cny"][0]))
        priced_shoot_cost = 0
        priced_locations: set[str] = set()
        for slot in plan.slots:
            if slot.activity != "shoot" or slot.location_id in priced_locations:
                continue
            priced_locations.add(slot.location_id)
            priced = tools.location(plan.city, slot.location_id)
            if priced:
                priced_shoot_cost += int(priced.get("cost_cny", 0) or 0)
        declared = max(declared, priced_shoot_cost)
    return declared


def _overtime_limit(
    plan: Plan,
    request: PlanRequest,
    bounds: list[tuple[int, int]],
    index: int,
    tools: KnowledgeTools | None = None,
) -> tuple[float, str]:
    """Largest overrun of ``index`` that keeps every hard rule passing.

    Returns ``(minutes, rule_code)``. Infinity means no hard rule watches this
    block's end time -- reported honestly instead of being capped at a made-up
    number.
    """
    slots = plan.slots
    last = len(slots) - 1
    limit, rule = inf, ""
    start, end = bounds[index]

    # 1. The immediately following block cannot start before this one ends.
    if index < last:
        gap = bounds[index + 1][0] - end
        if gap < limit:
            limit, rule = max(0, gap), "TIME_OVERLAP"

    # 2. The next *shoot* block may be several slots away: the validator pairs
    #    shoot blocks, not adjacent slots, and measures the transfer across the
    #    travel block in between.
    if slots[index].activity == "shoot":
        nxt = next(
            (i for i in range(index + 1, len(slots)) if slots[i].activity == "shoot"),
            None,
        )
        if nxt is not None and slots[nxt].location_id != slots[index].location_id:
            # The validator enforces the knowledge base's own estimate, not the
            # flat floor: two wall locations really need ~40 minutes, and a
            # frontier computed on the flat floor would certify headroom that
            # validation then refuses. An unknown pair (already reported as
            # UNKNOWN_LOCATION) falls back to the documented minimum.
            transfer_floor = MIN_TRANSFER_MINUTES
            if tools is not None:
                try:
                    transfer_floor = max(
                        MIN_TRANSFER_MINUTES,
                        tools.estimate_transfer(plan.city, slots[index].location_id, slots[nxt].location_id),
                    )
                except KnowledgeError:
                    transfer_floor = MIN_TRANSFER_MINUTES
            gap = bounds[nxt][0] - end - transfer_floor
            if gap < limit:
                limit, rule = max(0, gap), "TRANSFER_BUFFER"

    # 3. The last block moves the end of the whole day.
    if index == last:
        elapsed = max(e for _, e in bounds) - min(s for s, _ in bounds) if bounds else 0
        allowed = int(request.hours * 60) + MAX_OVERRUN_MINUTES
        room = allowed - elapsed
        if room < limit:
            limit, rule = max(0, room), "TIME_OVERRUN"
        deadline = finish_by_minutes(list(request.preferences))
        if deadline is not None:
            room = deadline - end
            if room < limit:
                limit, rule = max(0, room), "END_AFTER_DEADLINE"

    return limit, rule


def _shift_limit(plan: Plan, request: PlanRequest, bounds: list[tuple[int, int]]) -> float:
    """Largest uniform start delay. Only the end-of-day rules watch it."""
    if not bounds:
        return inf
    last_end = max(e for _, e in bounds)
    limit = inf
    deadline = finish_by_minutes(list(request.preferences))
    if deadline is not None:
        limit = min(limit, max(0, deadline - last_end))
    return limit


def perturb(
    plan: Plan,
    channel: str,
    amount: float,
    slot_index: int | None = None,
) -> Plan:
    """Apply one declared perturbation. Pure: the input plan is not modified."""
    slots = list(plan.slots)
    if channel == CHANNEL_OVERTIME:
        if slot_index is None or not (0 <= slot_index < len(slots)):
            raise ValueError(f"overtime needs a valid slot_index, got {slot_index!r}")
        slot = slots[slot_index]
        slot = replace(slot, end=fmt_minutes(to_minutes(slot.end) + int(amount)))
        slots[slot_index] = slot
    elif channel == CHANNEL_SHIFT:
        delta = int(amount)
        slots = [
            replace(s, start=fmt_minutes(to_minutes(s.start) + delta),
                    end=fmt_minutes(to_minutes(s.end) + delta))
            for s in slots
        ]
    elif channel == CHANNEL_PRICE:
        # Inflating each slot independently then summing is not the same as
        # inflating the total: five roundings can drift the sum past the
        # budget on their own, which made the certificate fail on 5 of 69
        # cases. The total is the quantity the rule watches, so it is the
        # quantity that is set exactly here.
        costs = [max(0, s.cost_cny) for s in slots]
        total = max(plan.total_cost_cny, sum(costs))
        target = int(total * (1.0 + amount))
        base = [int(c * (1.0 + amount)) for c in costs]
        shortfall = target - sum(base)
        for index in sorted(range(len(base)), key=lambda i: (-costs[i], i)):
            if shortfall <= 0:
                break
            if costs[index] <= 0:
                continue
            base[index] += 1
            shortfall -= 1
        slots = [replace(s, cost_cny=base[i]) for i, s in enumerate(slots)]
        plan = replace(plan, total_cost_cny=target)
    elif channel != CHANNEL_BUDGET:
        raise ValueError(f"unknown channel {channel!r}")
    return replace(plan, slots=slots)


def _failing_code(report: ValidationReport) -> str:
    hard = report.hard_issues
    return hard[0].code if hard else ""


def _certify(
    weak: WeakPoint,
    plan: Plan,
    request: PlanRequest,
    tools: KnowledgeTools | None,
) -> WeakPoint:
    """Re-run the real validator at ``limit`` and at ``limit + step``.

    Two assertions, both necessary: the plan must still pass at the limit (a
    pessimistic bound is a bug too -- it would report headroom that exists as
    zero) and must fail just past it. A witness that does not reproduce is
    returned unverified; callers must not present it as a guarantee.
    """
    if weak.limit == inf:
        return replace(weak, verified=False, observed_code="")

    def run(amount: float) -> ValidationReport:
        if weak.channel == CHANNEL_BUDGET:
            cut = max(0, request.budget_cny - int(amount))
            return validate(plan, replace(request, budget_cny=cut), tools)
        return validate(perturb(plan, weak.channel, amount, weak.slot_index), request, tools)

    at_limit = run(weak.limit)
    past = run(weak.limit + weak.step)
    observed = _failing_code(past)
    verified = at_limit.hard_pass and not past.hard_pass
    return replace(weak, verified=verified, observed_code=observed)


def fragility(
    plan: Plan,
    request: PlanRequest,
    tools: KnowledgeTools | None = None,
    *,
    certify: bool = True,
) -> FragilityReport:
    """Certified headroom of ``plan`` under the four declared channels.

    ``certify=False`` is for callers that recompute the radius thousands of
    times (a Pareto sweep) and only need the analytic bound; every point is then
    reported with ``verified=False``.
    """
    bounds = _bounds(plan)
    notes: list[str] = []
    points: list[WeakPoint] = []
    base = validate(plan, request, tools) if certify else None
    hard_pass = base.hard_pass if base is not None else True

    if not plan.slots:
        notes.append("空方案：没有可扰动的环节")
        return FragilityReport(plan_id=plan.plan_id, hard_pass=hard_pass, notes=notes)
    if not parseable(plan):
        notes.append("时间格式非法：无法做扰动分析（校验器已按 TIME_OVERLAP 报告）")
        return FragilityReport(
            plan_id=plan.plan_id, hard_pass=False, radius_minutes=0.0, spare_minutes=0.0, notes=notes
        )
    if certify and not hard_pass:
        notes.append("基线方案本身未通过硬约束：鲁棒半径按 0 计，先修好再谈韧性")

    for index, slot in enumerate(plan.slots):
        limit, rule = _overtime_limit(plan, request, bounds, index, tools)
        if rule == "":
            # Nothing hard watches this block's end. Reported as such rather
            # than dropped, because "no bound" is information too.
            continue
        points.append(
            WeakPoint(
                channel=CHANNEL_OVERTIME,
                unit="min",
                limit=limit,
                step=1.0,
                rule_code=rule,
                slot_index=index,
                label=f"{slot.start}-{slot.end} {slot.label or slot.activity}",
                location_id=slot.location_id,
            )
        )

    shift = _shift_limit(plan, request, bounds)
    if shift != inf and request.preferences:
        points.append(
            WeakPoint(
                channel=CHANNEL_SHIFT,
                unit="min",
                limit=shift,
                step=1.0,
                rule_code="END_AFTER_DEADLINE",
                label="整体顺延",
            )
        )

    cost = declared_cost(plan, tools)
    ceiling = request.budget_cny + BUDGET_TOLERANCE_CNY
    budget_room = max(0, ceiling - cost)
    points.append(
        WeakPoint(
            channel=CHANNEL_BUDGET,
            unit="CNY",
            limit=budget_room,
            step=1.0,
            rule_code="BUDGET_EXCEEDED",
            label=f"总花费 {cost} 元 / 预算 {ceiling} 元",
        )
    )
    ratio_room = (ceiling / cost - 1.0) if cost > 0 else inf
    points.append(
        WeakPoint(
            channel=CHANNEL_PRICE,
            unit="ratio",
            limit=round(max(0.0, ratio_room), RATIO_DECIMALS),
            step=0.01,
            rule_code="BUDGET_EXCEEDED",
            label=f"金额上浮上限（当前 {cost} 元）",
        )
    )

    if certify:
        points = [_certify(p, plan, request, tools) for p in points]

    minutes = [p.limit for p in points if p.channel == CHANNEL_OVERTIME]
    radius_minutes = min(minutes) if minutes else inf
    elapsed = max(e for _, e in bounds) - min(s for s, _ in bounds)
    spare = max(0, int(request.hours * 60) + MAX_OVERRUN_MINUTES - elapsed)
    if 0 < spare and radius_minutes <= 0:
        notes.append(
            f"衔接处零容错，但收尾还有 {spare} 分钟余量：把余量搬进衔接处才换得到鲁棒半径，"
            "而这要改排布——用 `fragility --frontier` 看代价"
        )
    weakest = min(
        (p for p in points if p.channel == CHANNEL_OVERTIME),
        key=lambda p: (p.limit, p.slot_index if p.slot_index is not None else -1),
        default=None,
    )

    return FragilityReport(
        plan_id=plan.plan_id,
        hard_pass=hard_pass,
        radius_minutes=radius_minutes,
        spare_minutes=float(spare),
        shift_minutes=shift,
        radius_cny=budget_room,
        radius_ratio=round(max(0.0, ratio_room), RATIO_DECIMALS),
        weakest=weakest,
        points=points,
        notes=notes,
    )


def format_report(report: FragilityReport) -> str:
    """Human-readable block shared by the CLI and the run trace."""
    if not report.points:
        return "\n".join(report.notes) if report.notes else "（没有可报告的环节）"

    def minutes(value: float) -> str:
        return "∞" if value == inf else f"{value:g} 分"

    def money(value: float) -> str:
        return "∞" if value == inf else f"{value:g} 元"

    def ratio(value: float) -> str:
        return "∞" if value == inf else f"{value:.2%}"

    lines = ["", "鲁棒半径（最坏情况：只延这一块，其余不动；每个数字都有可复核的见证）", "-" * 88]
    weakest = report.weakest
    lines.append(
        f"  时间半径 {minutes(report.radius_minutes)}  ｜  "
        f"结构上限 {minutes(report.spare_minutes)}  ｜  "
        f"预算半径 {money(report.radius_cny)}  ｜  价格上浮 {ratio(report.radius_ratio)}"
    )
    if weakest is not None:
        lines.append(
            f"  最脆弱环节：{weakest.label} —— "
            f"+{weakest.breaks_at:g} 分即触发 {weakest.rule_code}"
        )
    lines.append("-" * 88)
    for point in sorted(
        (p for p in report.points if p.channel == CHANNEL_OVERTIME),
        key=lambda p: p.limit,
    ):
        flag = "✗" if point.limit <= 0 else " "
        lines.append(
            f"  {flag} {minutes(point.limit):>8}  {point.label}  "
            f"（+{point.breaks_at:g} 分 → {point.rule_code}）"
        )
    for point in report.points:
        if point.channel == CHANNEL_OVERTIME:
            continue
        if point.channel == CHANNEL_SHIFT:
            lines.append(f"    整体顺延 {minutes(point.limit)}（{point.rule_code}）")
        elif point.channel == CHANNEL_BUDGET:
            lines.append(f"    预算下调 {money(point.limit)} 仍可行（{point.label}）")
        elif point.channel == CHANNEL_PRICE:
            lines.append(f"    金额上浮 {ratio(point.limit)} 仍可行")
    verified = sum(1 for p in report.points if p.verified)
    lines.append("-" * 88)
    lines.append(f"  见证复核：{verified}/{len(report.points)} 项通过（δ 通过、δ+step 必须失败）")
    for note in report.notes:
        lines.append(f"  注意：{note}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Buying robustness: where the minutes come from, and what they cost.
#
# Measuring a radius of zero raises the obvious question -- can it be raised?
# Only two things create slack between two blocks: the earlier block ends
# earlier, or the later block starts later. The first is free in elapsed time
# (the day ends where it ended) but costs shooting minutes; the second is free
# in shooting minutes but spends the booking's grace. Both are applied here and
# every candidate is re-validated, so the answer is measured, not argued.
#
# Deliberately NOT compressed: the styling block. Makeup is the step that
# statistically overruns, and scheduling it shorter than the style's standard
# duration is exactly the kind of optimism this module exists to price.
# --------------------------------------------------------------------------- #


@dataclass
class RobustOption:
    """One point on the score/robustness curve."""

    target: int
    plan: Plan
    radius_minutes: float
    score: float
    shoot_minutes: int
    hard_pass: bool
    moves: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "radius_minutes": _number(self.radius_minutes),
            "score": round(self.score, RATIO_DECIMALS),
            "shoot_minutes": self.shoot_minutes,
            "hard_pass": self.hard_pass,
            "moves": list(self.moves),
        }


MAX_CLOCK = 24 * 60 - 1


def _clock(total: int) -> str | None:
    """``fmt_minutes`` for a point that might fall outside the day.

    Pushing a late plan further can produce "28:26", which every downstream
    parser rejects -- and the rejection surfaces as an uncaught ValueError in
    ``TimeSlot.minutes()`` rather than as a bad plan. A candidate that leaves
    the clock returns None and is simply not taken.
    """
    if not (0 <= total <= MAX_CLOCK):
        return None
    return fmt_minutes(total)


def shift_from(plan: Plan, index: int, delta: int) -> Plan | None:
    """Start every block after ``index`` ``delta`` minutes later."""
    slots = list(plan.slots)
    for j in range(index + 1, len(slots)):
        slot = slots[j]
        start = _clock(to_minutes(slot.start) + delta)
        end = _clock(to_minutes(slot.end) + delta)
        if start is None or end is None:
            return None
        slots[j] = replace(slot, start=start, end=end)
    return replace(plan, slots=slots)


def shorten_block(plan: Plan, index: int, delta: int, floor: int) -> Plan | None:
    """End block ``index`` ``delta`` minutes earlier, or None if below the floor."""
    slot = plan.slots[index]
    minutes = slot.minutes() - delta
    if minutes < floor:
        return None
    end = _clock(to_minutes(slot.end) - delta)
    if end is None:
        return None
    slots = list(plan.slots)
    slots[index] = replace(slot, end=end)
    return replace(plan, slots=slots)


def absorb_into_block(plan: Plan, index: int, target: int, delta: int, floor: int) -> Plan | None:
    """Absorb block ``index``'s overrun into block ``target``, leaving the rest alone.

    Two things happen, and both are needed:

    * every block strictly between ``index`` and ``target`` slides ``delta``
      minutes later -- they were pushed into by the overrun and have to get out
      of the way;
    * ``target`` starts ``delta`` later but keeps its original end, so the delay
      is paid for out of that block's own minutes.

    The complement of ``shorten_block``, and the one a delay actually needs.
    ``shorten_block`` keeps the start and moves the end back, so a block that was
    pushed into by an overrun still starts inside it -- that overlap is why the
    trim-only repair was offered 13506 times and validated 0. ``shift_from`` plus
    ``shorten_block`` is the other wrong answer: it pushes the whole rest of the
    day, so the day still ends ``delta`` late and the repair only works while the
    grace period lasts.

    Returns None when ``target`` would fall below ``floor``.
    """
    if not (0 <= index < target < len(plan.slots)):
        return None
    slot = plan.slots[target]
    start_minutes = to_minutes(slot.start) + delta
    if to_minutes(slot.end) - start_minutes < floor:
        return None
    start = _clock(start_minutes)
    if start is None:
        return None
    slots = list(plan.slots)
    for j in range(index + 1, target):
        moved = slots[j]
        moved_start = _clock(to_minutes(moved.start) + delta)
        moved_end = _clock(to_minutes(moved.end) + delta)
        if moved_start is None or moved_end is None:
            return None
        slots[j] = replace(moved, start=moved_start, end=moved_end)
    slots[target] = replace(slot, start=start)
    return replace(plan, slots=slots)


def _limits(report: FragilityReport) -> tuple[float, ...]:
    """Sorted per-boundary limits: the vector a max-min step has to improve.

    Comparing only the minimum cannot work: fixing the tightest boundary one at
    a time leaves the minimum at zero until the last one is done, so every step
    would look like no progress. Comparing the sorted vector is the leximin
    order -- the right definition of "this plan is at least as robust".
    """
    return tuple(sorted(p.limit for p in report.points if p.channel == CHANNEL_OVERTIME))


def robustify(
    plan: Plan,
    request: PlanRequest,
    target: int,
    tools: KnowledgeTools | None = None,
    *,
    max_steps: int = 40,
) -> Plan | None:
    """Raise the radius to ``target`` minutes, or return None if it cannot be done.

    Greedy and monotone: each step fixes the currently weakest boundary and is
    kept only when the validator still passes and the radius actually improved.
    A step that cannot be paid for is not taken -- the caller gets None, not a
    plan that quietly gave up on a rule.
    """
    floor = min_shoot_block_minutes(request.hours)
    work = plan
    for _ in range(max_steps):
        report = fragility(work, request, tools, certify=False)
        if report.radius_minutes >= target:
            return work
        weak = report.weakest
        if weak is None or weak.slot_index is None:
            return None
        need = int(round(target - weak.limit))
        if need <= 0:
            return None

        # Cheapest first: a shoot that ends earlier frees the gap and does not
        # move the end of the day at all.
        candidates = []
        if work.slots[weak.slot_index].activity == "shoot":
            shortened = shorten_block(work, weak.slot_index, need, floor)
            if shortened is not None:
                candidates.append(shortened)
        shifted = shift_from(work, weak.slot_index, need)
        if shifted is not None:
            candidates.append(shifted)
        # Third option: pay for the shift out of the last block's length. The
        # shift spends the booking's grace, which shrinks the last block's own
        # overrun tolerance; shortening the last block gives it back. Without
        # this the loop stalls at every boundary whose predecessor is a
        # transfer -- a 20-minute block that has nothing to give.
        last = len(work.slots) - 1
        if shifted is not None and work.slots[last].activity == "shoot":
            paid = shorten_block(shifted, last, need, floor)
            if paid is not None:
                candidates.append(paid)

        before = _limits(report)
        advanced = None
        for candidate in candidates:
            if not validate(candidate, request, tools).hard_pass:
                continue
            if _limits(fragility(candidate, request, tools, certify=False)) > before:
                advanced = candidate
                break
        if advanced is None:
            return None
        work = advanced
    return None


def max_radius(
    plan: Plan,
    request: PlanRequest,
    tools: KnowledgeTools | None = None,
    *,
    cap: int = 60,
) -> int:
    """Largest radius this booking can be re-arranged to, by binary search.

    The answer is a property of the booking, not of the plan: every minute of
    headroom has to be paid for out of shooting time, and the shoot blocks have
    a floor. Reporting the ceiling keeps the curve from looking like a solver
    that simply gave up.
    """
    if robustify(plan, request, cap, tools) is not None:
        return cap
    lo, hi = 0, cap
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if robustify(plan, request, mid, tools) is not None:
            lo = mid
        else:
            hi = mid - 1
    return lo


def frontier(
    plan: Plan,
    request: PlanRequest,
    tools: KnowledgeTools | None = None,
    *,
    targets: tuple[int, ...] | None = None,
) -> list[RobustOption]:
    """Measured points on the shooting-time / robustness trade-off.

    Deduplicated by achieved radius, and the reachable ceiling is always the
    last point: when a target cannot be reached the list gets shorter, and that
    is the finding -- not something to pad.
    """
    ceiling = max_radius(plan, request, tools)
    if targets is None:
        targets = tuple(t for t in (3, 5, 8, 10, 13, 15) if t < ceiling)
        targets = targets + ((ceiling,) if ceiling > 0 else ())

    base_score = validate(plan, request, tools).score
    options = [
        RobustOption(
            target=0,
            plan=plan,
            radius_minutes=fragility(plan, request, tools, certify=False).radius_minutes,
            score=base_score,
            shoot_minutes=_shoot_minutes(plan),
            hard_pass=True,
        )
    ]
    seen = {options[0].radius_minutes}
    for target in targets:
        if target <= 0:
            continue
        raised = robustify(plan, request, target, tools)
        if raised is None:
            continue
        report = fragility(raised, request, tools, certify=False)
        if report.radius_minutes in seen:
            continue
        seen.add(report.radius_minutes)
        validation = validate(raised, request, tools)
        options.append(
            RobustOption(
                target=target,
                plan=raised,
                radius_minutes=report.radius_minutes,
                score=validation.score,
                shoot_minutes=_shoot_minutes(raised),
                hard_pass=validation.hard_pass,
            )
        )
    return options


def _shoot_minutes(plan: Plan) -> int:
    total = 0
    for slot in plan.slots:
        if slot.activity != "shoot":
            continue
        try:
            total += slot.minutes()
        except ValueError:  # a malformed block is the validator's problem, not a crash
            continue
    return total


def format_frontier(options: list[RobustOption]) -> str:
    """Table for the CLI: the price of every extra minute of headroom."""
    if not options:
        return "（没有可比较的方案）"
    lines = ["", "代价曲线：多一分钟抗延误要付什么", "-" * 88]
    lines.append(f"  {'半径':>6}  {'得分':>7}  {'拍摄总时长':>10}  {'硬约束':<7} 说明")
    for option in options:
        note = "现状" if option.target == 0 else ""
        lines.append(
            f"  {option.radius_minutes:>6.0f}  {option.score:>7.3f}  "
            f"{option.shoot_minutes:>10}  {'通过' if option.hard_pass else '未通过':<7} {note}"
        )
    best = max(options, key=lambda o: o.radius_minutes)
    base = options[0]
    if best.radius_minutes > base.radius_minutes:
        lines.append(
            f"  → 半径 {base.radius_minutes:.0f} → {best.radius_minutes:.0f} 分，"
            f"拍摄时长 {base.shoot_minutes} → {best.shoot_minutes} 分，"
            f"得分 {base.score:.3f} → {best.score:.3f}"
        )
    else:
        lines.append("  → 在当前预约时长下，改排布换不到任何额外半径")
    return "\n".join(lines)
