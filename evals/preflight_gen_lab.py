"""预检-生成一致性：`verified` 选项是否真的都能被管线交付？

协商层（`negotiation.headroom()` / `tradeoffs()`）给每个选项标 `verified=True`，
依据是 `check_feasibility()` 对修改后 brief 的判定。这个标注只有在一个前提下
才值钱：**预检说可行的 brief，管线真的能生成出 hard_pass 的方案**。

2026-12-16 发现它不成立。`check_feasibility()` 算最低成本时用的是全城所有地点
的最低价，没有扣掉 `req.avoid`。西安免费外景全被排除后只剩城墙（120 元），
实际最低 470 元，预检却仍按「有免费地点」算出 350 元，于是 400 元预算被判可行，
`tradeoffs()` 把「只保留西安城墙 + 时长 3 小时」标成 verified 呈现给客户，
生成阶段在 470 元处 BUDGET_EXCEEDED 失败。

对客户而言这比不给选项更糟：先被告知方案成立，再被告知不成立。

本实验室把这条不变量做成可回归的检查：收集 8 城 × 两种预算水位下
`headroom()` 与 `tradeoffs()` 的全部选项，逐个跑规划器，比对
`check_feasibility().feasible` 与 `run_plan().validation.hard_pass`。
不一致即失败，退出码 1。

不调模型，MockProvider，结果可复现。

用法：
    python -m evals.preflight_gen_lab --write
    python -m evals.preflight_gen_lab --check
"""

from __future__ import annotations

import argparse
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
from shotplan.negotiation import headroom, tradeoffs  # noqa: E402
from shotplan.pipeline import run_plan  # noqa: E402

DEFAULT_REPORT = REPO_ROOT / "docs" / "preflight-gen-lab-2026-12-16.md"

# 两种预算水位：tight 逼出 headroom/tradeoffs，roomy 保证基线本身可行。
BASELINES = (
    ("tight", dict(hours=2, budget_cny=400, styles=["tang"])),
    ("roomy", dict(hours=6, budget_cny=1500, styles=["tang"])),
)


def _cases(kb: Any) -> list[dict[str, Any]]:
    """收集全部协商选项，标注它来自哪个基线、哪座城、哪个函数。"""
    cases: list[dict[str, Any]] = []
    for city in kb.city_ids():
        for tier, kwargs in BASELINES:
            base = PlanRequest(city=city, date="2026-10-04", **kwargs)
            for origin, options in (("headroom", headroom(base)), ("tradeoffs", tradeoffs(base))):
                for option in options:
                    cases.append({
                        "city": city,
                        "tier": tier,
                        "origin": origin,
                        "label": option.label,
                        "request": option.request,
                    })
    return cases


def run_lab() -> dict[str, Any]:
    kb = get_tools()
    provider = MockProvider(mode="good")
    rows: list[dict[str, Any]] = []

    for case in _cases(kb):
        request = case["request"]
        preflight = check_feasibility(request, kb).feasible
        result = run_plan(request, provider=provider, max_repairs=1)
        generated = result.status == "ok" and result.validation.hard_pass and bool(result.plan.slots)
        codes = [issue.code for issue in result.validation.issues]
        rows.append({
            "city": case["city"],
            "tier": case["tier"],
            "origin": case["origin"],
            "label": case["label"],
            "preflight": preflight,
            "generated": generated,
            "consistent": preflight == generated,
            "codes": codes,
            "cost": result.plan.total_cost_cny if result.plan else None,
            "budget": request.budget_cny,
        })

    mismatches = [row for row in rows if not row["consistent"]]
    return {
        "rows": rows,
        "total": len(rows),
        "mismatches": mismatches,
        "certified_but_failed": [r for r in rows if r["preflight"] and not r["generated"]],
        "refused_but_generated": [r for r in rows if r["generated"] and not r["preflight"]],
    }


def render(result: dict[str, Any]) -> str:
    lines: list[str] = [
        "# 预检-生成一致性（2026-12-16）",
        "",
        "> 由 `evals/preflight_gen_lab.py` 生成，不要手改；协商层或可行性变了重跑 `--write`。",
        "",
        "## 结论",
        "",
        f"- 协商选项总数：**{result['total']}**",
        f"- 预检与生成判定不一致：**{len(result['mismatches'])}**",
        f"- 预检说可行、生成失败：**{len(result['certified_but_failed'])}**",
        f"- 预检说不可行、生成却成功：**{len(result['refused_but_generated'])}**",
        "",
    ]
    if result["certified_but_failed"]:
        lines += [
            "### 预检承诺了交付不了的方案",
            "",
            "| 城市 | 水位 | 来源 | 选项 | 预算 | 实际成本 | 失败码 |",
            "| --- | --- | --- | --- | ---: | ---: | --- |",
        ]
        for row in result["certified_but_failed"]:
            lines.append(
                f"| {row['city']} | {row['tier']} | {row['origin']} | {row['label']} | "
                f"{row['budget']} | {row['cost']} | {', '.join(row['codes']) or '—'} |"
            )
        lines.append("")
    if result["refused_but_generated"]:
        lines += [
            "### 预检误拒了能交付的方案",
            "",
            "| 城市 | 水位 | 来源 | 选项 | 预算 | 实际成本 |",
            "| --- | --- | --- | --- | ---: | ---: |",
        ]
        for row in result["refused_but_generated"]:
            lines.append(
                f"| {row['city']} | {row['tier']} | {row['origin']} | {row['label']} | "
                f"{row['budget']} | {row['cost']} |"
            )
        lines.append("")
    if not result["mismatches"]:
        lines += [
            "全部选项的预检判定与生成结果一致：`verified` 标注成立。",
            "",
        ]

    lines += [
        "## 全量明细",
        "",
        "| 城市 | 水位 | 来源 | 选项 | 预检 | 生成 | 一致 | 成本/预算 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in result["rows"]:
        lines.append(
            f"| {row['city']} | {row['tier']} | {row['origin']} | {row['label']} | "
            f"{'可行' if row['preflight'] else '不可行'} | "
            f"{'成功' if row['generated'] else '失败'} | "
            f"{'✓' if row['consistent'] else '✗'} | "
            f"{row['cost']}/{row['budget']} |"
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

    # Report the actual invariant violation first: "the report is stale" is a
    # symptom, and pointing at the symptom sends the next reader to re-run
    # --write, which would bake the broken numbers into the docs.
    if result["mismatches"]:
        print(
            f"预检与生成不一致 {len(result['mismatches'])} 处：",
            file=sys.stderr,
        )
        for row in result["mismatches"]:
            print(
                f"  {row['city']}/{row['tier']}/{row['origin']} {row['label']}: "
                f"preflight={row['preflight']} generated={row['generated']} "
                f"cost={row['cost']} budget={row['budget']} codes={row['codes']}",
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

    print(f"preflight/generation agree on all {result['total']} option(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
