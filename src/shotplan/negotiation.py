"""Turn a refusal into a choice.

`check_feasibility` is deliberately strict, but a bare "impossible" is a dead
end: the user has to guess which knob to turn. This module proposes the
smallest set of changes that makes the brief executable -- and *verifies every
proposal by re-running the same preflight* instead of asserting it works.

No LLM, no guessing about what "probably" helps: an option is only returned
when `check_feasibility` says the modified request is feasible.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from .domain.feasibility import check_feasibility
from .domain.models import PlanRequest
from .knowledge.tools import KnowledgeTools, get_tools

# How much above the theoretical minimum still counts as "tight". These are
# presentation thresholds, not feasibility rules: they decide when to *offer*
# a choice, never whether a brief can run.
HEADROOM_BUDGET_CNY = 300
HEADROOM_HOURS = 1.0


@dataclass
class Negotiation:
    label: str
    changes: dict[str, Any]
    request: PlanRequest
    tradeoff: str
    verified: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "changes": self.changes,
            "request": self.request.to_dict(),
            "tradeoff": self.tradeoff,
            "verified": self.verified,
        }


def _variants(req: PlanRequest, minimums: dict[str, Any], city_ids: list[str]) -> list[Negotiation]:
    """Candidate single-axis repairs, plus one combined repair."""
    out: list[Negotiation] = []
    min_budget = int(minimums.get("min_budget_cny", 0))
    min_hours = float(minimums.get("min_hours", 0))

    if req.budget_cny < min_budget:
        candidate = replace(req, budget_cny=min_budget)
        out.append(Negotiation(
            label=f"把预算提到 {min_budget} 元",
            changes={"budget_cny": min_budget},
            request=candidate,
            tradeoff=f"多花 {min_budget - req.budget_cny} 元，换来一套可执行方案",
        ))
    if req.hours < min_hours:
        candidate = replace(req, hours=min_hours)
        out.append(Negotiation(
            label=f"把拍摄时长延长到 {min_hours:g} 小时",
            changes={"hours": min_hours},
            request=candidate,
            tradeoff=f"多留 {min_hours - req.hours:g} 小时给妆造与转场",
        ))
    if req.city not in city_ids and city_ids:
        fallback = "xian" if "xian" in city_ids else sorted(city_ids)[0]
        candidate = replace(req, city=fallback)
        out.append(Negotiation(
            label=f"改用已收录的城市：{fallback}",
            changes={"city": fallback},
            request=candidate,
            tradeoff="换城市，其余条件不变",
        ))
    conflicting = sorted(set(req.must_include) & set(req.avoid))
    if conflicting:
        candidate = replace(req, avoid=[a for a in req.avoid if a not in conflicting])
        out.append(Negotiation(
            label="解除自相矛盾的地点约束",
            changes={"avoid": candidate.avoid},
            request=candidate,
            tradeoff=f"不再排除：{', '.join(conflicting)}",
        ))
    if req.must_include:
        # Let go of a required stop: a plan with fewer stops beats no plan.
        candidate = replace(req, must_include=[])
        out.append(Negotiation(
            label="取消必去地点，让系统自由选点",
            changes={"must_include": []},
            request=candidate,
            tradeoff=f"放开 {len(req.must_include)} 个指定地点",
        ))

    combined_changes: dict[str, Any] = {}
    if req.budget_cny < min_budget:
        combined_changes["budget_cny"] = min_budget
    if req.hours < min_hours:
        combined_changes["hours"] = min_hours
    if req.city not in city_ids and city_ids:
        combined_changes["city"] = "xian" if "xian" in city_ids else sorted(city_ids)[0]
    if len(combined_changes) > 1:
        out.append(Negotiation(
            label="一次性按最低条件调整",
            changes=combined_changes,
            request=replace(req, **combined_changes),
            tradeoff="同时调整多项，改动最大但一次到位",
        ))
        # A roomier alternative: the minimum makes it *possible*, not pleasant.
        roomy = dict(combined_changes)
        if req.budget_cny < min_budget:
            roomy["budget_cny"] = min_budget + 300
        if req.hours < min_hours:
            roomy["hours"] = min_hours + 1
        if roomy != combined_changes:
            # The label must describe the offer actually made: budget and hours
            # may or may not have room to spare, and a fixed "both" label
            # misleads the user about what they are being asked to accept.
            parts = [
                f"预算 +{roomy['budget_cny'] - req.budget_cny:g} 元"
                if "budget_cny" in roomy
                else "",
                f"时长 +{roomy['hours'] - req.hours:g} 小时"
                if "hours" in roomy
                else "",
            ]
            out.append(Negotiation(
                label=f"留点余量（{'、'.join(p for p in parts if p)}）",
                changes=roomy,
                request=replace(req, **roomy),
                tradeoff="更从容的妆造与转场时间，代价是多花钱与时间",
            ))
    return out


def negotiate(
    request: PlanRequest, *, tools: KnowledgeTools | None = None, limit: int = 3
) -> list[Negotiation]:
    """Only return repairs that actually pass the preflight."""
    tools = tools or get_tools()
    report = check_feasibility(request, tools)
    if report.feasible:
        return []
    proposals = _variants(request.normalized(), report.minimums, tools.city_ids())
    verified: list[Negotiation] = []
    seen: set[str] = set()
    for option in proposals:
        key = repr(sorted(option.changes.items()))
        if key in seen:
            continue
        seen.add(key)
        verdict = check_feasibility(option.request, tools)
        if not verdict.feasible:
            continue
        option.verified = True
        verified.append(option)
    # Fewer changed fields first: the smallest repair should be the default.
    verified.sort(key=lambda o: (len(o.changes), sum(len(str(v)) for v in o.changes.values())))
    return verified[:limit]


def headroom(
    request: PlanRequest, *, tools: KnowledgeTools | None = None
) -> list[Negotiation]:
    """For a feasible but tight brief, show what a little more room would cost.

    This is not a repair: the request already passes the preflight. It is the
    other half of negotiation -- before generating, tell the user how close the
    brief sits to the theoretical floor, and let them decide whether to buy
    margin. No claim is made about what the extra room will produce; that
    depends on the planner and is measured after generation.
    """
    tools = tools or get_tools()
    req = request.normalized()
    report = check_feasibility(req, tools)
    if not report.feasible:
        return []

    minimums = report.minimums
    options: list[Negotiation] = []
    min_budget = int(minimums.get("min_budget_cny", 0))
    if min_budget <= req.budget_cny < min_budget + HEADROOM_BUDGET_CNY:
        target = min_budget + HEADROOM_BUDGET_CNY
        options.append(Negotiation(
            label=f"预算提高到 {target} 元（比最低成本多 {HEADROOM_BUDGET_CNY} 元）",
            changes={"budget_cny": target},
            request=replace(req, budget_cny=target),
            tradeoff=(
                f"多花 {target - req.budget_cny} 元留出余量；可用于升级妆造或给选点留空间，"
                "具体方案以生成结果为准"
            ),
        ))

    min_hours = float(minimums.get("min_hours", 0))
    if min_hours <= req.hours < min_hours + HEADROOM_HOURS and req.hours < 12:
        target_hours = min(12.0, min_hours + HEADROOM_HOURS)
        options.append(Negotiation(
            label=f"时长延长到 {target_hours:g} 小时（比最低时长多 {HEADROOM_HOURS:g} 小时）",
            changes={"hours": target_hours},
            request=replace(req, hours=target_hours),
            tradeoff=(
                f"多留 {target_hours - req.hours:g} 小时；可用于妆造或转场缓冲，"
                "具体方案以生成结果为准"
            ),
        ))

    verified = [o for o in options if check_feasibility(o.request, tools).feasible]
    return verified

