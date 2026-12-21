"""组合交互一致性：请求因子的两两组合会不会破坏预检-生成契约？

单变量变质测试一次只改一个字段，`preflight_gen_lab` 只测协商层派生的 58 个
选项（tang 风格、两种水位）。两者都从未同时改变两个请求因子。组合测试
（Kuhn et al.：多数缺陷由 ≤2 因子交互触发）指出这是盲区。

2026-12-21 用 pairwise 覆盖 city × style × hours × budget × avoid × must_include
六个因子，抓到 `kaifeng / song / 6h / 400` 这一例：预检判可行（下界 350），
生成却是 467 元 BUDGET_EXCEEDED。根因是 `MockProvider._choose_points` 在
`location_budget=0` 时把含收费点的组合当成可支付方案放行，而有免费点的城市
本可用 1 个点恰好 400 元交付。`max_repairs` 0/1/2 都失败——修复器兜不住。

本实验室把这条不变量做成可回归门禁：确定性 pairwise 覆盖（seed=42），
逐个比对 `check_feasibility().feasible` 与 `run_plan().validation.hard_pass`，
不一致即退出码 1。用 `max_repairs=0` 保持与发现条件一致、更严格。

不调模型，MockProvider，结果可复现。

用法：
    python -m evals.pairwise_lab --write
    python -m evals.pairwise_lab --check
"""

from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from shotplan.agents import MockProvider  # noqa: E402
from shotplan.domain.feasibility import check_feasibility  # noqa: E402
from shotplan.domain.models import PlanRequest  # noqa: E402
from shotplan.knowledge.tools import get_tools  # noqa: E402
from shotplan.pipeline import run_plan  # noqa: E402

DEFAULT_REPORT = REPO_ROOT / "docs" / "pairwise-lab-2026-12-21.md"
SEED = 42


def _factors(kb: Any) -> list[list[Any]]:
    return [
        list(kb.city_ids()),
        ["tang", "song", "ming", "weijin", "republic"],
        [2, 4, 6],
        [400, 800, 1500],
        [None, "avoid_free"],
        [None, "must_paid"],
    ]


def _pair_requirements(factors: list[list[Any]]) -> set[tuple[int, Any, int, Any]]:
    reqs: set[tuple[int, Any, int, Any]] = set()
    for i in range(len(factors)):
        for j in range(i + 1, len(factors)):
            for vi in factors[i]:
                for vj in factors[j]:
                    reqs.add((i, vi, j, vj))
    return reqs


def _covers(combo: tuple[Any, ...], req: tuple[int, Any, int, Any]) -> bool:
    i, vi, j, vj = req
    return combo[i] == vi and combo[j] == vj


def _pairwise_cases(factors: list[list[Any]]) -> tuple[list[tuple[Any, ...]], int]:
    """确定性贪心覆盖每个 (factor_i=value_vi, factor_j=value_vj) 需求对。"""
    reqs = _pair_requirements(factors)
    rng = random.Random(SEED)
    chosen: list[tuple[Any, ...]] = []
    remaining = set(reqs)
    while remaining:
        best: tuple[Any, ...] | None = None
        best_cov: set[tuple[int, Any, int, Any]] | None = None
        for _ in range(1500):
            combo = tuple(rng.choice(f) for f in factors)
            cov = {r for r in remaining if _covers(combo, r)}
            if best_cov is None or len(cov) > len(best_cov):
                best, best_cov = combo, cov
        if not best_cov or best is None:
            break
        chosen.append(best)
        remaining -= best_cov
    return chosen, len(reqs)


def _request(kb: Any, combo: tuple[Any, ...]) -> PlanRequest:
    city = combo[0]
    locs = kb.locations(city) if city in kb.city_ids() else []
    free = [item["id"] for item in locs if int(item["cost_cny"]) == 0]
    paid = [item["id"] for item in locs if int(item["cost_cny"]) > 0]
    avoid = [free[0]] if combo[4] == "avoid_free" and free else []
    must = [paid[0]] if combo[5] == "must_paid" and paid else []
    return PlanRequest(
        city=city,
        date="2026-10-04",
        hours=combo[2],
        budget_cny=combo[3],
        styles=[combo[1]],
        avoid=avoid,
        must_include=must,
    )


def run_lab() -> dict[str, Any]:
    kb = get_tools()
    provider = MockProvider(mode="good")
    factors = _factors(kb)
    chosen, pair_requirements = _pairwise_cases(factors)
    rows: list[dict[str, Any]] = []

    for combo in chosen:
        request = _request(kb, combo)
        preflight = check_feasibility(request, kb).feasible
        result = run_plan(request, provider=provider, max_repairs=0)
        generated = (
            result.status == "ok"
            and result.validation.hard_pass
            and bool(result.plan.slots)
        )
        rows.append({
            "city": combo[0],
            "style": combo[1],
            "hours": combo[2],
            "budget": combo[3],
            "avoid": combo[4] or "—",
            "must": combo[5] or "—",
            "preflight": preflight,
            "generated": generated,
            "consistent": preflight == generated,
            "codes": [issue.code for issue in result.validation.issues],
            "cost": result.plan.total_cost_cny if result.plan else None,
        })

    mismatches = [row for row in rows if not row["consistent"]]
    return {
        "rows": rows,
        "pair_requirements": pair_requirements,
        "total": len(rows),
        "seed": SEED,
        "mismatches": mismatches,
    }


def render(result: dict[str, Any]) -> str:
    lines: list[str] = [
        "# 组合交互一致性（2026-12-21）",
        "",
        "> 由 `evals/pairwise_lab.py` 生成，不要手改；请求因子或规划器变了重跑 `--write`。",
        "",
        "## 结论",
        "",
        f"- 因子：city × style × hours × budget × avoid × must_include",
        f"- pair 需求数：**{result['pair_requirements']}**",
        f"- 覆盖 case 数：**{result['total']}**（seed={result['seed']}，确定性贪心）",
        f"- 预检与生成不一致：**{len(result['mismatches'])}**",
        f"- 修复器档位：`max_repairs=0`（与发现条件一致，最严格）",
        "",
    ]
    if result["mismatches"]:
        lines += [
            "### 预检与生成不一致",
            "",
            "| 城市 | 风格 | 时长 | 预算 | avoid | must | 预检 | 生成 | 成本 | 失败码 |",
            "| --- | --- | ---: | ---: | --- | --- | --- | --- | ---: | --- |",
        ]
        for row in result["mismatches"]:
            lines.append(
                f"| {row['city']} | {row['style']} | {row['hours']} | {row['budget']} | "
                f"{row['avoid']} | {row['must']} | "
                f"{'可行' if row['preflight'] else '不可行'} | "
                f"{'成功' if row['generated'] else '失败'} | "
                f"{row['cost']} | {', '.join(row['codes']) or '—'} |"
            )
        lines.append("")
    else:
        lines += [
            "全部 case 的预检判定与生成结果一致：两两因子交互不破坏 `verified` 契约。",
            "",
        ]

    lines += [
        "## 全量明细",
        "",
        "| 城市 | 风格 | 时长 | 预算 | avoid | must | 预检 | 生成 | 一致 | 成本 |",
        "| --- | --- | ---: | ---: | --- | --- | --- | --- | --- | ---: |",
    ]
    for row in result["rows"]:
        lines.append(
            f"| {row['city']} | {row['style']} | {row['hours']} | {row['budget']} | "
            f"{row['avoid']} | {row['must']} | "
            f"{'可行' if row['preflight'] else '不可行'} | "
            f"{'成功' if row['generated'] else '失败'} | "
            f"{'✓' if row['consistent'] else '✗'} | {row['cost']} |"
        )
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="重写报告")
    group.add_argument("--check", action="store_true", help="校验报告与实现一致")
    args = parser.parse_args(argv)

    result = run_lab()
    report = render(result)

    if result["mismatches"]:
        print(
            f"两两因子交互下预检与生成不一致 {len(result['mismatches'])} 处：",
            file=sys.stderr,
        )
        for row in result["mismatches"]:
            print(
                f"  {row['city']}/{row['style']}/{row['hours']}h/{row['budget']}: "
                f"preflight={row['preflight']} generated={row['generated']} "
                f"cost={row['cost']} codes={row['codes']}",
                file=sys.stderr,
            )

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

    if result["mismatches"]:
        return 1

    print(
        f"preflight/generation agree on all {result['total']} pairwise case(s) "
        f"({result['pair_requirements']} pair requirements covered)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
