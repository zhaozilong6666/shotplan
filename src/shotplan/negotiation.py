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

from .domain.constraints import PREMIUM_STYLING, wants_premium_styling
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
    if wants_premium_styling(req.preferences):
        # The upgrade is opt-in, so dropping it is a legitimate repair: a
        # booking too short to hold the full package is fixed by going back to
        # the compressed tier, not by silently stretching the booking.
        candidate = replace(
            req,
            preferences=[p for p in req.preferences if not wants_premium_styling([p])],
        )
        out.append(Negotiation(
            label="妆造改回压缩档",
            changes={"preferences": candidate.preferences},
            request=candidate,
            tradeoff="放弃完整妆造，改回压缩档：妆造分钟数缩短，费用按知识库下限计价",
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
        candidate = option
        verdict = check_feasibility(candidate.request, tools)
        # The budget floor depends on the style the picker chooses at that
        # budget (a 1.0h / 100 CNY brief reports 750, yet at 750 the picker
        # switches to the requested tang and the floor becomes 850). Follow
        # the floor the report names until the candidate verifies.
        for _ in range(3):
            if verdict.feasible:
                break
            other = [r for r in verdict.reasons if r.code != "BUDGET_BELOW_MINIMUM"]
            if other or "budget_cny" not in candidate.changes:
                break
            target = int(verdict.minimums.get("min_budget_cny", 0))
            if target <= candidate.request.budget_cny:
                break
            candidate = replace(
                candidate,
                request=replace(candidate.request, budget_cny=target),
                changes={**candidate.changes, "budget_cny": target},
            )
            verdict = check_feasibility(candidate.request, tools)
        if not verdict.feasible:
            continue
        candidate.verified = True
        verified.append(candidate)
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


def tradeoffs(
    request: PlanRequest, *, tools: KnowledgeTools | None = None
) -> list[Negotiation]:
    """Content-structure trade-offs for a feasible brief with several outdoor spots.

    ``headroom`` buys margin when the brief sits near the theoretical floor.
    This is the other axis: what the brief's *content* looks like under small
    structural changes. Measured by ``evals/tradeoff_lab.py`` (2026-12-15,
    5 cities x 6 variants, real planner runs): dropping one outdoor spot really
    reduces the outdoor count (5/5 cities) and travel minutes (45 -> 25);
    one extra hour really adds shooting minutes (189 -> 245) while styling
    barely moves; extra budget alone moves nothing at all (styling stayed
    126 minutes). So the expressive options are structural, not financial.

    Same contract as ``headroom``: every option is verified by re-running the
    preflight, and no claim is made about generated content beyond the
    request-level change.
    """
    tools = tools or get_tools()
    req = request.normalized()
    report = check_feasibility(req, tools)
    if not report.feasible:
        return []
    outdoor = [item for item in tools.locations(req.city) if not item["indoor"]]
    if len(outdoor) < 2:
        return []
    keep_item, drop_items = outdoor[0], outdoor[1:]
    drop = [item["id"] for item in drop_items]
    keep_name = keep_item["name"]
    options: list[Negotiation] = []
    longer_hours = min(12.0, req.hours + HEADROOM_HOURS) if req.hours < 12 else None

    fewer = replace(req, avoid=drop)
    if check_feasibility(fewer, tools).feasible:
        options.append(Negotiation(
            label=f"外景只保留 {keep_name}（其余 {len(drop)} 个不去）",
            changes={"avoid": drop},
            request=fewer,
            tradeoff=(
                f"外景从 {len(outdoor)} 个减到 1 个，转场更少、拍摄更集中；"
                "妆造时长与拍摄结构以生成结果为准"
            ),
        ))
    if longer_hours is not None:
        longer = replace(req, hours=longer_hours)
        if check_feasibility(longer, tools).feasible:
            options.append(Negotiation(
                label=f"时长延长到 {longer_hours:g} 小时",
                changes={"hours": longer_hours},
                request=longer,
                tradeoff=(
                    "多一小时，妆造基本不变，多出的时间主要进拍摄；"
                    "具体方案以生成结果为准"
                ),
            ))
    if options and longer_hours is not None:
        combined = replace(fewer, hours=longer_hours)
        if check_feasibility(combined, tools).feasible:
            options.append(Negotiation(
                label=f"外景只保留 {keep_name} + 时长 {longer_hours:g} 小时",
                changes={"avoid": drop, "hours": longer_hours},
                request=combined,
                tradeoff=(
                    "两个结构改动叠加：外景更少、拍摄时间更多；"
                    "妆造时长与拍摄结构以生成结果为准"
                ),
            ))
    options.sort(key=lambda o: (len(o.changes), sum(len(str(v)) for v in o.changes.values())))
    return options


def styling_upgrades(
    request: PlanRequest, *, tools: KnowledgeTools | None = None
) -> list[Negotiation]:
    """For a feasible brief on the compressed tier, price the full package.

    ``headroom`` buys margin and ``tradeoffs`` changes the content structure;
    neither can express "pay for the full styling package", which is why the
    2026-12-15 measurement saw "+300 CNY budget changes nothing" -- styling
    minutes stayed at 126 in every city. The tier is a request-level switch
    carried by ``preferences``: the same brief at the full tier gets the whole
    makeup + costume block (never compressed) and the top of the knowledge
    base's price range.

    Same contract as the other axes: the option is returned only when the
    preflight certifies the upgraded request, and the numbers quoted are the
    prices of the style the planner would actually pick, not a global floor.
    """
    tools = tools or get_tools()
    req = request.normalized()
    if wants_premium_styling(req.preferences):
        return []
    report = check_feasibility(req, tools)
    if not report.feasible:
        return []
    upgraded = replace(req, preferences=[*req.preferences, PREMIUM_STYLING])
    verdict = check_feasibility(upgraded, tools)
    if not verdict.feasible:
        return []
    reserved = int(report.minimums.get("min_location_cny", 0))
    style = tools.best_style_for(req.styles, req.budget_cny, reserved)
    basic = tools.style_price(style)
    full = tools.style_price(style, premium=True)
    return [Negotiation(
        label=f"妆造升级到{style['name']}完整档（{basic} → {full} 元）",
        changes={"preferences": upgraded.preferences},
        request=upgraded,
        tradeoff=(
            f"妆造与换装按 {int(style['makeup_minutes']) + int(style['costume_minutes'])} 分钟"
            f"完整排入、不再压缩，多花 {full - basic} 元；"
            "具体方案以生成结果为准"
        ),
    )]
