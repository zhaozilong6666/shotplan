"""Tests for the exact optimal oracle and the optimality gap lab.

The oracle's contract is mathematical: among hard-feasible scene sets it must
find the maximum of the shared objective. These tests check the contract on
real briefs plus randomized fuzz, and the lab's invariants on a reduced
sweep so the unit suite stays quick.
"""

from __future__ import annotations

import json
import random
import sys
from dataclasses import asdict
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from evals.run_eval import load_cases  # noqa: E402

from shotplan.agents import MockProvider  # noqa: E402
from shotplan.domain.constraints import MIN_TRANSFER_MINUTES  # noqa: E402
from shotplan.domain.models import PlanRequest  # noqa: E402
from shotplan.knowledge.tools import get_tools  # noqa: E402
from shotplan.oracle import solve_optimal  # noqa: E402
from shotplan.pipeline import run_plan  # noqa: E402
from shotplan.scoring import combo_score  # noqa: E402


def _fuzz_briefs(count: int, seed: int = 20270101) -> list[PlanRequest]:
    rng = random.Random(seed)
    kb = get_tools()
    hours_pool = (1.5, 2.0, 3.0, 4.0, 6.0, 8.0, 12.0)
    budget_pool = (0, 200, 500, 800, 1200, 1500, 2000, 3000)
    prefs = ["人少", "安静", "小众", "避开人群", "控制预算", "省钱", "性价比",
             "少转场", "轻松", "就近", "少走路", "傍晚", "黄金光线", "上午",
             "中午前", "上午收工", "17:00前结束"]
    briefs = []
    for _ in range(count):
        city = rng.choice(kb.city_ids())
        ids = sorted(kb.location_ids(city))
        must = [rng.choice(ids) for _ in range(rng.randint(0, 2))]
        avoid = [rng.choice(ids) for _ in range(rng.randint(0, 2))]
        briefs.append(
            PlanRequest(
                city=city,
                date=f"2027-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}",
                hours=rng.choice(hours_pool),
                budget_cny=rng.choice(budget_pool),
                styles=[rng.choice(sorted(kb.style_ids()))],
                preferences=rng.sample(prefs, rng.randint(0, 3)),
                must_include=list(dict.fromkeys(must)),
                avoid=list(dict.fromkeys(avoid)),
            )
        )
    return briefs


def test_oracle_never_scores_below_the_planner() -> None:
    """The oracle is exact, so on any brief where both chose scenes it must
    score at least as high as the planner under the same objective."""
    kb = get_tools()
    cases = load_cases()[:30]
    checked = 0
    for case in cases:
        req = PlanRequest.from_dict(case["request"])
        oracle = solve_optimal(req, kb)
        result = run_plan(req, provider=MockProvider(mode="good"), max_repairs=1)
        points = [
            kb.location(req.city, s.location_id)
            for s in result.plan.slots
            if s.activity == "shoot" and not kb.location(req.city, s.location_id)["indoor"]
        ]
        if not oracle.feasible or oracle.n_points == 0 or not points:
            continue
        style = kb.best_style_for(req.styles, req.budget_cny, 0)
        location_budget = max(0, req.budget_cny - kb.style_price(style) - 50)
        planner_score = combo_score(points, req, style, location_budget)
        assert oracle.score >= planner_score - 1e-9, (case["id"], oracle.score, planner_score)
        checked += 1
    assert checked >= 10, "sweep must actually compare scene plans"


def test_oracle_feasible_solutions_respect_hard_constraints() -> None:
    """A feasible oracle solution must satisfy the same hard rules the
    validator enforces: transfer floors, booking length, budget."""
    kb = get_tools()
    for req in _fuzz_briefs(40):
        sol = solve_optimal(req, kb)
        if not sol.feasible or sol.n_points == 0:
            continue
        for left, right in zip(sol.route, sol.route[1:], strict=False):
            assert kb.estimate_transfer(req.city, left, right) >= MIN_TRANSFER_MINUTES
        # The makeup -> first scene hop is inside sol.transfer_minutes (Held-Karp
        # starts there), so only the inter-scene legs are checked pair by pair.
        assert sol.styling_minutes + sol.transfer_minutes + sum(sol.minutes) <= sol.span_minutes + 1
        assert sol.location_cost <= max(0, req.budget_cny - sol.styling_cost - 50)


def test_oracle_keeps_every_required_location() -> None:
    kb = get_tools()
    for req in _fuzz_briefs(30, seed=42):
        sol = solve_optimal(req, kb)
        if not sol.feasible or sol.n_points == 0:
            continue
        chosen = {p["id"] for p in sol.points}
        for location_id in req.must_include:
            # avoid wins over must_include in the KB pipeline (the validator's
            # AVOIDED_LOCATION is hard); a fuzzed brief can ask for both.
            if location_id in kb.location_ids(req.city) and location_id not in req.avoid:
                assert location_id in chosen, (req.city, location_id, chosen)


def test_lab_invariants_on_reduced_sweep() -> None:
    """The full lab runs 380 briefs; the unit suite runs a reduced sweep and
    asserts the same invariants (no oracle-below-planner, baselines hold)."""
    from evals.optimal_gap_lab import BASELINE_MAX_GAP, BASELINE_MEAN_GAP, run_lab

    result = run_lab(cases=load_cases()[:20], fuzz_count=10, seeds=(7,), min_cases=15)
    assert not result["problems"], result["problems"]
    assert len(result["case_gaps"]) + len(result["fuzz_gaps"]) >= 20
    for row in [*result["cases"], *result["fuzz"]]:
        if row["gap"] is not None:
            assert row["gap"] >= -1e-9, row
    assert result["case_mean"] <= BASELINE_MEAN_GAP + 1e-9
    assert result["case_max"] <= BASELINE_MAX_GAP


def test_mock_combo_score_is_the_shared_objective() -> None:
    """The refactor must not have changed the planner's objective: MockProvider
    and the oracle score candidate sets with the very same function."""
    kb = get_tools()
    req = PlanRequest(city="xian", date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])
    points = [kb.location("xian", i) for i in ("qinglong_temple", "guangren_temple")]
    style = kb.style("tang")
    assert MockProvider._combo_score(points, req, style, 1100) == combo_score(points, req, style, 1100)


def test_oracle_caps_scene_count(monkeypatch: pytest.MonkeyPatch) -> None:
    """Held-Karp is exponential; the cap is what keeps the oracle exact and
    bounded. A brief with more required scenes than the cap is refused, not
    approximated -- no real city reaches the cap, so the constant itself is
    under test here."""
    import shotplan.oracle as oracle_mod

    monkeypatch.setattr(oracle_mod, "MAX_LOCATIONS", 3)
    req = PlanRequest(
        city="xian",
        date="2026-10-04",
        hours=12,
        budget_cny=3000,
        styles=["tang"],
        must_include=[
            "qinglong_temple", "guangren_temple", "city_wall",
            "daming_palace",
        ],
    )
    sol = oracle_mod.solve_optimal(req)
    assert not sol.feasible
    assert sol.reason == "too_many_required_locations"


def test_oracle_repair_hint_fires_only_when_the_plan_is_suboptimal() -> None:
    """LLM+P made concrete: the repair hint carries the solver's answer.

    A plan whose scene set differs from the exact optimum gets a hint naming
    the better set; a plan already at the optimum (the offline planner) gets
    nothing, so the deterministic path is untouched.
    """
    from shotplan.domain.models import Plan, TimeSlot
    from shotplan.oracle import oracle_repair_hint

    req = PlanRequest(city="xian", date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])
    optimal = run_plan(req, provider=MockProvider(mode="good"), max_repairs=1).plan
    assert oracle_repair_hint(req, optimal) is None, (
        "the offline planner sits at the optimum; the hint must stay silent"
    )

    suboptimal = Plan(
        city="xian",
        date="2026-10-04",
        slots=[
            TimeSlot(start="09:00", end="10:30", activity="makeup", location_id="indoor_studio"),
            TimeSlot(start="11:00", end="12:30", activity="shoot", location_id="shuyuanmen"),
        ],
        styling={"style_id": "tang"},
    )
    hint = oracle_repair_hint(req, suboptimal)
    assert hint is not None and len(hint) > 20, "suboptimal plan must get a hint"
    assert "shuyuanmen" in hint, "the hint must name the plan's current scene"


@pytest.mark.parametrize("style_id", ["tang", "song", "ming", "republic", "weijin"])
def test_oracle_solves_every_style(style_id: str) -> None:
    kb = get_tools()
    req = PlanRequest(city="xian", date="2026-10-04", hours=6, budget_cny=1500, styles=[style_id])
    sol = solve_optimal(req, kb)
    assert sol.feasible, sol.reason
    assert sol.score > 0.0


def test_measure_real_scores_delivered_plan() -> None:
    """The real-model gap mode must score a delivered plan against the oracle."""
    from evals.optimal_gap_lab import EPS, measure_real
    from evals.run_eval import load_cases

    kb = get_tools()
    case = next(c for c in load_cases() if c["id"].startswith("C0"))
    req = PlanRequest.from_dict(case["request"])
    result = run_plan(req, provider=MockProvider(mode="good"), max_repairs=1)
    plan = asdict(result.plan)
    row = measure_real(plan, case, kb)
    assert row["gap"] is None or row["gap"] >= -EPS
    assert "invariant_broken" not in row
    assert "scene_match" in row, "attribution key must be present"


def test_run_real_reads_sidecar(tmp_path) -> None:
    """run_real must read a sidecar JSONL and keep the oracle>=real invariant."""
    from evals.optimal_gap_lab import run_real
    from evals.run_eval import load_cases

    case = next(c for c in load_cases() if c["id"].startswith("C0"))
    req = PlanRequest.from_dict(case["request"])
    result = run_plan(req, provider=MockProvider(mode="good"), max_repairs=1)
    sidecar = tmp_path / "plans.jsonl"
    sidecar.write_text(
        json.dumps({"case_id": case["id"], "plan": asdict(result.plan)}),
        encoding="utf-8",
    )
    summary = run_real(sidecar)
    assert summary["n"] == 1
    assert summary["problems"] == []


def test_oracle_hint_env_switch(monkeypatch) -> None:
    """SHOTPLAN_ORACLE_HINT=0 ablates the hint (E77 A/B); default stays on."""
    from shotplan.pipeline import oracle_hint_enabled

    monkeypatch.setenv("SHOTPLAN_ORACLE_HINT", "0")
    assert oracle_hint_enabled() is False
    monkeypatch.setenv("SHOTPLAN_ORACLE_HINT", "1")
    assert oracle_hint_enabled() is True
    monkeypatch.delenv("SHOTPLAN_ORACLE_HINT")
    assert oracle_hint_enabled() is False, "off by default: E77 showed no effect and it costs 45ms/plan"


def test_oracle_gen_injection(monkeypatch) -> None:
    """SHOTPLAN_ORACLE_GEN=1 appends the exact-optimal scene set to the
    generation prompt (E79); default off leaves the prompt untouched."""
    from shotplan.agents.prompts import build_user_prompt

    req = PlanRequest(city="xian", date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])
    context = {"city_name": "西安"}
    monkeypatch.setenv("SHOTPLAN_ORACLE_GEN", "1")
    with_suggestion = build_user_prompt(req, context, None)
    assert "SOLVER SUGGESTION" in with_suggestion
    monkeypatch.delenv("SHOTPLAN_ORACLE_GEN")
    without = build_user_prompt(req, context, None)
    assert "SOLVER SUGGESTION" not in without


def test_oracle_matches_exhaustive_enumeration() -> None:
    """Independent check: brute-force all subsets must agree with Held-Karp.

    Feasibility is trivial here (no must/avoid, budget above every scene's
    cost, hours above every scene's length), so the exhaustive search and the
    DP share only the objective and the transfer-time bound -- if both pick
    the same subset, the DP state machine is exercising the same optimum.
    """
    from itertools import combinations

    from shotplan.scoring import combo_score

    kb = get_tools()
    for city in ("xian", "suzhou"):
        ids = sorted(kb.location_ids(city))[:12]
        req = PlanRequest(
            city=city, date="2026-10-04", hours=12, budget_cny=99999, styles=["tang"]
        )
        style = kb.style("tang")
        best_score, best_set = None, None
        for size in range(len(ids) + 1):
            for combo in combinations(ids, size):
                points = [kb.location(city, i) for i in combo]
                minutes = sum(p["min_minutes"] for p in points)
                transfers = (
                    (len(points) - 1)
                    * kb.estimate_transfer(city, points[0]["id"], points[-1]["id"])
                    if len(points) > 1
                    else 0
                )
                if minutes + transfers > 12 * 60:
                    continue
                score = combo_score(points, req, style, 99999)
                if best_score is None or score > best_score:
                    best_score, best_set = score, set(combo)
        sol = solve_optimal(req, kb)
        assert sol.feasible, sol.reason
        assert sol.score == pytest.approx(best_score, abs=1e-6), (
            f"{city}: DP {sol.score} != exhaustive {best_score}"
        )
        assert {p["id"] for p in sol.points} == best_set


def test_oracle_pool_includes_indoor_scenes() -> None:
    """C48 finding: an indoor scene can outscore every outdoor scene; the
    oracle must be able to pick it (an outdoor-only pool let a museum plan
    beat the 'optimum')."""
    kb = get_tools()
    req = PlanRequest(city="luoyang", date="2026-01-10", hours=6, budget_cny=1500, styles=["ming"])
    sol = solve_optimal(req, kb)
    assert sol.feasible, sol.reason
    assert sol.points and sol.points[0]["id"] == "luoyang_museum", (
        f"oracle picked {[p['id'] for p in sol.points]}, expected the indoor museum"
    )
