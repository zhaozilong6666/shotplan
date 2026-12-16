"""组合级协商测量：把「2 个外景 + 简化妆造 vs 1 个外景 + 升级妆造」跑成数字。

intelligence-roadmap 第 3 条留了一句：更细的协商（按候选组合实跑后测量）
仍待做。`negotiation.headroom()` 只给「预算 +200 / 时长 +1h」两个单项，
而客户真正权衡的是**组合**：少去一个外景省下的时间，是换成更长妆造，
还是换成转场缓冲？单项改法能不能表达这种取舍，此前没有任何实验量过。

本实验室对 5 城 × 6 个候选请求变体逐个实跑规划器，量每个变体实际产出：
外景数、妆造分钟、拍摄分钟、转场分钟、总成本。三个问题由数字回答：

Q1 「只去一个外景」是否真的减少外景数（还是填充策略把它补回来）？
Q2 「预算 +300」是否真的增加妆造时长（还是妆造时长由时长决定，预算说了不算）？
Q3 组合变体（只去一个外景 + 预算 +300）是否产生与单项都不同的组合，
   即组合协商有表达力、单项协商表达不了？

全程用 MockProvider，不调模型；测量的是规划器对请求变体的响应结构，
不是模型质量。

用法：
    python -m evals.tradeoff_lab --write
    python -m evals.tradeoff_lab --check
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from shotplan.agents import MockProvider  # noqa: E402
from shotplan.domain.models import PlanRequest  # noqa: E402
from shotplan.knowledge.tools import get_tools  # noqa: E402
from shotplan.pipeline import run_plan  # noqa: E402

DEFAULT_REPORT = REPO_ROOT / "docs" / "tradeoff-lab-2026-12-15.md"

CITIES = ("xian", "hangzhou", "luoyang", "suzhou", "nanjing")
BUDGET_STEP = 300
HOURS_STEP = 1.0


def _baseline(city: str) -> PlanRequest:
    return PlanRequest(city=city, date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])


def _variants(city: str, base: PlanRequest, kb: Any) -> list[tuple[str, PlanRequest]]:
    """六个候选：现状、两个单项、三个组合。组合只在「单项真的动了内容」时才有意义，
    但实验室先把它们都跑出来——是否值得呈现由数字决定，不由先验决定。"""
    outdoor = [item["id"] for item in kb.locations(city) if not item["indoor"]]
    keep = outdoor[0] if outdoor else ""
    drop_rest = [i for i in outdoor if i != keep]
    return [
        ("现状", base),
        (f"预算 +{BUDGET_STEP}", replace(base, budget_cny=base.budget_cny + BUDGET_STEP)),
        (f"时长 +{HOURS_STEP:g}h", replace(base, hours=base.hours + HOURS_STEP)),
        ("只去一个外景", replace(base, avoid=drop_rest) if drop_rest else base),
        (
            f"只去一个外景 + 预算 +{BUDGET_STEP}",
            replace(base, budget_cny=base.budget_cny + BUDGET_STEP, avoid=drop_rest)
            if drop_rest
            else replace(base, budget_cny=base.budget_cny + BUDGET_STEP),
        ),
        (
            f"只去一个外景 + 时长 +{HOURS_STEP:g}h",
            replace(base, hours=base.hours + HOURS_STEP, avoid=drop_rest)
            if drop_rest
            else replace(base, hours=base.hours + HOURS_STEP),
        ),
    ]


def _measures(plan: Any, kb: Any, city: str) -> dict[str, Any]:
    """从实跑产出的 plan 里量内容结构：外景/内景拍摄数、妆造/拍摄/转场分钟。"""
    indoor_ids = {item["id"] for item in kb.locations(city) if item["indoor"]}
    outdoor_shoots = indoor_shoots = 0
    styling_minutes = shoot_minutes = travel_minutes = 0
    for slot in plan.slots:
        minutes = slot.minutes()
        if slot.activity == "makeup":
            styling_minutes += minutes
        elif slot.activity == "shoot":
            shoot_minutes += minutes
            if slot.location_id in indoor_ids:
                indoor_shoots += 1
            else:
                outdoor_shoots += 1
        elif slot.activity == "travel":
            travel_minutes += minutes
    return {
        "outdoor_shoots": outdoor_shoots,
        "indoor_shoots": indoor_shoots,
        "styling_minutes": styling_minutes,
        "shoot_minutes": shoot_minutes,
        "travel_minutes": travel_minutes,
        "total_cost_cny": plan.total_cost_cny,
    }


def run_lab() -> dict[str, Any]:
    kb = get_tools()
    provider = MockProvider(mode="good")
    rows: list[dict[str, Any]] = []
    for city in CITIES:
        base = _baseline(city)
        for label, request in _variants(city, base, kb):
            result = run_plan(request, provider=provider, max_repairs=1)
            if result.status != "ok" or not result.validation.hard_pass or not result.plan.slots:
                rows.append({
                    "city": city, "variant": label, "status": result.status,
                    "hard_pass": False,
                    "outdoor_shoots": None, "indoor_shoots": None,
                    "styling_minutes": None, "shoot_minutes": None,
                    "travel_minutes": None, "total_cost_cny": None,
                })
                continue
            rows.append({
                "city": city,
                "variant": label,
                "status": "ok",
                "hard_pass": True,
                **_measures(result.plan, kb, city),
            })

    passing = [r for r in rows if r["hard_pass"]]
    base_rows = {r["city"]: r for r in passing if r["variant"] == "现状"}

    def q1() -> dict[str, Any]:
        """只去一个外景是否真的减少外景数。"""
        out: dict[str, Any] = {}
        for city in CITIES:
            base = base_rows.get(city)
            one = next((r for r in passing if r["city"] == city and r["variant"] == "只去一个外景"), None)
            if base is None or one is None:
                out[city] = None
                continue
            out[city] = {
                "base_outdoor": base["outdoor_shoots"],
                "one_outdoor": one["outdoor_shoots"],
                "reduced": one["outdoor_shoots"] < base["outdoor_shoots"],
            }
        return out

    def q2() -> dict[str, Any]:
        """预算 +300 是否真的增加妆造时长。"""
        out: dict[str, Any] = {}
        for city in CITIES:
            base = base_rows.get(city)
            plus = next((r for r in passing if r["city"] == city and r["variant"].startswith("预算")), None)
            if base is None or plus is None:
                out[city] = None
                continue
            out[city] = {
                "base_styling": base["styling_minutes"],
                "plus_styling": plus["styling_minutes"],
                "increased": plus["styling_minutes"] > base["styling_minutes"],
            }
        return out

    def q3() -> dict[str, Any]:
        """组合变体是否产生与两个单项都不同的（外景数, 妆造分钟）组合。"""
        combos: dict[str, set[tuple[int, int]]] = {}
        for city in CITIES:
            combos[city] = {
                (r["outdoor_shoots"], r["styling_minutes"])
                for r in passing
                if r["city"] == city and r["variant"] != "现状"
            }
        distinct = {
            city: len(pairs) for city, pairs in combos.items()
        }
        return {"combos_per_city": distinct, "cities_with_3plus": sum(1 for n in distinct.values() if n >= 3)}

    return {
        "rows": rows,
        "q1_outdoor_reduction": q1(),
        "q2_styling_increase": q2(),
        "q3_distinct_combos": q3(),
        "failures": [r for r in rows if not r["hard_pass"]],
    }


def render(result: dict[str, Any]) -> str:
    lines: list[str] = [
        "# 组合级协商测量（2026-12-15）",
        "",
        "> 由 `evals/tradeoff_lab.py` 生成，不要手改；变体或规划器变了重跑 `--write`。",
        "",
        "三个问题，答案全部来自实跑（5 城 × 6 变体，MockProvider，不调模型）：",
        "",
        "| 问题 | 答案 |",
        "| --- | --- |",
        f"| Q1 只去一个外景是否真的减少外景数 | "
        f"{'是' if all(v and v['reduced'] for v in result['q1_outdoor_reduction'].values()) else '否/不稳定'} |",
        f"| Q2 预算 +300 是否真的增加妆造时长 | "
        f"{'是' if all(v and v['increased'] for v in result['q2_styling_increase'].values()) else '否/不稳定'} |",
        f"| Q3 组合变体是否产生 ≥3 种不同组合（有表达力） | "
        f"{result['q3_distinct_combos']['cities_with_3plus']}/5 城 |",
        "",
        "## 逐城明细",
        "",
    ]
    for city in CITIES:
        lines += [f"### {city}", "", "| 变体 | 外景 | 内景 | 妆造分 | 拍摄分 | 转场分 | 总成本 |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
        city_rows = [r for r in result["rows"] if r["city"] == city]
        for row in city_rows:
            if not row["hard_pass"]:
                lines.append(f"| {row['variant']} | 未通过（{row['status']}） | | | | | |")
                continue
            lines.append(
                f"| {row['variant']} | {row['outdoor_shoots']} | {row['indoor_shoots']} | "
                f"{row['styling_minutes']} | {row['shoot_minutes']} | "
                f"{row['travel_minutes']} | {row['total_cost_cny']} |"
            )
        lines.append("")
    lines += [
        "## 口径",
        "",
        "- 变体 = 请求的确定性改动（预算 +300 / 时长 +1h / avoid 掉除第一个外景外的全部外景）；",
        "- 妆造分钟 = activity=makeup 的槽位之和；外景 = activity=shoot 且 location 非 indoor；",
        "- 「只去一个外景」在只有 ≤1 个外景的城市是空操作，该城不计入 Q1 的是/否；",
        "- 硬规则不过（status≠ok 或 hard_pass=False）的变体不参与结论，只计入失败清单；",
        "- 本实验室只量「请求改动 → 内容结构」的映射，不实现组合协商 UI；"
        "Q3 为正是把它接进 `negotiation.headroom()` 的前提。",
        "",
    ]
    if result["failures"]:
        lines += ["## 未通过的变体", ""]
        for row in result["failures"]:
            lines.append(f"- {row['city']} · {row['variant']}（{row['status']}）")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="组合级协商测量（实跑规划器，不调模型）")
    parser.add_argument("--report-path", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)

    result = run_lab()
    body = render(result)

    if args.check:
        if not args.report_path.exists():
            print(f"缺少报告 {args.report_path}，先运行 --write", file=sys.stderr)
            return 2
        if args.report_path.read_text(encoding="utf-8").strip() != body.strip():
            print("报告已过期：变体或规划器变了，报告没跟着更新。", file=sys.stderr)
            return 2
        print(
            f"Q1 外景减少 {sum(1 for v in result['q1_outdoor_reduction'].values() if v and v['reduced'])}/"
            f"{sum(1 for v in result['q1_outdoor_reduction'].values() if v)} 城；"
            f"Q2 妆造增加 {sum(1 for v in result['q2_styling_increase'].values() if v and v['increased'])}/"
            f"{sum(1 for v in result['q2_styling_increase'].values() if v)} 城；"
            f"Q3 ≥3 组合 {result['q3_distinct_combos']['cities_with_3plus']}/5 城",
            file=sys.stderr,
        )
        return 0

    if args.write:
        args.report_path.parent.mkdir(parents=True, exist_ok=True)
        args.report_path.write_text(body, encoding="utf-8", newline="\n")
        print(f"wrote {args.report_path}", file=sys.stderr)

    print(
        f"Q1 外景减少 {sum(1 for v in result['q1_outdoor_reduction'].values() if v and v['reduced'])}/"
        f"{sum(1 for v in result['q1_outdoor_reduction'].values() if v)} 城；"
        f"Q2 妆造增加 {sum(1 for v in result['q2_styling_increase'].values() if v and v['increased'])}/"
        f"{sum(1 for v in result['q2_styling_increase'].values() if v)} 城；"
        f"Q3 ≥3 组合 {result['q3_distinct_combos']['cities_with_3plus']}/5 城",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
