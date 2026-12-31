""" optimality gap：离线规划器离「精确最优」有多远？

静态 hard-pass 已经饱和（80 例里绝大多数过），但「过了」不等于「好」。
COMPASS（arXiv:2510.07043）在 LLM 旅行规划上量到的正是这个 gap：可行率
70-90%，最优率只有 20-60%。本实验室把同一个问题搬到 shotplan：

* oracle = `shotplan.oracle.solve_optimal`，Held-Karp 子集 DP 在城市
  全部外景上求**精确最优**（预算、必去、排除、预约时长、KB 转场全部进
  约束），目标函数与规划器共用 `shotplan.scoring.combo_score`；
* planner = `run_plan(MockProvider(good))`，仓库自带的离线规划器；
* gap = oracle.score - planner.score（同 brief、同目标函数）。

gap 大 = 规划器把时间/预算花在了次优场景组合上；gap = 0 = 规划器已经
在这个目标函数下不可改进。随机 fuzz 覆盖 brief 维度（城市/日期/时长/
预算/风格/偏好/必去/排除），确认 gap 不是 80 个精选用例的运气。

不调模型，纯离线，结果可复现。

用法：
    python -m evals.optimal_gap_lab --write
    python -m evals.optimal_gap_lab --check
    python -m evals.optimal_gap_lab --real evals/out/<run>-plans.jsonl --write
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
from pathlib import Path
from typing import Any

from evals.run_eval import load_cases

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from shotplan.agents import MockProvider  # noqa: E402
from shotplan.domain.constraints import wants_premium_styling  # noqa: E402
from shotplan.domain.models import PlanRequest, TimeSlot  # noqa: E402
from shotplan.knowledge.tools import get_tools  # noqa: E402
from shotplan.oracle import solve_optimal  # noqa: E402
from shotplan.pipeline import run_plan  # noqa: E402
from shotplan.scoring import combo_score  # noqa: E402

DEFAULT_REPORT = REPO_ROOT / "docs" / "optimal-gap-lab-2027-01-01.md"
DEFAULT_REAL_REPORT = REPO_ROOT / "docs" / "real-model-gap.md"
CHALLENGE_FILE = REPO_ROOT / "evals" / "challenge" / "cases.jsonl"

FUZZ_COUNT = 300
FUZZ_SEEDS = (20270101,)
CHALLENGE_COUNT = 80
MIN_CASES = 40
# 基线由 --write 实测后钉死（2027-01-01：主集平均 0.0519 / 最大 0.2183，
# fuzz 平均 0.0308 / 最大 0.2018）。任何让 gap 变差的改动（改权重、换选点
# 逻辑）都会让本门禁变红；把它调低等于声称规划器已不可改进，需要新证据。
BASELINE_MEAN_GAP = 0.06
BASELINE_MAX_GAP = 0.30
EPS = 1e-9

PREFERENCE_POOL = [
    "人少", "安静", "小众", "避开人群", "控制预算", "省钱", "性价比",
    "少转场", "轻松", "就近", "少走路", "傍晚", "黄金光线", "上午",
    "中午前", "上午收工", "17:00前结束",
]
HOURS_POOL = (1.5, 2.0, 3.0, 4.0, 6.0, 8.0, 12.0)
BUDGET_POOL = (0, 200, 500, 800, 1200, 1500, 2000, 3000)


def _planner_row(req: PlanRequest, kb: Any) -> dict[str, Any]:
    """One planner run, reduced to what the gap needs."""
    result = run_plan(req, provider=MockProvider(mode="good"), max_repairs=1)
    plan = result.plan
    points: list[dict[str, Any]] = []
    for slot in plan.slots:
        if slot.activity != "shoot":
            continue
        item = kb.location(req.city, slot.location_id)
        if item is None:
            return {"ok": False, "reason": f"planner_point_unknown:{slot.location_id}"}
        points.append(item)
    style = next(
        (s for s in (kb.style(sid) for sid in req.styles) if s), None
    )
    styling_cost = kb.style_price(style, wants_premium_styling(req.preferences)) if style else 0
    location_budget = max(0, req.budget_cny - styling_cost - 50)
    score = combo_score(points, req, style, location_budget) if points else None
    return {
        "ok": True,
        "hard_pass": result.validation.hard_pass,
        "validation_score": round(result.validation.score, 4),
        "points": [p["id"] for p in points],
        "n_points": len(points),
        # The oracle optimises over outdoor scenes; a studio-only plan is a
        # different shape (the planner's last resort, not a scene choice), so
        # the gap is only measured when both sides actually chose scenes.
        "n_outdoor": sum(1 for p in points if not p.get("indoor")),
        "score": None if score is None else round(score, 6),
        "total_cost": plan.total_cost_cny,
    }


def measure_real(
    plan: dict[str, Any], case: dict[str, Any], kb: Any
) -> dict[str, Any]:
    """Score a real-model delivered plan against the exact-optimal oracle.

    The literature's central number (COMPASS: feasible 70-90% vs optimal 20-60%;
    TRIP-PAL: LLM plans 1.19x worse) applied to shotplan's real model: how far
    is the LLM's scene choice from the oracle on the same objective?
    """
    row: dict[str, Any] = {"label": case["id"], "city": case["request"]["city"]}
    try:
        req = PlanRequest.from_dict(case["request"])
        from shotplan.agents import validate as _validate
        from shotplan.domain.models import Plan as _Plan

        _plan = _Plan(
            slots=[TimeSlot.from_dict(s) for s in plan.get("slots", [])],
            styling=plan.get("styling") or {},
            total_cost_cny=plan.get("total_cost_cny", 0),
        )
        # The oracle's optimum is over hard-feasible plans; an infeasible real
        # plan (unknown location, overrun, budget breach) is not comparable --
        # its score can exceed the optimum because the constraints are not
        # being enforced on it.
        if not _validate(_plan, req, kb).hard_pass:
            row["reason"] = "real_plan_infeasible"
            row["gap"] = None
            return row
        slots = [TimeSlot.from_dict(s) for s in plan.get("slots", [])]
        scenes = [s for s in slots if s.activity == "shoot"]
        row["scene_ids"] = [s.location_id for s in scenes]
        if len(set(row["scene_ids"])) < len(row["scene_ids"]):
            # The oracle's subset DP can only express distinct-location plans;
            # a plan that shoots the same place twice scores higher under
            # combo_score but is not representable -- not comparable.
            row["reason"] = "duplicate_scenes_not_comparable"
        points: list[dict[str, Any]] = []
        for slot in scenes:
            item = kb.location(req.city, slot.location_id)
            if item is not None:
                points.append(item)
        styling = plan.get("styling") or {}
        style_sid = styling.get("style_id") or (req.styles[0] if req.styles else "")
        style = kb.style(style_sid) if style_sid else None
        styling_cost = (
            kb.style_price(style, wants_premium_styling(req.preferences))
            if style
            else 0
        )
        location_budget = max(0, req.budget_cny - styling_cost - 50)
        row.update(
            real_score=(
                round(combo_score(points, req, style, location_budget), 6)
                if points
                else None
            ),
            n_scenes=len(points),
        )
    except Exception as exc:  # a crashing plan is a finding, not a stop
        row.update(real_score=None, reason=f"real_error:{type(exc).__name__}")
    oracle = None
    try:
        oracle = solve_optimal(req, kb)  # type: ignore[arg-type]
        if oracle is not None:
            # A studio-only oracle (n_points=0, score sentinel -1.0) is a
            # category error against a scene-choosing plan -- no comparison,
            # same rule as the offline lab's studio_only_no_scene_comparison.
            if oracle.feasible and oracle.n_points >= 1:
                row.update(
                    oracle_score=round(oracle.score, 6),
                    oracle_feasible=True,
                )
            else:
                row.update(oracle_score=None, oracle_feasible=oracle.feasible)
            # Attribution (E78): same scene set as the oracle or not. If the
            # residual gap concentrates in scene_match=False cases, scene choice
            # drives it; if it survives in scene_match=True cases, duration
            # allocation / light windows do.
            if oracle.feasible and oracle.n_points >= 1:
                row["scene_match"] = (
                    {s.location_id for s in scenes}
                    == {p["id"] for p in oracle.points}
                )
    except Exception:
        pass
    gap = None
    if (
        "reason" not in row
        and row.get("real_score") is not None
        and row.get("oracle_score") is not None
        and row.get("oracle_feasible")
        and row.get("n_scenes", 0) >= 1
    ):
        if row["oracle_score"] + EPS < row["real_score"]:
            row["invariant_broken"] = (
                f"oracle {row['oracle_score']} < real {row['real_score']}"
            )
        gap = round(row["oracle_score"] - row["real_score"], 6)
    row["gap"] = gap
    return row


def run_real(plans_path: str | Path) -> dict[str, Any]:
    """Measure the real model's delivered plans (sidecar JSONL) vs the oracle."""
    kb = get_tools()
    cases = {c["id"]: c for c in load_cases()}
    rows: list[dict[str, Any]] = []
    problems: list[str] = []
    for line in Path(plans_path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        case = cases.get(record["case_id"])
        if case is None:
            problems.append(f"{record['case_id']}: case not found in evals/cases")
            continue
        rows.append(measure_real(record["plan"], case, kb))
    for row in rows:
        if "invariant_broken" in row:
            problems.append(f"{row['label']}: {row['invariant_broken']}")
    gaps = [r["gap"] for r in rows if r["gap"] is not None]
    by_city: dict[str, list[float]] = {}
    for row in rows:
        if row["gap"] is not None:
            by_city.setdefault(row["city"], []).append(row["gap"])
    return {
        "rows": rows,
        "n": len(rows),
        "n_measured": len(gaps),
        "mean": statistics.fmean(gaps) if gaps else None,
        "median": statistics.median(gaps) if gaps else None,
        "max": max(gaps) if gaps else None,
        "zero": sum(1 for g in gaps if g <= EPS),
        "city_stats": {
            city: {
                "n": len(gs),
                "mean": statistics.fmean(gs),
                "zero": sum(1 for g in gs if g <= EPS),
            }
            for city, gs in sorted(by_city.items())
        },
        "problems": problems,
    }


def _fuzz_case(rng: random.Random, kb: Any) -> PlanRequest:
    city = rng.choice(kb.city_ids())
    month = rng.randint(1, 12)
    day = rng.randint(1, 28)
    styles = [rng.choice(sorted(kb.style_ids())) for _ in range(rng.randint(1, 2))]
    ids = sorted(kb.location_ids(city))
    must, avoid = [], []
    for _ in range(rng.randint(0, 2)):
        pick = rng.choice(ids)
        if pick not in must:
            must.append(pick)
    for _ in range(rng.randint(0, 2)):
        pick = rng.choice(ids)
        if pick not in must and pick not in avoid:
            avoid.append(pick)
    return PlanRequest(
        city=city,
        date=f"2027-{month:02d}-{day:02d}",
        hours=rng.choice(HOURS_POOL),
        budget_cny=rng.choice(BUDGET_POOL),
        styles=list(dict.fromkeys(styles)),
        preferences=rng.sample(PREFERENCE_POOL, rng.randint(0, 3)),
        must_include=must,
        avoid=avoid,
    )


def measure(
    req: PlanRequest, kb: Any, *, label: str = ""
) -> dict[str, Any]:
    """Measure one brief; returns a row (never raises on planner/oracle input)."""
    row: dict[str, Any] = {"label": label, "city": req.city}
    try:
        planner = _planner_row(req, kb)
    except Exception as exc:  # a crashing planner is a finding, not a stop
        planner = {"ok": False, "reason": f"planner_error:{type(exc).__name__}"}
    row["planner"] = planner
    try:
        oracle = solve_optimal(req, kb)
        row["oracle"] = {
            "feasible": oracle.feasible,
            "reason": oracle.reason,
            "score": round(oracle.score, 6),
            "points": [p["id"] for p in oracle.points],
            "n_points": oracle.n_points,
        }
    except Exception as exc:
        row["oracle"] = {
            "feasible": False,
            "reason": f"oracle_error:{type(exc).__name__}",
            "score": None,
            "points": [],
            "n_points": 0,
        }
    gap = None
    if (
        planner.get("ok")
        and planner.get("score") is not None
        and row["oracle"]["score"] is not None
        and row["oracle"]["feasible"]
        and planner.get("n_outdoor", 0) >= 1
        and row["oracle"]["n_points"] >= 1
    ):
        if row["oracle"]["score"] + EPS < planner["score"]:
            row["invariant_broken"] = (
                f"oracle {row['oracle']['score']} < planner {planner['score']}"
            )
        gap = round(row["oracle"]["score"] - planner["score"], 6)
    elif planner.get("ok") and row["oracle"]["score"] is not None:
        # Both sides legitimately shot at a studio: comparing a scene set
        # against a studio plan is not a gap, it is a category error.
        row["reason"] = "studio_only_no_scene_comparison"
    row["gap"] = gap
    return row


def run_lab(
    cases: list[dict[str, Any]] | None = None,
    *,
    fuzz_count: int = FUZZ_COUNT,
    seeds: tuple[int, ...] = FUZZ_SEEDS,
    min_cases: int = MIN_CASES,
) -> dict[str, Any]:
    kb = get_tools()
    loaded = load_cases() if cases is None else cases
    case_rows = [
        measure(PlanRequest.from_dict(case["request"]), kb, label=case["id"])
        for case in loaded
    ]
    fuzz_rows: list[dict[str, Any]] = []
    for seed in seeds:
        rng = random.Random(seed)
        for i in range(fuzz_count):
            row = measure(_fuzz_case(rng, kb), kb, label=f"fuzz-{seed}-{i:03d}")
            fuzz_rows.append(row)
    # The 320 blind challenge briefs are independent of the main set (the miner
    # never saw expected outputs); measuring the gap there rules out "the main
    # 80 just got lucky". Informational: no baseline gate, the oracle>=planner
    # invariant still applies.
    challenge_rows: list[dict[str, Any]] = []
    if CHALLENGE_FILE.exists():
        raw = [
            json.loads(line)
            for line in CHALLENGE_FILE.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        challenge_rows = [
            measure(PlanRequest.from_dict(c["request"]), kb, label=c["id"])
            for c in raw[:CHALLENGE_COUNT]
        ]
    gaps = [r["gap"] for r in case_rows if r["gap"] is not None]
    fuzz_gaps = [r["gap"] for r in fuzz_rows if r["gap"] is not None]
    challenge_gaps = [r["gap"] for r in challenge_rows if r["gap"] is not None]
    problems: list[str] = []
    for row in [*case_rows, *fuzz_rows, *challenge_rows]:
        if "invariant_broken" in row:
            problems.append(f"{row['label']}: {row['invariant_broken']}")
        if row["oracle"]["score"] is None or not row["oracle"]["feasible"]:
            if not row["oracle"]["reason"]:
                problems.append(f"{row['label']}: oracle infeasible without a reason")
    if len(gaps) < min_cases:
        problems.append(f"measured cases {len(gaps)} < {min_cases}")
    if gaps:
        mean_gap = statistics.fmean(gaps)
        max_gap = max(gaps)
        if mean_gap > BASELINE_MEAN_GAP + EPS:
            problems.append(
                f"mean optimality gap {mean_gap:.4f} > baseline {BASELINE_MEAN_GAP}"
            )
        if max_gap > BASELINE_MAX_GAP:
            problems.append(f"max optimality gap {max_gap:.4f} > baseline {BASELINE_MAX_GAP}")
    # Per-city breakdown: the lab's headline number hides which cities the
    # planner serves well and which it does not (E74: kaifeng's free-street
    # scenes make single-scene optima trivial there, xian's temple district
    # does not). Informational only -- no gate, the oracle>=planner invariant
    # above already covers every row.
    by_city: dict[str, list[float]] = {}
    for row in [*case_rows, *fuzz_rows, *challenge_rows]:
        if row["gap"] is not None:
            by_city.setdefault(row["city"], []).append(row["gap"])
    city_stats = {
        city: {
            "n": len(gaps),
            "mean": statistics.fmean(gaps),
            "median": statistics.median(gaps),
            "max": max(gaps),
            "zero": sum(1 for g in gaps if g <= EPS),
        }
        for city, gaps in sorted(by_city.items())
    }
    return {
        "cases": case_rows,
        "fuzz": fuzz_rows,
        "challenge": challenge_rows,
        "case_gaps": gaps,
        "fuzz_gaps": fuzz_gaps,
        "case_mean": statistics.fmean(gaps) if gaps else None,
        "case_median": statistics.median(gaps) if gaps else None,
        "case_max": max(gaps) if gaps else None,
        "case_zero": sum(1 for g in gaps if g <= EPS),
        "fuzz_mean": statistics.fmean(fuzz_gaps) if fuzz_gaps else None,
        "fuzz_median": statistics.median(fuzz_gaps) if fuzz_gaps else None,
        "fuzz_max": max(fuzz_gaps) if fuzz_gaps else None,
        "fuzz_zero": sum(1 for g in fuzz_gaps if g <= EPS),
        "challenge_gaps": challenge_gaps,
        "challenge_mean": statistics.fmean(challenge_gaps) if challenge_gaps else None,
        "challenge_median": statistics.median(challenge_gaps) if challenge_gaps else None,
        "challenge_max": max(challenge_gaps) if challenge_gaps else None,
        "challenge_zero": sum(1 for g in challenge_gaps if g <= EPS),
        "city_stats": city_stats,
        "n_cases": len(case_rows),
        "n_fuzz": len(fuzz_rows),
        "n_challenge": len(challenge_rows),
        "problems": problems,
    }


def _fmt(value: float | None) -> str:
    return "—" if value is None else f"{value:.4f}"


def _gap_table(rows: list[dict[str, Any]], limit: int | None = None) -> list[str]:
    shown = rows if limit is None else rows[:limit]
    lines = [
        "| 用例 | 城市 | 规划器分 | oracle 分 | gap | 规划器场景数 | oracle 场景数 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in shown:
        planner, oracle = row["planner"], row["oracle"]
        lines.append(
            f"| {row['label']} | {row['city']} | "
            f"{planner.get('score') if planner.get('ok') else '—'} | "
            f"{oracle['score'] if oracle['score'] is not None else '—'} | "
            f"{row['gap'] if row['gap'] is not None else '—'} | "
            f"{planner.get('n_points', '—')} | {oracle['n_points']} |"
        )
    return lines


def render(result: dict[str, Any]) -> str:
    problems = result["problems"]
    worst = sorted(
        (r for r in result["cases"] if r["gap"] is not None),
        key=lambda r: r["gap"],
        reverse=True,
    )[:5]
    lines = [
        "# optimality gap 实验室",
        "",
        "命令：`python -m evals.optimal_gap_lab --write`",
        "oracle = Held-Karp 精确最优（`src/shotplan/oracle.py`），目标函数与规划器共用",
        "`src/shotplan/scoring.py`；gap = oracle 分 − 规划器分，同 brief 同目标。",
        "",
        "## 结论摘要",
        "",
        f"- 主集 {result['n_cases']} 例：可测 gap {len(result['case_gaps'])} 例，"
        f"平均 {_fmt(result['case_mean'])}，中位数 {_fmt(result['case_median'])}，"
        f"最大 {_fmt(result['case_max'])}，gap=0（已达精确最优）"
        f"{result['case_zero']} 例",
        f"- 随机 fuzz {result['n_fuzz']} 例（seed {list(FUZZ_SEEDS)}）："
        f"平均 {_fmt(result['fuzz_mean'])}，中位数 {_fmt(result['fuzz_median'])}，"
        f"最大 {_fmt(result['fuzz_max'])}，gap=0 {result['fuzz_zero']} 例",
        f"- 盲测挑战集 {result['n_challenge']} 例（独立语料，前 "
        f"{CHALLENGE_COUNT} 条）：平均 {_fmt(result['challenge_mean'])}，"
        f"中位数 {_fmt(result['challenge_median'])}，"
        f"最大 {_fmt(result['challenge_max'])}，gap=0 {result['challenge_zero']} 例",
        "",
        "gap 的含义：规划器在同目标函数下可改进的余地。COMPASS（arXiv:2510.07043）"
        "在 LLM 旅行规划上量到可行 70-90% / 最优 20-60%；这里量的是离线规则规划器，",
        "它枚举全部组合却仍不等于精确最优——差距来自「固定 2 场景」启发式与"
        "逐块时长分配，oracle 会为每个 brief 重新求解。",
        "",
        "## 主集 gap 明细",
        "",
        *_gap_table(result["cases"]),
        "",
        "## gap 最大的五例（改进机会）",
        "",
        *_gap_table(worst),
        "",
        "## 随机 fuzz",
        "",
        f"- 覆盖：8 城 × 12 月 × {len(HOURS_POOL)} 档时长 × {len(BUDGET_POOL)} 档预算"
        f" × 5 风格 × {len(PREFERENCE_POOL)} 偏好关键词 × 必去/排除各 0-2",
        f"- gap=0 占比：{result['fuzz_zero']}/{len(result['fuzz_gaps'])}"
        f"（{result['fuzz_zero'] / max(1, len(result['fuzz_gaps'])) * 100:.1f}%）",
        "",
        "## 盲测挑战集（独立语料）",
        "",
        "320 条挑战 brief 由失败案例挖掘器生成、不看任何期望输出，与主集零重叠。"
        "gap 在这里复现即说明度量不是主集的运气；这里没有基线门禁，只守 oracle≥planner。",
        "",
        *_gap_table(result["challenge"], limit=10),
        "",
        "## 按城市分解",
        "",
        "主集 + fuzz + 挑战集合并后的 gap 分布：哪座城规划器服务得好、哪座城还有改进空间。",
        "",
        "| 城市 | 样本数 | 平均 gap | 中位数 | 最大 | gap=0 数 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for city, stat in result["city_stats"].items():
        lines.append(
            f"| {city} | {stat['n']} | {_fmt(stat['mean'])} | "
            f"{_fmt(stat['median'])} | {_fmt(stat['max'])} | {stat['zero']} |"
        )
    lines.append("")
    if problems:
        lines += ["## 违反的不变量", ""]
        lines += [f"- {problem}" for problem in problems]
        lines.append("")
    else:
        lines += [
            "全部不变量成立：oracle 分数不低于规划器（数学上必须）、"
            "可测例数达标、平均/最大 gap 未超基线。",
            "",
        ]
    return "\n".join(lines)


def render_real(result: dict[str, Any]) -> str:
    problems = result["problems"]
    worst = sorted(
        (r for r in result["rows"] if r["gap"] is not None),
        key=lambda r: r["gap"],
        reverse=True,
    )[:10]
    lines = [
        "# 真实模型 optimality gap",
        "",
        "命令：`python -m evals.optimal_gap_lab --real evals/out/<run>-plans.jsonl --write`",
        "sidecar 由 `evals.real_model_lab --write` 写出（真实模型交付的方案，"
        "不重跑不重付费）；gap = oracle 分 − 真实模型分，同 brief 同目标函数。",
        "",
        "## 结论摘要",
        "",
        f"- 真实模型交付方案 {result['n']} 例：可测 gap {result['n_measured']} 例，"
        f"平均 {_fmt(result['mean'])}，中位数 {_fmt(result['median'])}，"
        f"最大 {_fmt(result['max'])}，gap=0（已达精确最优）{result['zero']} 例",
        "",
        "COMPASS（arXiv:2510.07043）在 LLM 旅行规划上量到可行 70-90% / 最优 "
        "20-60%；TRIP-PAL（arXiv:2406.10196）量到 LLM 自建方案效用差 1.19×。"
        "这里量的是 shotplan 真实模型离精确最优的距离：LLM 的场景选择有多远。",
        "",
        "## gap 最大的十例（LLM 的改进机会）",
        "",
        "| 用例 | 城市 | LLM 分 | oracle 分 | gap | LLM 场景数 |",
        "| --- | --- | --- | --- | --- | ---: |",
    ]
    for row in worst:
        lines.append(
            f"| {row['label']} | {row['city']} | "
            f"{row.get('real_score') if row.get('real_score') is not None else '—'} | "
            f"{row.get('oracle_score') if row.get('oracle_score') is not None else '—'} | "
            f"{row['gap']} | {row.get('n_scenes', '—')} |"
        )
    lines.append("")
    lines += [
        "## 按城市分解（真实模型 gap）",
        "",
        "哪座城 LLM 场景选择离最优最远；对照离线规划器的城市分解看两侧是否同弱。",
        "",
        "| 城市 | 例数 | 平均 gap | gap=0 数 |",
        "| --- | ---: | ---: | ---: |",
    ]
    for city, stat in result["city_stats"].items():
        lines.append(
            f"| {city} | {stat['n']} | {_fmt(stat['mean'])} | {stat['zero']} |"
        )
    lines.append("")
    measured = [r for r in result["rows"] if r["gap"] is not None]
    matched = [r for r in measured if r.get("scene_match")]
    unmatched = [r for r in measured if not r.get("scene_match")]
    lines += [
        "## 归因：场景选择 vs 时长分配（E78）",
        "",
        "真实模型的场景集与 oracle 精确最优的场景集是否相同，把 gap 分成两类：",
        "场景不同 = 场景选择贡献；场景相同但仍有 gap = 逐块时长分配/时间窗贡献。",
        "",
        "| 类别 | 例数 | 平均 gap | 最大 gap |",
        "| --- | ---: | ---: | ---: |",
        f"| 场景集与最优相同 | {len(matched)} | "
        f"{_fmt(statistics.fmean([r['gap'] for r in matched])) if matched else '—'} | "
        f"{max((r['gap'] for r in matched), default=0.0):.4f} |",
        f"| 场景集与最优不同 | {len(unmatched)} | "
        f"{_fmt(statistics.fmean([r['gap'] for r in unmatched])) if unmatched else '—'} | "
        f"{max((r['gap'] for r in unmatched), default=0.0):.4f} |",
        "",
    ]
    if problems:
        lines += ["## 违反的不变量", ""]
        lines += [f"- {problem}" for problem in problems]
        lines.append("")
    else:
        lines += [
            "不变量成立：oracle 分数不低于真实模型（数学上必须）。",
            "",
        ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=False)
    group.add_argument("--write", action="store_true", help="重写报告")
    group.add_argument("--check", action="store_true", help="校验报告与实现一致")
    parser.add_argument(
        "--real",
        metavar="PLANS",
        help="真实模型方案 sidecar JSONL，测真实模型 optimality gap",
    )
    parser.add_argument(
        "--report",
        help="--real 的报告路径（默认 docs/real-model-gap.md）",
    )
    args = parser.parse_args(argv)
    if not (args.write or args.check or args.real):
        parser.error("需要 --write / --check / --real PLANS 之一")

    real_report = (
        (REPO_ROOT / args.report).resolve()
        if args.report
        else DEFAULT_REAL_REPORT.resolve()
    )

    if args.real:
        result = run_real(args.real)
        report = render_real(result)
        if result["problems"]:
            print(f"真实模型 gap 不变量被违反 {len(result['problems'])} 处：", file=sys.stderr)
            for problem in result["problems"]:
                print(f"  {problem}", file=sys.stderr)
        if args.write or not args.check:
            real_report.write_text(report, encoding="utf-8", newline="\n")
            print(f"wrote {real_report.relative_to(REPO_ROOT)}")
        else:
            if not real_report.exists():
                print(f"{real_report.name} 不存在，先跑一次 --real", file=sys.stderr)
                return 1
            if real_report.read_text(encoding="utf-8") != report:
                print(f"{real_report.name} 与实现不一致，重跑 --real", file=sys.stderr)
                return 1
        if result["problems"]:
            return 1
        print(
            f"real-model gap: {result['n']} plans "
            f"(mean {_fmt(result['mean'])}，gap=0 {result['zero']}/{result['n_measured']})"
        )
        return 0

    result = run_lab()
    report = render(result)

    if result["problems"]:
        print(f"optimality gap 不变量被违反 {len(result['problems'])} 处：", file=sys.stderr)
        for problem in result["problems"]:
            print(f"  {problem}", file=sys.stderr)

    if args.write:
        DEFAULT_REPORT.write_text(report, encoding="utf-8", newline="\n")
        print(f"wrote {DEFAULT_REPORT.relative_to(REPO_ROOT)}")
    else:
        if not DEFAULT_REPORT.exists():
            print(f"{DEFAULT_REPORT.name} 不存在，运行 --write", file=sys.stderr)
            return 1
        if DEFAULT_REPORT.read_text(encoding="utf-8") != report:
            print(f"{DEFAULT_REPORT.name} 与实现不一致，运行 --write", file=sys.stderr)
            return 1

    if result["problems"]:
        return 1

    print(
        f"optimality gap lab: {result['n_cases']} cases "
        f"(mean {_fmt(result['case_mean'])}) + {result['n_fuzz']} fuzz "
        f"(mean {_fmt(result['fuzz_mean'])}) + {result['n_challenge']} challenge "
        f"(mean {_fmt(result['challenge_mean'])})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
