"""Pre-generation feasibility checks: a second decision we refuse to delegate to an LLM.

Some briefs cannot be satisfied at all: the budget is below the cheapest
styling, the booking is too short for makeup + transfer + one shoot, the city
is not in the knowledge base, or must_include contradicts avoid. Asking a model
to "try anyway" guarantees a plausible-looking plan that fails validation. So
these are detected deterministically BEFORE generation. See ADR 0007.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

from .constraints import (
    EARLIEST_START_MINUTES,
    MIN_FEASIBLE_HOURS,
    MIN_TRANSFER_COST_CNY,
    MIN_TRANSFER_MINUTES,
    PREMIUM_STYLING,
    STYLING_FLOOR_MINUTES,
    finish_by_minutes,
    min_shoot_block_minutes,
    styling_minutes_for,
    wants_premium_styling,
)
from .errors import KnowledgeError
from .models import PlanRequest, fmt_minutes, to_minutes


@dataclass
class FeasibilityIssue:
    code: str
    message: str
    shortfall: str
    suggestion: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FeasibilityReport:
    feasible: bool
    reasons: list[FeasibilityIssue] = field(default_factory=list)
    minimums: dict[str, Any] = field(default_factory=dict)

    @property
    def headline(self) -> str:
        return "；".join(reason.message for reason in self.reasons)

    def to_dict(self) -> dict[str, Any]:
        return {
            "feasible": self.feasible,
            "headline": self.headline,
            "reasons": [reason.to_dict() for reason in self.reasons],
            "minimums": dict(self.minimums),
        }


_ISO_DATE_SHAPE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _is_iso_date(value: str) -> bool:
    """True only for an existing calendar day written exactly as YYYY-MM-DD.

    `strptime("%Y-%m-%d")` accepted "2026-5-1" (unpadded), which then blew up much
    later in `KnowledgeTools.light_window` as a 500 rather than as the documented
    `DATE_INVALID` refusal. `date.fromisoformat` fixes the padding but is not
    enough on its own: 3.11+ also accepts "20261004" and "2026-W01-1" while 3.10
    does not, and this project promises identical behaviour on 3.10-3.13 (ADR
    0006). The shape check pins the format; `fromisoformat` validates the day.
    """
    if not isinstance(value, str) or not _ISO_DATE_SHAPE.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def check_feasibility(request: PlanRequest, tools: Any) -> FeasibilityReport:
    """Return a structured verdict. Pure function of the brief + knowledge base."""
    req = request.normalized()
    reasons: list[FeasibilityIssue] = []
    city_ids = tools.city_ids()

    # Two styling tiers exist in the knowledge base: `price_cny[0]` is the
    # compressed package, `price_cny[1]` the full one. The tier is opt-in via
    # `preferences` and never inferred, and the floor has to follow it -- a
    # premium brief judged against the compressed floor would be certified and
    # then priced hundreds of yuan higher by the planner (ADR 0032).
    premium = wants_premium_styling(req.preferences)
    min_styling = min(tools.style_price(style, premium) for style in tools.styles())
    locations = tools.locations(req.city) if req.city in city_ids else []
    # The floor has to be computed over the places this brief can actually use.
    # It used to be taken over *all* locations in the city, so a brief that
    # excluded every free spot still "passed" the budget check while the only
    # remaining venue cost 120 CNY -- `negotiation.tradeoffs()` then offered
    # "keep one outdoor spot" as a verified option and generation failed with
    # BUDGET_EXCEEDED. A verified option that cannot be generated is worse than
    # no option: the user is told the plan works and then told it does not.
    avoided = {str(item).strip() for item in req.avoid if str(item).strip()}
    usable = [item for item in locations if item["id"] not in avoided]
    required_ids = {str(item).strip() for item in req.must_include if str(item).strip()}
    if required_ids:
        # Every required place is mandatory, so their prices are the floor;
        # they can also serve as the shoot location, so nothing is added on top.
        min_location = sum(
            int(item["cost_cny"]) for item in usable if item["id"] in required_ids
        )
    else:
        min_location = min((int(item["cost_cny"]) for item in usable), default=0)
    min_budget = min_styling + min_location + MIN_TRANSFER_COST_CNY

    # The standard tier can be trapped in the studio too. A 1.5-hour booking is
    # 90 minutes: the compressed styling block already takes 60 and one minimum
    # shoot block 30, leaving nothing for the 20-minute transfer to an outdoor
    # spot. The planner then shoots in the styling venue, and that studio's fee
    # belongs in the floor, exactly as in the premium case. Before this, 1.5h
    # briefs were certified at 350 CNY while their only executable plan costs
    # 750-850 -> BUDGET_EXCEEDED. Found by sweeping hours {1.5, 2.5, 3, 5, 8,
    # 10, 12} x budgets x dates: 195 of 2520 briefs were certified but not
    # deliverable.
    studio_bound = False
    studio_name = ""
    studio_style_price = 0
    studio_fee = 0
    if not premium and req.city in city_ids and not required_ids:
        try:
            standard_style = tools.best_style_for(
                req.styles, req.budget_cny, min_location, premium=False
            )
        except KnowledgeError:
            # Budget too tight for even the cheapest styling: the round floor
            # below already refuses the brief, and pricing a studio against a
            # style the picker cannot afford would make `minimums` depend on
            # a budget the client does not have (2h/100 said 750, wrong).
            standard_style = None
        if standard_style is not None:
            style_total = int(standard_style["makeup_minutes"]) + int(
                standard_style["costume_minutes"]
            )
            makeup_minutes = styling_minutes_for(style_total, req.hours)
            shoot_floor = min_shoot_block_minutes(req.hours)
            styling_price = tools.style_price(standard_style, False)
            indoor = tools.search_locations(
                req.city, indoor=True, exclude=req.avoid, limit=1
            )
            studio = indoor[0] if indoor else None
            if studio is not None:
                available = int(req.hours * 60)
                venue_budget = req.budget_cny - styling_price - MIN_TRANSFER_COST_CNY
                reachable = False
                for item in usable:
                    if item["indoor"] or int(item["cost_cny"]) > venue_budget:
                        continue
                    try:
                        gap = tools.estimate_transfer(req.city, studio["id"], item["id"])
                    except KnowledgeError:
                        gap = MIN_TRANSFER_MINUTES
                    if makeup_minutes + gap + shoot_floor <= available:
                        reachable = True
                        break
                if not reachable:
                    studio_fee = int(studio.get("cost_cny", 0))
                    studio_style_price = styling_price
                    studio_name = str(studio.get("name", studio["id"]))
                    studio_floor = styling_price + studio_fee + MIN_TRANSFER_COST_CNY
                    if studio_floor > min_budget:
                        min_budget = studio_floor
                        studio_bound = True

    if req.city not in city_ids:
        reasons.append(
            FeasibilityIssue(
                code="UNSUPPORTED_CITY",
                message=f"知识库中没有城市 {req.city!r}",
                shortfall=f"可用城市：{', '.join(city_ids)}",
                suggestion="改用知识库内的城市，或先在 locations.json 里补充该城市",
            )
        )

    if req.budget_cny < min_budget:
        if studio_bound:
            budget_message = (
                f"预约 {req.hours:g} 小时只够在妆造地「{studio_name}」拍：妆造 "
                f"{studio_style_price} 元 + 影棚 {studio_fee} 元 + 转场 "
                f"{MIN_TRANSFER_COST_CNY} 元 = {min_budget} 元，"
                f"高于预算 {req.budget_cny} 元"
            )
            budget_suggestion = (
                f"把预算提高到至少 {min_budget} 元，或延长预约，给去外景的转场留出时间"
            )
        else:
            budget_message = (
                f"预算 {req.budget_cny} 元低于最低可执行方案成本 {min_budget} 元"
            )
            budget_suggestion = (
                f"把预算提高到至少 {min_budget} 元，或改用最简妆造套餐与免费场景"
            )
        reasons.append(
            FeasibilityIssue(
                code="BUDGET_BELOW_MINIMUM",
                message=budget_message,
                shortfall=f"还差 {min_budget - req.budget_cny} 元",
                suggestion=budget_suggestion,
            )
        )

    if req.hours < MIN_FEASIBLE_HOURS:
        reasons.append(
            FeasibilityIssue(
                code="TIME_BELOW_MINIMUM",
                message=(f"预约时长 {req.hours} 小时不足以完成"
                         f"「妆造 → 转场 → 拍摄」最短闭环"),
                shortfall=f"至少需要 {MIN_FEASIBLE_HOURS} 小时",
                suggestion=(f"把预约延长到 {MIN_FEASIBLE_HOURS} 小时以上，"
                            "或改为纯室内单场景拍摄"),
            )
        )

    if not _is_iso_date(req.date):
        reasons.append(
            FeasibilityIssue(
                code="DATE_INVALID",
                message=f"日期 {req.date!r} 不是合法的 YYYY-MM-DD",
                shortfall="无法确定季节、日照与黄金光线窗口",
                suggestion="按 2026-10-04 这样的格式填写日期（含真实存在的日）",
            )
        )

    conflicting = sorted(set(req.must_include) & set(req.avoid))
    if conflicting:
        reasons.append(
            FeasibilityIssue(
                code="CONFLICTING_CONSTRAINTS",
                message=f"同一地点既被要求包含又被排除：{', '.join(conflicting)}",
                shortfall="约束互相矛盾，无法同时满足",
                suggestion="从 must_include 或 avoid 里移除冲突的地点 id",
            )
        )

    known = {item["id"] for item in locations}
    unknown_required = sorted(set(req.must_include) - known) if req.city in city_ids else []
    if unknown_required:
        reasons.append(
            FeasibilityIssue(
                code="UNKNOWN_REQUIRED_LOCATION",
                message=f"必去地点不在知识库中：{', '.join(unknown_required)}",
                shortfall="无法为不存在的地点安排行程",
                suggestion="改用知识库内的地点 id，或先在 locations.json 里补充",
            )
        )

    if known and known <= set(req.avoid):
        reasons.append(
            FeasibilityIssue(
                code="ALL_LOCATIONS_EXCLUDED",
                message="该城市的全部地点都被 avoid 排除，没有任何可用场地",
                shortfall=f"可用地点数 {len(known - set(req.avoid))}",
                suggestion="从 avoid 里移除至少一个地点，或换一座城市",
            )
        )

    # Arithmetic the other checks do not cover: the required places each carry
    # their own dwell time, and two of them can add up to more than the booking
    # once styling and transfers are counted. The planner used to discover this
    # only after generation, by dropping one required place -- producing a
    # plausible plan that then failed MISSING_REQUIRED_LOCATION. A brief no plan
    # can satisfy should be refused, not half-executed.
    #
    # The estimate is deliberately optimistic, because the question is "does any
    # plan exist", not "does the ideal plan fit". Two details decide whether this
    # refuses impossible briefs or merely annoying ones:
    #
    # - dwell time uses the minimum shoot block, not the location's suggested
    #   duration. `min_minutes` is how long a place deserves, not the least that
    #   can be shot there; treating it as a floor rejected a two-hour booking of
    #   a ninety-minute wall that the planner can cover in sixty.
    # - styling uses the floor rather than the style's standard duration, and one
    #   transfer sits between places rather than one per place.
    required_places = [item for item in locations if item["id"] in set(req.must_include)]
    if required_places:
        shoot_minutes = sum(min_shoot_block_minutes(req.hours) for _ in required_places)
        styling = STYLING_FLOOR_MINUTES
        transfer = MIN_TRANSFER_MINUTES * max(0, len(required_places) - 1)
        # The planner styles at the indoor studio and travels from there to the
        # first required place; that hop belongs to the minimum route too.
        # Without it, hangzhou 1.5h + lingyin_temple was certified feasible
        # (60 styling + 30 shoot = 90 = the whole booking) while the real route
        # needs 60 + 40 + 30 = 130 minutes -- generation emitted a shoot block
        # ending before it started. Found by sweeping 1.5h x must_include.
        first_hop = 0
        if req.city in city_ids:
            indoor = tools.search_locations(
                req.city, indoor=True, exclude=req.avoid, limit=1
            )
            if indoor:
                try:
                    first_hop = tools.estimate_transfer(
                        req.city, indoor[0]["id"], required_places[0]["id"]
                    )
                except KnowledgeError:
                    first_hop = MIN_TRANSFER_MINUTES
        transfer += first_hop
        needed = shoot_minutes + styling + transfer
        available = int(req.hours * 60)
        if available < needed:
            reasons.append(
                FeasibilityIssue(
                    code="TIME_BELOW_REQUIRED_LOCATIONS",
                    message=(
                        f"{len(required_places)} 个必去地点至少需 {shoot_minutes} 分钟拍摄，"
                        f"加最少妆造 {styling} 分钟、转场 {transfer} 分钟，共 {needed} 分钟，"
                        f"超过预约的 {available} 分钟"
                    ),
                    shortfall=f"还差 {needed - available} 分钟",
                    suggestion="延长预约，或从 must_include 里去掉一个地点",
                )
            )

    # A premium booking buys the full styling block and generation never
    # compresses it, so a booking too short to hold it has to be refused here.
    # Certifying it and then overrunning the timeline is exactly the "verified
    # but unbuildable" failure ADR 0024 exists to prevent.
    if premium:
        try:
            premium_style = tools.best_style_for(
                req.styles, req.budget_cny, min_location, premium=True
            )
        except KnowledgeError:
            premium_style = None  # the budget check below already refused this
        if premium_style is not None:
            full_styling = int(premium_style["makeup_minutes"]) + int(
                premium_style["costume_minutes"]
            )
            shoot_floor = min_shoot_block_minutes(req.hours)
            needed = full_styling + shoot_floor
            available = int(req.hours * 60)
            indoor = (
                tools.search_locations(req.city, indoor=True, exclude=req.avoid, limit=1)
                if req.city in city_ids
                else []
            )
            studio = indoor[0] if indoor else None
            if available < needed:
                reasons.append(
                    FeasibilityIssue(
                        code="TIME_BELOW_PREMIUM_STYLING",
                        message=(
                            f"{premium_style['name']}完整妆造 {full_styling} 分钟"
                            f"加最短拍摄 {shoot_floor} 分钟共 {needed} 分钟，"
                            f"超过预约的 {available} 分钟"
                        ),
                        shortfall=f"还差 {needed - available} 分钟",
                        suggestion="延长预约，或去掉「妆造升级」改用压缩档",
                    )
                )
            elif studio is not None and required_places:
                # The planner styles indoors (the studio is its default makeup
                # venue) and then travels to every required place. A compressed
                # styling block leaves enough slack for the old hand-waved
                # bound; a full one does not, so the route is priced as the
                # knowledge base actually estimates it. Found by the tier axis
                # of tway_lab: hangzhou / 2h / must_paid / upgrade certified
                # feasible, then the planner emitted a shoot block ending
                # before it started (transfer 40 min into a 5-min slack).
                hop = 0
                prev = studio["id"]
                for place in required_places:
                    try:
                        hop += tools.estimate_transfer(req.city, prev, place["id"])
                    except KnowledgeError:
                        hop += MIN_TRANSFER_MINUTES
                    prev = place["id"]
                with_route = needed + shoot_floor * (len(required_places) - 1) + hop
                if available < with_route:
                    reasons.append(
                        FeasibilityIssue(
                            code="TIME_BELOW_PREMIUM_STYLING",
                            message=(
                                f"{premium_style['name']}完整妆造 {full_styling} 分钟，"
                                f"加 {len(required_places)} 个必去地点拍摄 "
                                f"{shoot_floor * len(required_places)} 分钟与转场 {hop} 分钟，"
                                f"共 {with_route} 分钟，超过预约的 {available} 分钟"
                            ),
                            shortfall=f"还差 {with_route - available} 分钟",
                            suggestion="延长预约，或去掉「妆造升级」改用压缩档",
                        )
                    )
            elif studio is not None:
                # A full styling block can leave too little time to travel
                # anywhere: then the shoot has to happen in the styling venue
                # itself, and that venue's fee becomes a real floor. The old
                # floor was the cheapest free outdoor spot plus one transfer,
                # which certified a 2-hour 800-CNY upgrade whose studio alone
                # costs 400 on top of the 650 styling (ADR 0032 follow-up).
                hops: list[int] = []
                for item in usable:
                    if not item["indoor"]:
                        try:
                            hops.append(
                                tools.estimate_transfer(req.city, studio["id"], item["id"])
                            )
                        except KnowledgeError:
                            hops.append(MIN_TRANSFER_MINUTES)
                min_hop = min(hops) if hops else None
                if min_hop is None or available < needed + min_hop:
                    styling_price = tools.style_price(premium_style, True)
                    studio_cost = int(studio.get("cost_cny", 0))
                    floor = styling_price + studio_cost + MIN_TRANSFER_COST_CNY
                    if req.budget_cny < floor:
                        reasons.append(
                            FeasibilityIssue(
                                code="BUDGET_BELOW_MINIMUM",
                                message=(
                                    f"升级档完整妆造 {full_styling} 分钟占满预约，拍摄只能在"
                                    f"妆造地「{studio.get('name', studio['id'])}」进行：妆造 "
                                    f"{styling_price} 元 + 影棚 {studio_cost} 元 + 转场 "
                                    f"{MIN_TRANSFER_COST_CNY} 元 = {floor} 元，"
                                    f"高于预算 {req.budget_cny} 元"
                                ),
                                shortfall=f"还差 {floor - req.budget_cny} 元",
                                suggestion=(
                                    f"把预算提高到至少 {floor} 元，或去掉「妆造升级」"
                                    "改用压缩档，留出转场去外景的时间"
                                ),
                            )
                        )

    # A deadline preference ("17:00前结束"), or a morning-finish phrase
    # ("上午收工" / "中午前", noon), is a hard rule in the validator. The
    # planner schedules backwards from min(sunset, that moment) and never
    # opens before 09:00, so the day it can use is [09:00, that moment]. A
    # window shorter than the smallest sensible plan -- the styling block the
    # chosen style gets for this booking plus one minimum shoot block -- can
    # not host any plan; refuse it with the arithmetic instead of letting
    # generation emit negative-length blocks (PIPELINE_ERROR). A longer window
    # that is still shorter than the booked hours is fine: the planner lays
    # the day out inside the window it has. Found by sweeping deadline x
    # hours x tier.
    deadline = finish_by_minutes(req.preferences)
    if deadline is not None and req.city in city_ids and _is_iso_date(req.date):
        try:
            _, light_end = tools.light_window(req.date, req.city)
            latest_end = min(deadline, to_minutes(light_end))
        except (KnowledgeError, ValueError):
            latest_end = deadline
        window = max(0, latest_end - EARLIEST_START_MINUTES)
        try:
            deadline_style = tools.best_style_for(
                req.styles, req.budget_cny, min_location, premium=premium
            )
        except KnowledgeError:
            deadline_style = None
        if deadline_style is not None:
            style_total = int(deadline_style["makeup_minutes"]) + int(
                deadline_style["costume_minutes"]
            )
            makeup_minutes = (
                style_total if premium else styling_minutes_for(style_total, req.hours)
            )
            shoot_floor = min_shoot_block_minutes(req.hours)
            styling_price = tools.style_price(deadline_style, premium)
            # The squeezed day can be spent in two shapes: travel from the
            # styling studio to an affordable outdoor spot, or shoot at the
            # studio itself (no transfer, but its fee has to fit the budget).
            # Whichever shape is affordable and quickest sets how long the
            # window has to be. A budget of 400 with 350 styling leaves zero
            # for a venue, so only the farthest free street qualifies and the
            # window has to hold its transfer too.
            indoor = (
                tools.search_locations(req.city, indoor=True, exclude=req.avoid, limit=1)
                if req.city in city_ids
                else []
            )
            studio = indoor[0] if indoor else None
            # A brief with required stops has to visit every one of them: the
            # shortest executable shape is that mandatory route (妆造 + hops
            # between the studio and the required places + one shoot block per
            # stop), not a single outdoor shoot. Without this, 7h + 上午收工 +
            # two required stops was certified feasible in a 180-minute window
            # while the route needs 妆造 + two hops + two shoots -> the last
            # shoot ended before it started (PIPELINE_ERROR).
            required_shape: int | None = None
            if required_places:
                route = shoot_floor * len(required_places)
                previous = studio["id"] if studio is not None else None
                for place in required_places:
                    if previous is not None:
                        try:
                            route += tools.estimate_transfer(req.city, previous, place["id"])
                        except KnowledgeError:
                            route += MIN_TRANSFER_MINUTES
                    previous = place["id"]
                required_shape = makeup_minutes + route
            shapes: list[int] = []
            venue_budget = req.budget_cny - styling_price - MIN_TRANSFER_COST_CNY
            if studio is not None:
                studio_fee = int(studio["cost_cny"])
                if req.budget_cny >= styling_price + studio_fee + MIN_TRANSFER_COST_CNY:
                    shapes.append(makeup_minutes + shoot_floor)
                for item in usable:
                    if item["indoor"] or int(item["cost_cny"]) > venue_budget:
                        continue
                    try:
                        gap = tools.estimate_transfer(req.city, studio["id"], item["id"])
                    except KnowledgeError:
                        gap = MIN_TRANSFER_MINUTES
                    shapes.append(makeup_minutes + gap + shoot_floor)
            else:
                # No indoor studio is usable (it was avoided): the planner
                # styles at the first outdoor point and shoots right there,
                # with no transfer. Leaving `shapes` empty made the deadline
                # check silently skip -- beijing 6h + 10:00前结束 + avoid the
                # studio was certified feasible, then generation emitted
                # 09:00-10:45 makeup and a shoot 10:45-10:00 (PIPELINE_ERROR).
                for item in usable:
                    if item["indoor"] or int(item["cost_cny"]) > venue_budget:
                        continue
                    shapes.append(makeup_minutes + shoot_floor)
            if required_shape is not None:
                shapes = [required_shape]
            if shapes:
                min_schedule = min(shapes)
                if window < min_schedule:
                    reasons.append(
                        FeasibilityIssue(
                            code="TIME_BELOW_DEADLINE",
                            message=(
                                f"预约 {req.hours:g} 小时最省也要妆造 {makeup_minutes} 分钟"
                                f"加转场与最短拍摄共 {min_schedule} 分钟，但最早 "
                                f"{fmt_minutes(EARLIEST_START_MINUTES)} 开始、"
                                f"{fmt_minutes(latest_end)} 前须结束，只有 {window} 分钟"
                            ),
                            shortfall=f"还差 {min_schedule - window} 分钟",
                            suggestion=(
                                "把截止时间推迟到 "
                                f"{fmt_minutes(EARLIEST_START_MINUTES + min_schedule)} 之后，"
                                f"或把预约缩短到 {window / 60:g} 小时以内"
                            ),
                        )
                    )

    minimums = {
        "min_budget_cny": min_budget,
        "min_hours": MIN_FEASIBLE_HOURS,
        "min_styling_cny": min_styling,
        "styling_tier": PREMIUM_STYLING if premium else "standard",
        "min_location_cny": min_location,
        "transfer_cost_cny": MIN_TRANSFER_COST_CNY,
        "supported_cities": city_ids,
    }
    return FeasibilityReport(feasible=not reasons, reasons=reasons, minimums=minimums)
