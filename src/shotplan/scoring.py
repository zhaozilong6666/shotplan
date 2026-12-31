"""The objective every planner optimises, in one place.

`MockProvider` and the exact optimal oracle (src/shotplan/oracle.py) must score
candidate scene sets with the SAME function: a gap measured against a different
objective is not a gap, it is two opinions. The weights are deliberately
explicit so they can be argued with and tuned by the eval suite rather than
buried in `if` branches. The coverage term (E73) fills long bookings with
scenes: without it the exact oracle's optimum was a single scene, which the
product tests and the transfer probes all disagree with.
"""

from __future__ import annotations

from typing import Any

from .domain.models import PlanRequest


def combo_score(
    points: list[dict[str, Any]],
    req: PlanRequest,
    style: dict[str, Any] | None,
    location_budget: int,
) -> float:
    """Score a candidate set on the goals a human would actually weigh.

    The previous planner hard-coded "one plain scene + one golden scene".
    That is a guess made once, not a choice made per brief: it cannot trade
    a crowd-free location against a nearer one, or notice that the requested
    style does not fit the tag mix at all.

    Order-independent by construction: two sets with the same scenes score
    identically whatever order the planner visits them in. Order only enters
    through the transfer-time feasibility check, which the oracle solves
    exactly (Held-Karp) and the planner heuristically.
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

    # Scene coverage: a 4.5-hour booking shot at a single temple is a thin
    # product, and the order-independent objective above could not see it --
    # the exact oracle's optimum for long briefs was one scene (E72 exposed
    # this). Reward filling the booking with scenes the schedule can hold;
    # short bookings get capacity 1, so the term is inert there.
    capacity = 2 if req.hours >= 4.0 else 1
    coverage = min(1.0, len(points) / capacity)
    coverage_weight = 0.10 if req.hours >= 4.0 else 0.0

    wants_nearby = any(w in prefs for w in ("少转场", "轻松", "就近", "少走路"))
    # Weights follow the requested trade-off instead of being fixed. Without
    # this, "save money" and "less travel" could only be expressed by
    # editing the user's budget/hours -- which is how the earlier version
    # ended up presenting plans that violated the brief.
    weights = {
        "style": 0.30 - coverage_weight, "light": 0.22, "crowd": 0.18,
        "travel": 0.14, "budget": 0.10, "diversity": 0.06,
        "coverage": coverage_weight,
    }
    if wants_nearby:
        weights.update(
            travel=0.36, diversity=0.02,
            style=0.26 - coverage_weight, light=0.20,
            crowd=0.12, budget=0.04, coverage=coverage_weight,
        )
    elif wants_cheap:
        weights.update(
            budget=0.30, diversity=0.02,
            style=0.26 - coverage_weight, light=0.20,
            crowd=0.14, travel=0.08, coverage=coverage_weight,
        )
    elif wants_quiet:
        weights.update(
            crowd=0.32, diversity=0.02,
            style=0.28 - coverage_weight, light=0.20,
            travel=0.10, budget=0.08, coverage=coverage_weight,
        )

    return (
        weights["style"] * style_fit
        + weights["light"] * light_fit
        + weights["crowd"] * crowd_fit
        + weights["travel"] * travel_fit
        + weights["budget"] * budget_fit
        + weights["diversity"] * diversity
        + weights["coverage"] * coverage
    )
