"""Offline, deterministic provider.

Two modes exist on purpose:

* ``good``  - a rule-based planner that respects every hard constraint. This is
  what makes the whole repository runnable with zero credentials.
* ``naive`` - a deliberately flawed planner that ignores time, transfers,
  budget and grounding. It is the regression baseline: if the eval harness
  cannot tell ``naive`` from ``good``, the eval harness is broken.

The naive mode is not a toy. It is the control group that proves the
validator and scorers measure something real.
"""

from __future__ import annotations

import json
import time
from typing import Any

from ..domain.constraints import (
    EARLIEST_START_MINUTES,
    MIN_TRANSFER_COST_CNY,
    MIN_TRANSFER_MINUTES,
    PREMIUM_STYLING,
    finish_by_minutes,
    min_shoot_block_minutes,
    styling_minutes_for,
    wants_premium_styling,
)
from ..domain.errors import KnowledgeError
from ..domain.models import PlanRequest, fmt_minutes
from ..domain.models import to_minutes as _to_minutes
from ..domain.transfer import estimate
from ..knowledge.tools import get_tools
from .base import GenerationResult

PHOTOGRAPHY_BASE_CNY = 300
TRANSFER_COST_CNY = MIN_TRANSFER_COST_CNY
EARLIEST_START = EARLIEST_START_MINUTES
MIN_SHOOT_MINUTES = 60


def _radius(location_id: str, places: list[dict[str, Any]]) -> int:
    """Minutes from the centre for a place, or the constant when it is unknown."""
    for place in places:
        if place.get("id") == location_id:
            return int(place.get("travel_min_from_center", MIN_TRANSFER_MINUTES))
    return MIN_TRANSFER_MINUTES


class MockProvider:
    name = "mock"

    def __init__(
        self,
        mode: str = "good",
        prompt_version: str | None = None,
        transfer_strategy: str = "kb",
    ) -> None:
        if mode not in ("good", "naive"):
            raise ValueError(f"unknown mock mode: {mode}")
        self.mode = mode
        # Offline providers do not consume prompts, but the version is recorded
        # in every trace so v1/v2 eval runs stay comparable (see ADR 0004).
        self.prompt_version = prompt_version or f"mock-{mode}-v1"
        # `kb` budgets the knowledge base's district-aware estimate, which is
        # the number the validator enforces; `fixed` reproduces the old
        # constant-length behaviour and exists for the mutation lab.
        self.transfer_strategy = transfer_strategy

    def generate(
        self,
        request: PlanRequest,
        context: dict[str, Any],
        repair_hint: str | None = None,
    ) -> GenerationResult:
        started = time.perf_counter()
        kb = get_tools()
        req = request.normalized()
        payload = (
            self._naive(req, context)
            if self.mode == "naive"
            else self._good(req, context, kb, repair_hint)
        )
        elapsed = (time.perf_counter() - started) * 1000
        text = json.dumps(payload, ensure_ascii=False)
        return GenerationResult(
            payload=payload,
            tokens_in=len(json.dumps(context, ensure_ascii=False)) // 4,
            tokens_out=len(text) // 4,
            cost_cny=0.0,
            duration_ms=elapsed,
            model=f"mock-{self.mode}",
            prompt_version=self.prompt_version,
            metadata={"mode": self.mode, "repair_hint_applied": bool(repair_hint)},
        )

    # ----------------------------------------------------------- point search ---
    @staticmethod
    def _combo_score(
        points: list[dict[str, Any]],
        req: PlanRequest,
        style: dict[str, Any],
        location_budget: int,
    ) -> float:
        """Score a candidate set on the goals a human would actually weigh.

        The previous planner hard-coded "one plain scene + one golden scene".
        That is a guess made once, not a choice made per brief: it cannot trade
        a crowd-free location against a nearer one, or notice that the requested
        style does not fit the tag mix at all.

        Weights are deliberately explicit so they can be argued with and tuned
        by the eval suite rather than buried in `if` branches.
        """
        if not points:
            return -1.0
        style_tags = {tag for tag in req.styles}
        tag_hits = sum(len(set(p["tags"]) & style_tags) for p in points)
        tag_total = max(1, len(points) * max(1, len(style_tags)))
        style_fit = tag_hits / tag_total

        prefs = " ".join(req.preferences)
        wants_quiet = any(w in prefs for w in ("人少", "安静", "小众", "避开人群"))
        quiet_ratio = sum(1 for p in points if p["crowd"] == "low") / len(points)
        crowd_fit = quiet_ratio if wants_quiet else 0.5 + 0.5 * quiet_ratio

        wants_morning = any(w in prefs for w in ("上午", "晨光", "中午前"))
        wants_evening = any(
            w in prefs for w in ("傍晚", "黄金光线", "夕阳", "氛围感", "黄金")
        )
        light_key = "morning" if wants_morning else "golden"
        if wants_morning or wants_evening:
            light_fit = sum(1 for p in points if light_key in p["best_light"]) / len(points)
        else:
            light_fit = sum(1 for p in points if p["best_light"]) / len(points)

        travel_total = sum(int(p["travel_min_from_center"]) for p in points)
        travel_fit = max(0.0, 1.0 - travel_total / 90.0)

        cost_total = sum(int(p["cost_cny"]) for p in points)
        wants_cheap = any(w in prefs for w in ("控制预算", "省钱", "便宜", "性价比", "少花钱"))
        if location_budget <= 0:
            budget_fit = 0.0 if cost_total > 0 else 1.0
        elif wants_cheap:
            # Cheap is the goal: spending less is strictly better, free is best.
            budget_fit = max(0.0, 1.0 - cost_total / location_budget)
        else:
            # Otherwise free scenes are a feature, not a failure. The earlier
            # "spend ~70% of the budget" target made the planner prefer paid
            # spots even when the user asked to save money.
            budget_fit = 1.0 if cost_total <= location_budget else 0.0

        distinct_tags = {tag for p in points for tag in p["tags"]}
        diversity = min(1.0, len(distinct_tags) / max(1, len(points) * 2))

        wants_nearby = any(w in prefs for w in ("少转场", "轻松", "就近", "少走路"))
        # Weights follow the requested trade-off instead of being fixed. Without
        # this, "save money" and "less travel" could only be expressed by
        # editing the user's budget/hours -- which is how the earlier version
        # ended up presenting plans that violated the brief.
        weights = {
            "style": 0.30, "light": 0.22, "crowd": 0.18,
            "travel": 0.14, "budget": 0.10, "diversity": 0.06,
        }
        if wants_nearby:
            weights.update(travel=0.36, diversity=0.02, style=0.26, light=0.20, crowd=0.12, budget=0.04)
        elif wants_cheap:
            weights.update(budget=0.30, diversity=0.02, style=0.26, light=0.20, crowd=0.14, travel=0.08)
        elif wants_quiet:
            weights.update(crowd=0.32, diversity=0.02, style=0.28, light=0.20, travel=0.10, budget=0.08)

        return (
            weights["style"] * style_fit
            + weights["light"] * light_fit
            + weights["crowd"] * crowd_fit
            + weights["travel"] * travel_fit
            + weights["budget"] * budget_fit
            + weights["diversity"] * diversity
        )

    def _choose_points(
        self,
        outdoor: list[dict[str, Any]],
        required: list[dict[str, Any]],
        count: int,
        req: PlanRequest,
        location_budget: int,
        style: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Enumerate feasible sets and keep the best-scoring one.

        With 6-8 candidate scenes the search space is tiny (<= 56 sets), so an
        exhaustive scan is both cheap and explainable -- no heuristic to argue
        about, and the evaluator can measure whether the weights are any good.
        Required locations stay in every set: the user asked for them.
        """
        style = style or {"id": (req.styles or ["tang"])[0]}
        required_ids = {item["id"] for item in required}
        pool = [x for x in outdoor if x["id"] not in required_ids]
        need = max(0, count - len(required))

        candidates: list[list[dict[str, Any]]] = []
        if need == 0:
            candidates = [list(required)]
        else:
            from itertools import combinations

            for combo in combinations(pool, need):
                candidates.append([*required, *combo])
        if not candidates:
            candidates = [list(required) or outdoor[:1]]

        # Feasibility first: never propose a set that cannot be paid for.
        affordable = [
            c for c in candidates
            if sum(int(p["cost_cny"]) for p in c) <= location_budget
        ]
        if not affordable and required:
            # Mandatory places stay even over budget; the validator reports
            # the overrun instead of silently dropping what the user asked for.
            affordable = [list(required)]
        if not affordable:
            # Nothing fits at this count. Falling back to `candidates` here used
            # to spend a budget that cannot cover `count` scenes: song styling
            # at 350 leaves 0 for locations in a 400-CNY brief, and forcing two
            # paid scenes turned a feasible brief into BUDGET_EXCEEDED. Signal
            # the caller to use one free scene instead.
            return []

        best = max(
            affordable,
            key=lambda c: (self._combo_score(c, req, style, location_budget), sorted(p["id"] for p in c)),
        )
        # The longest shoot block is the last one, so put the scene that best
        # matches the requested light there.
        wants_morning = any(w in " ".join(req.preferences) for w in ("上午", "晨光", "中午前"))
        light_key = "morning" if wants_morning else "golden"

        def light_rank(item: dict[str, Any]) -> int:
            return 0 if light_key in item["best_light"] else 1

        required_part = [p for p in best if p["id"] in required_ids]
        optional_part = sorted(
            (p for p in best if p["id"] not in required_ids),
            key=lambda p: (light_rank(p), -int(p["cost_cny"])),
        )
        return [*required_part, *optional_part][:count]

    # ------------------------------------------------------------------ good ---
    def _good(
        self,
        req: PlanRequest,
        context: dict[str, Any],
        kb: Any,
        repair_hint: str | None,
    ) -> dict[str, Any]:
        # `must_include` is a hard rule in the validator, so the offline planner
        # has to honour it too. Look the locations up in the whole city rather
        # than only in the retrieved candidates: a required place may not match
        # the requested style tags.
        all_locations = [x for x in kb.locations(req.city) if x["id"] not in req.avoid]
        required: list[dict[str, Any]] = []
        for location_id in req.must_include:
            item = next((x for x in all_locations if x["id"] == location_id), None)
            if item is not None and item not in required:
                required.append(item)
        # Mandatory venues are paid before styling: a 350-CNY song package plus
        # a required paid gate leaves nothing for the transfer inside a 400-CNY
        # brief, so the picker has to see that reservation now instead of the
        # validator reporting BUDGET_EXCEEDED after generation.
        required_cost = sum(int(item["cost_cny"]) for item in required)
        # A plan still needs somewhere to shoot. Without a mandatory venue the
        # cheapest usable one has to be paid for too (Kaifeng minus its free
        # street leaves a 29-CNY gate), so the style picker reserves it: song at
        # 350 left 0 for a venue in a 400-CNY brief and generation fell through
        # to a 380-CNY indoor studio while the preflight had promised 379 works.
        venue_floor = required_cost
        if not required:
            venue_floor = min((int(x["cost_cny"]) for x in all_locations), default=0)
        premium = wants_premium_styling(req.preferences)
        style = kb.best_style_for(
            req.styles, req.budget_cny, venue_floor, premium=premium
        )
        style_total = style["makeup_minutes"] + style["costume_minutes"]
        total_minutes = int(req.hours * 60)

        light_start, light_end = kb.light_window(req.date, req.city)
        latest_end = _to_minutes(light_end)
        deadline = finish_by_minutes(req.preferences)
        if deadline is not None:
            # A promised train is a hard rule in the validator. The reference
            # planner must not hand back a plan the validator would reject, so
            # it schedules backwards from the earlier of sunset and the
            # deadline (noon for a morning-finish brief).
            latest_end = min(latest_end, deadline)
        cursor = max(EARLIEST_START, latest_end - total_minutes)
        # Scheduling backwards only guarantees the session ends by `latest_end`
        # when the booking fits before it; a short booking cannot start early
        # enough, so the end is clamped as well. TIME_OVERRUN is then the
        # validator's honest verdict instead of a silently missed deadline.
        end_limit = min(cursor + total_minutes, latest_end)
        # A deadline (or a sunset that comes before the booking ends) can
        # shorten the day below the booked hours: the plan then has to be laid
        # out inside the window that exists, not the one that was booked.
        # Laid out against the booked length, the trailing blocks were clamped
        # to end_limit and ended before they started (PIPELINE_ERROR).
        span_minutes = end_limit - cursor

        # Shorten the styling block when the booking is short, and say so.
        # A premium booking buys the full package, so its block is never
        # compressed: the preflight has already refused any booking too short
        # to hold it (ADR 0032), which is why this branch needs no fallback.
        makeup_minutes = style_total if premium else styling_minutes_for(style_total, req.hours)
        assumptions: list[str] = []
        if req.styles and style["id"] not in req.styles:
            assumptions.append(
                f"预算 {req.budget_cny} 元需预留转场费用，妆造由 "
                f"{req.styles[0]} 降级为{style['name']}"
            )
        if makeup_minutes < style_total:
            assumptions.append(
                f"预约时长仅 {req.hours} 小时，妆造压缩为 {makeup_minutes} 分钟"
                f"（标准 {style_total} 分钟）"
            )
        if premium:
            assumptions.append(
                f"妆造按 {style['name']} 完整档计价 "
                f"{kb.style_price(style, premium)} 元（基础档 {kb.style_price(style)} 元）"
            )

        outdoor = [x for x in all_locations if not x["indoor"]]
        if not outdoor:
            outdoor = context["indoor_fallback"] or all_locations[:1]

        remaining = span_minutes - makeup_minutes
        # The validator's dwell floor shrinks with short bookings (30 minutes at
        # 2 hours, 60 at 4+), so a fixed 60 here rejected free outdoor spots a
        # short booking could legally shoot in half the time.
        shoot_block = min_shoot_block_minutes(req.hours)
        count = 2 if remaining >= 2 * (MIN_TRANSFER_MINUTES + MIN_SHOOT_MINUTES) else 1
        # `must_include` is a hard rule, so required places are never dropped to
        # meet `count`: the optional fill shrinks instead (see _choose_points).
        count = max(count, len(required))

        styling_cost = kb.style_price(style, premium)
        location_budget = max(0, req.budget_cny - styling_cost - TRANSFER_COST_CNY)
        points = self._choose_points(
            outdoor, required, count, req, location_budget, style
        )
        if not points:
            # `_choose_points` returns [] only when nothing affordable is left.
            # Forcing `outdoor[0]` here spent budget the brief does not have (a
            # 2-hour song booking in Kaifeng landed on a 120-CNY scene: 520 CNY
            # against 400) while the preflight had already said the brief was
            # fine. Leave `points` empty instead: the studio branch below shoots
            # at the styling venue and prices it honestly.
            free = [x for x in outdoor if int(x["cost_cny"]) == 0]
            points = free[:1]

        # Makeup happens at an indoor fallback when one is allowed. If the user
        # excluded the only studio, use the first allowed location instead of
        # silently violating the avoidance list.
        makeup_location_id = (
            (context["indoor_fallback"] or [{}])[0].get("id")
            or (points[0]["id"] if points else None)
            or (context["candidate_locations"] or [{}])[0].get("id", "indoor_studio")
        )
        if context["indoor_fallback"]:
            makeup_note = "室内妆造，避免户外补妆"
        else:
            makeup_note = "室内影棚被排除，妆造安排在首个外景集合点"

        def route_gap(route: list[str]) -> int:
            """Minutes the knowledge base says this route needs, floor included.

            The validator enforces the same estimate, so the planner must
            budget it: a route that "fits" on 20-minute hops but needs 25-40
            between districts is a TIME_OVERRUN waiting to happen.
            """
            need = 0
            for left, right in zip(route, route[1:], strict=False):
                try:
                    need += kb.estimate_transfer(req.city, left, right)
                except KnowledgeError:
                    need += MIN_TRANSFER_MINUTES
            return need

        # Drop trailing points until the route (makeup + transfers + blocks)
        # actually fits the booking, using KB estimates rather than the floor.
        # A required place is never dropped: `must_include` is a hard rule, so
        # the honest answer for a booking that cannot hold one is a shorter
        # shoot block, not a plan that silently omits what was asked for.
        required_ids = {item["id"] for item in required}

        def fits(route_points: list[dict[str, Any]]) -> bool:
            return makeup_minutes + route_gap(
                [makeup_location_id] + [p["id"] for p in route_points]
            ) + len(route_points) * shoot_block <= span_minutes

        while len(points) > 1 and not fits(points):
            if points[-1]["id"] in required_ids:
                break
            points = points[:-1]
        if points and not fits(points) and points[0]["id"] not in required_ids:
            # Even one point does not fit once the knowledge base's transfer
            # estimate is budgeted (a 1.5-hour booking is 60 minutes of
            # styling plus a 40-minute hop to a distant temple). Shooting at
            # the styling location itself is the honest answer, not a plan
            # that overruns the booking.
            points = []
        if not points and not required:
            # The top-scoring set failed the clock, but a closer scene may
            # still fit: retry singles by shortest hop before giving up and
            # shooting at the styling venue (whose KB price can dwarf the
            # brief -- a 2-hour Chengdu booking sat in a 400-CNY studio because
            # the scorer preferred a farther paid garden and the trim then
            # emptied the route).
            def gap_to(item: dict[str, Any]) -> int:
                return route_gap([makeup_location_id, item["id"]])

            affordable = [x for x in outdoor if int(x["cost_cny"]) <= location_budget]
            for candidate in sorted(
                affordable,
                key=lambda x: (gap_to(x), int(x["cost_cny"]), x["id"]),
            ):
                if fits([candidate]):
                    points = [candidate]
                    break

        shoot_total = remaining - route_gap(
            [makeup_location_id] + [p["id"] for p in points]
        )
        per_shoot = max(30, shoot_total // max(1, len(points)))

        loc_costs = sum(int(p["cost_cny"]) for p in points)
        studio: dict[str, Any] = {}
        studio_cost = 0
        if not points:
            # No outdoor point fits the booking: the shoot happens where the
            # styling happened, and that venue's own fee (a 380-420 CNY studio)
            # has to be reserved before the photography fee is sized. Without
            # this the plan spent the studio's rent twice: a 3-hour 1500-CNY
            # tang upgrade came out at 1650 (900 + 400 + 300 + 50) when 150
            # was all the budget left for photography.
            studio = kb.location(req.city, makeup_location_id or "") or {}
            studio_cost = int(studio.get("cost_cny", 0))
            loc_costs += studio_cost
        photography = min(
            PHOTOGRAPHY_BASE_CNY,
            max(0, req.budget_cny - styling_cost - loc_costs - TRANSFER_COST_CNY),
        )
        if photography < PHOTOGRAPHY_BASE_CNY:
            assumptions.append(
                f"预算 {req.budget_cny} 元内采用基础摄影档位（{photography} 元）"
            )

        slots: list[dict[str, Any]] = []
        style_ref = f"styles.json#{style['id']}"

        def push(
            start: int,
            end: int,
            activity: str,
            location_id: str,
            label: str,
            cost: int,
            refs: list[str],
            notes: str,
        ) -> None:
            slots.append(
                {
                    "start": fmt_minutes(start),
                    "end": fmt_minutes(end),
                    "activity": activity,
                    "location_id": location_id,
                    "label": label,
                    "cost_cny": cost,
                    "source_refs": refs,
                    "notes": notes,
                }
            )

        push(
            cursor, cursor + makeup_minutes, "makeup", makeup_location_id,
            f"{style['name']}妆造", styling_cost, [style_ref],
            f"含发型 {style['makeup_minutes']} 分钟、着装 {style['costume_minutes']} 分钟；"
            f"{style['notes']}；{makeup_note}",
        )
        cursor += makeup_minutes

        previous_radius = _radius(makeup_location_id, all_locations)
        previous_location_id = makeup_location_id
        for index, point in enumerate(points):
            ref = f"locations.json#{point['id']}"
            transfer_cost = TRANSFER_COST_CNY if index == 0 else 0
            here = int(point.get("travel_min_from_center", MIN_TRANSFER_MINUTES))
            if self.transfer_strategy == "fixed":
                # Keep the transfer length in this module's namespace: the
                # mutation lab patches `MIN_TRANSFER_MINUTES` here to prove the
                # validator catches a planner that drops transfers.
                gap = MIN_TRANSFER_MINUTES
            elif self.transfer_strategy == "kb":
                # The knowledge base's district-aware estimate is exactly what
                # the validator enforces, so schedule precisely that. Fall back
                # to the geometric estimate only for pairs the KB cannot price.
                try:
                    gap = max(
                        MIN_TRANSFER_MINUTES,
                        kb.estimate_transfer(req.city, previous_location_id, point["id"]),
                    )
                except KnowledgeError:
                    gap = max(
                        MIN_TRANSFER_MINUTES,
                        int(round(estimate(previous_radius, here, "rms"))),
                    )
            else:
                # A geometric estimate can land below the physical floor: two
                # places 10 minutes from the centre are 14 apart under rms. No
                # model should be allowed to schedule a transfer shorter than
                # the validator's minimum -- that is not an estimate, it is a bug.
                gap = max(
                    MIN_TRANSFER_MINUTES,
                    int(round(estimate(previous_radius, here, self.transfer_strategy))),
                )
            push(
                cursor, cursor + gap, "travel", point["id"],
                f"转场至{point['name']}", transfer_cost, [ref],
                f"按知识库估算至少 {gap} 分钟，含补妆与器材搬运",
            )
            cursor += gap
            previous_radius = here
            previous_location_id = point["id"]

            duration = per_shoot
            if index == len(points) - 1:
                duration = max(duration, end_limit - cursor)
                duration = max(30, duration)
            shoot_cost = int(point["cost_cny"]) + (photography if index == len(points) - 1 else 0)
            push(
                cursor, min(cursor + duration, end_limit), "shoot", point["id"],
                f"{point['name']}拍摄", shoot_cost, [ref],
                f"{point['notes']}；建议光线 {light_start}-{light_end}",
            )
            cursor = min(cursor + duration, end_limit)

        if not points:
            # No outdoor point fits the booking: shoot where the styling
            # happened, so the plan still has a shoot block, a citation and a
            # cost instead of silently producing a styling-only itinerary.
            # The validator prices a shoot block from the knowledge base, not
            # from what the plan declares, so a paid studio booked as a free
            # one surfaced as BUDGET_EXCEEDED after generation.
            push(
                cursor, end_limit, "shoot", makeup_location_id,
                f"{studio.get('name', '室内影棚')}拍摄", photography + studio_cost,
                [f"locations.json#{makeup_location_id}"],
                "外景转场超出预约时长，改为在妆造地拍摄；"
                f"建议光线 {light_start}-{light_end}",
            )
            cursor = end_limit

        fallback = (context["indoor_fallback"] or points or [{}])[0]
        fallback_id = fallback.get("id", "indoor_studio")
        # Alternatives must point at the CURRENT city, never a hard-coded id.
        quiet = next(
            (
                item
                for item in context["candidate_locations"]
                if item.get("crowd") == "low" and not item["indoor"]
            ),
            None,
        )
        crowd_id = quiet["id"] if quiet else fallback_id
        crowd_name = quiet["name"] if quiet else fallback.get("name", "室内影棚")
        total_cost = (
            styling_cost + photography + loc_costs + TRANSFER_COST_CNY
        )
        refs = [style_ref] + [f"locations.json#{p['id']}" for p in points]
        # A slot-level citation must be reflected at plan level: when no outdoor
        # point fits, the shoot block cites the styling venue, so the plan has
        # to cite it too or the traceability rules see an uncited reference.
        studio_ref = f"locations.json#{makeup_location_id}" if makeup_location_id else ""
        if not points and studio_ref and studio_ref not in refs:
            refs.append(studio_ref)
        included_required = [
            item["id"] for item in required if any(p["id"] == item["id"] for p in points)
        ]
        if included_required:
            assumptions.append("已按要求包含必去地点：" + ", ".join(included_required))
        assumptions.append(f"黄金光线按 {req.date} 所在季节估算为 {light_start}-{light_end}")
        if repair_hint:
            assumptions.append("本次为校验失败后的修复轮次")

        return {
            "slots": slots,
            "styling": {
                "style_id": style["id"],
                "name": style["name"],
                "tier": PREMIUM_STYLING if premium else "standard",
                "makeup_minutes": makeup_minutes,
                "costume_minutes": style["costume_minutes"],
            },
            "total_cost_cny": total_cost,
            "alternatives": [
                {
                    "trigger": "rain",
                    "description": f"遇雨或强风改至{fallback.get('name', '室内影棚')}，光线可控",
                    "location_id": fallback_id,
                },
                {
                    "trigger": "crowd",
                    "description": f"客流超预期时改去{crowd_name}，客流低且更从容",
                    "location_id": crowd_id,
                },
            ],
            "assumptions": assumptions,
            "source_refs": refs,
        }

    # ----------------------------------------------------------------- naive ---
    def _naive(self, req: PlanRequest, context: dict[str, Any]) -> dict[str, Any]:
        """A plausible-looking but unexecutable plan. Used as eval baseline."""
        candidates = context["candidate_locations"] or [{"id": "city_wall"}]
        first = candidates[0]["id"]
        return {
            "slots": [
                {"start": "08:00", "end": "08:30", "activity": "makeup",
                 "location_id": "indoor_studio", "label": "快速妆造", "cost_cny": 0, "notes": ""},
                {"start": "08:30", "end": "09:00", "activity": "shoot",
                 "location_id": first, "label": "第一组", "cost_cny": 0, "notes": ""},
                {"start": "09:00", "end": "10:00", "activity": "shoot",
                 "location_id": "big_wild_goose_pagoda", "label": "第二组", "cost_cny": 0, "notes": ""},
                {"start": "10:00", "end": "11:00", "activity": "shoot",
                 "location_id": "nonexistent_palace", "label": "第三组", "cost_cny": 0, "notes": ""},
                {"start": "11:00", "end": "19:00", "activity": "shoot",
                 "location_id": "datang_furong_garden", "label": "第四组", "cost_cny": 0, "notes": ""},
            ],
            "styling": {"style_id": "tang", "name": "唐制", "makeup_minutes": 30},
            "total_cost_cny": req.budget_cny * 2,
            "alternatives": [],
            "assumptions": [],
            "source_refs": [],
        }
