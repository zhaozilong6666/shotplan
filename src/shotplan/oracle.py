"""Exact optimal oracle for the planning objective.

The validator asks "is this plan executable?"; this module asks the harder
question the literature keeps surfacing: "how far is this plan from the best
executable plan there is?" -- COMPASS (arXiv:2510.07043) measures exactly
that gap for LLM travel planners (feasible 70-90% vs optimal 20-60%), and
TRIP-PAL (arXiv:2406.10196) finds LLM-built itineraries 1.19x worse in
utility than the best alternative. Static hard-pass rates saturate long before
that question gets asked, which is why this module exists.

With at most nine scene points per brief the instance is small enough to
solve exactly: Held-Karp over subsets, standard library only, no new
dependency. The oracle shares MockProvider's objective (``shotplan.scoring``)
and its hard-constraint set (budget floor, ``must_include``, ``avoid``,
booking length, knowledge-base transfer floors), so a measured gap compares
like with like -- a plan scoring below the oracle is not "a bit worse", it
provably leaves value on the table.

What is deliberately NOT modelled here: soft quality rules (shoot-block
floor, light placement, alternatives, source refs). Those decide which plans
a human would *prefer*; the oracle decides which plan is *best under the
stated objective among hard-feasible ones*. The gap lab reports both numbers
so the two never get confused.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations
from typing import Any

from .domain.constraints import (
    EARLIEST_START_MINUTES,
    MIN_TRANSFER_COST_CNY,
    MIN_TRANSFER_MINUTES,
    finish_by_minutes,
    min_shoot_block_minutes,
    styling_minutes_for,
    wants_premium_styling,
)
from .domain.errors import KnowledgeError
from .domain.models import PlanRequest, to_minutes
from .knowledge.tools import KnowledgeTools, get_tools
from .scoring import combo_score

# Held-Karp is O(2^n * n^2); at 9 nodes that is ~46k states, sub-second in
# pure Python. Cities carry 8-9 outdoor scenes, so the cap only ever binds
# when must_include stacks required scenes on top of the pool.
MAX_LOCATIONS = 9

PHOTOGRAPHY_BASE_CNY = 300


@dataclass
class OracleSolution:
    """The oracle's answer for one brief."""

    feasible: bool
    reason: str
    score: float
    points: list[dict[str, Any]] = field(default_factory=list)
    route: list[str] = field(default_factory=list)
    minutes: list[int] = field(default_factory=list)
    styling_minutes: int = 0
    styling_cost: int = 0
    transfer_minutes: int = 0
    transfer_cost: int = 0
    location_cost: int = 0
    photography: int = 0
    total_cost: int = 0
    span_minutes: int = 0

    @property
    def n_points(self) -> int:
        return len(self.points)


def _transfer_matrix(kb: KnowledgeTools, city: str, ids: list[str]) -> list[list[int]]:
    size = len(ids)
    matrix = [[0] * size for _ in range(size)]
    for i, left in enumerate(ids):
        for j, right in enumerate(ids):
            if i == j:
                continue
            try:
                matrix[i][j] = kb.estimate_transfer(city, left, right)
            except KnowledgeError:
                matrix[i][j] = MIN_TRANSFER_MINUTES
    return matrix


def _shortest_route(
    kb: KnowledgeTools, city: str, start: str, nodes: list[str]
) -> tuple[int, list[str]]:
    """Held-Karp: cheapest closed walk from `start` visiting every node.

    Returns (minutes, visiting order of `nodes` only; `start` is implied).
    """
    if not nodes:
        return 0, []
    size = len(nodes)
    dist = _transfer_matrix(kb, city, [start, *nodes])
    full = (1 << size) - 1
    # dp[mask][last] = cheapest cost to have visited `mask` ending at `last`.
    dp = [[float("inf")] * size for _ in range(1 << size)]
    parent = [[-1] * size for _ in range(1 << size)]
    for i in range(size):
        dp[1 << i][i] = dist[0][i + 1]
    for mask in range(1 << size):
        for last in range(size):
            base = dp[mask][last]
            if base == float("inf"):
                continue
            for nxt in range(size):
                if mask >> nxt & 1:
                    continue
                nxt_mask = mask | (1 << nxt)
                cost = base + dist[last + 1][nxt + 1]
                if cost < dp[nxt_mask][nxt]:
                    dp[nxt_mask][nxt] = cost
                    parent[nxt_mask][nxt] = last
    end = min(range(size), key=lambda i: dp[full][i])
    cost = dp[full][end]
    route: list[str] = []
    mask, last = full, end
    while last != -1:
        route.append(nodes[last])
        prev = parent[mask][last]
        mask ^= 1 << last
        last = prev
    route.reverse()
    return int(cost), route


def oracle_repair_hint(
    req: PlanRequest, plan: Any, kb: KnowledgeTools | None = None
) -> str | None:
    """LLM+P pattern made concrete: hand the repairing model the solver's answer.

    When the plan's scene set is not the exact optimum, the repair hint can say
    which feasible set scores best under the brief's own objective -- instead of
    only listing validator complaints. Returns None when there is nothing useful
    to say (oracle infeasible, plan has no scenes, or the plan already matches
    the optimum -- the offline planner is there, so the deterministic path is
    untouched in practice).
    """
    kb = kb or get_tools()
    request = req.normalized()
    scene_ids: set[str] = set()
    for slot in plan.slots:
        if slot.activity != "shoot":
            continue
        item = kb.location(request.city, slot.location_id)
        if item is not None and not item["indoor"]:
            scene_ids.add(slot.location_id)
    if not scene_ids:
        return None
    sol = solve_optimal(request, kb)
    if not sol.feasible or sol.n_points == 0:
        return None
    best_ids = {p["id"] for p in sol.points}
    if best_ids == scene_ids:
        return None
    names = "、".join(
        f"{p['name']}（{p['id']}）" for p in sol.points[:4]
    )
    return (
        f"精确求解器建议：本 brief 在预算/转场/时长约束下得分最高的可行场景组合是 "
        f"{names}（当前方案选了 {sorted(scene_ids) or '无外景'}）。"
        f"若硬约束允许，把场景换成这一组合可把方案质量分从当前水平提到最优。"
    )


def solve_optimal(req: PlanRequest, kb: KnowledgeTools | None = None) -> OracleSolution:
    """The exact optimum for one brief under the shared objective."""
    kb = kb or get_tools()
    request = req.normalized()
    city = request.city
    avoided = set(request.avoid)

    locations = [x for x in kb.locations(city) if x["id"] not in avoided]
    if not locations:
        return OracleSolution(False, "no_known_location_in_city", -1.0)

    required = []
    for location_id in request.must_include:
        item = next((x for x in locations if x["id"] == location_id), None)
        if item is not None and item not in required:
            required.append(item)
    if len(required) > MAX_LOCATIONS:
        return OracleSolution(False, "too_many_required_locations", -1.0)

    # Styling happens at an indoor venue when one is allowed; mirror the
    # planner's makeup location so transfer accounting matches.
    studio = next((x for x in locations if x.get("indoor")), None)
    makeup_id = str(studio["id"]) if studio else str(locations[0]["id"])

    premium = wants_premium_styling(request.preferences)
    venue_floor = sum(int(x["cost_cny"]) for x in required) or (
        min(int(x["cost_cny"]) for x in locations) if locations else 0
    )
    try:
        style = kb.best_style_for(request.styles, request.budget_cny, venue_floor, premium=premium)
    except KnowledgeError as exc:
        return OracleSolution(False, f"budget_cannot_cover_styling: {exc}", -1.0)
    style_total = int(style["makeup_minutes"]) + int(style["costume_minutes"])
    styling_minutes = style_total if premium else styling_minutes_for(style_total, request.hours)
    styling_cost = kb.style_price(style, premium)

    location_budget = max(0, request.budget_cny - styling_cost - MIN_TRANSFER_COST_CNY)

    light_end = to_minutes(kb.light_window(request.date, city)[1])
    deadline = finish_by_minutes(request.preferences)
    if deadline is not None:
        light_end = min(light_end, deadline)
    cursor = max(EARLIEST_START_MINUTES, light_end - int(request.hours * 60))
    span = int(max(0, min(int(request.hours * 60), light_end - cursor)))

    shoot_floor = min_shoot_block_minutes(request.hours)
    if span < styling_minutes + shoot_floor:
        return OracleSolution(False, "window_too_short_for_styling", -1.0)

    # Every known location is a candidate scene (indoor included): combo_score
    # does not distinguish, and real plans do shoot museums -- an outdoor-only
    # pool let a museum plan outscore the "optimum" (C48).
    pool = [x for x in locations if x not in required]
    pool = [
        x for x in pool
        if int(x["cost_cny"]) <= location_budget and x["id"] not in {p["id"] for p in required}
    ]
    pool = pool[: max(0, MAX_LOCATIONS - len(required))]

    best: OracleSolution | None = None
    fallback: OracleSolution | None = None
    for k in range(0, len(pool) + 1):
        for combo in combinations(pool, k):
            points = [*required, *combo]
            cost = sum(int(p["cost_cny"]) for p in points)
            if cost > location_budget:
                continue
            if not required and not points:
                continue
            ids = [p["id"] for p in points]
            transfer, route = _shortest_route(kb, city, makeup_id, ids)
            if styling_minutes + transfer + len(points) * shoot_floor > span:
                if fallback is None or combo_score(points, request, style, location_budget) > fallback.score:
                    total_shoot = max(0, span - styling_minutes - transfer)
                    per = total_shoot // max(1, len(points))
                    minutes = [per] * max(0, len(points) - 1)
                    if points:
                        minutes.append(total_shoot - per * max(0, len(points) - 1))
                    fallback = OracleSolution(
                        feasible=False,
                        reason="window_too_short_for_scenes",
                        score=combo_score(points, request, style, location_budget),
                        points=points,
                        route=route,
                        minutes=minutes,
                        styling_minutes=styling_minutes,
                        styling_cost=styling_cost,
                        transfer_minutes=transfer,
                        transfer_cost=MIN_TRANSFER_COST_CNY,
                        location_cost=cost,
                        photography=min(
                            PHOTOGRAPHY_BASE_CNY,
                            max(0, request.budget_cny - styling_cost - cost - MIN_TRANSFER_COST_CNY),
                        ),
                        total_cost=styling_cost + cost + MIN_TRANSFER_COST_CNY,
                        span_minutes=span,
                    )
                continue
            total_shoot = span - styling_minutes - transfer
            per = total_shoot // len(points)
            minutes = [per] * (len(points) - 1)
            minutes.append(total_shoot - per * (len(points) - 1))
            score = combo_score(points, request, style, location_budget)
            candidate = OracleSolution(
                feasible=True,
                reason="",
                score=score,
                points=points,
                route=route,
                minutes=minutes,
                styling_minutes=styling_minutes,
                styling_cost=styling_cost,
                transfer_minutes=transfer,
                transfer_cost=MIN_TRANSFER_COST_CNY,
                location_cost=cost,
                photography=min(
                    PHOTOGRAPHY_BASE_CNY,
                    max(0, request.budget_cny - styling_cost - cost - MIN_TRANSFER_COST_CNY),
                ),
                total_cost=styling_cost + cost + MIN_TRANSFER_COST_CNY + min(
                    PHOTOGRAPHY_BASE_CNY,
                    max(0, request.budget_cny - styling_cost - cost - MIN_TRANSFER_COST_CNY),
                ),
                span_minutes=span,
            )
            if best is None or score > best.score:
                best = candidate

    if best is not None:
        return best
    if fallback is not None:
        return fallback
    if required and sum(int(p["cost_cny"]) for p in required) > location_budget:
        return OracleSolution(False, "budget_cannot_cover_required", -1.0)
    if not pool and not required:
        studio_cost = int(studio["cost_cny"]) if studio else 0
        if styling_cost + studio_cost + MIN_TRANSFER_COST_CNY > request.budget_cny:
            return OracleSolution(False, "budget_cannot_cover_studio", -1.0)
        return OracleSolution(
            feasible=True,
            reason="",
            score=-1.0,
            points=[],
            styling_minutes=styling_minutes,
            styling_cost=styling_cost,
            location_cost=studio_cost,
            photography=min(
                PHOTOGRAPHY_BASE_CNY,
                max(0, request.budget_cny - styling_cost - studio_cost - MIN_TRANSFER_COST_CNY),
            ),
            total_cost=styling_cost + studio_cost + MIN_TRANSFER_COST_CNY,
            span_minutes=span,
        )
    return OracleSolution(False, "window_too_short_for_scenes", -1.0)
