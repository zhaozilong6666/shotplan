"""Does the radius do anything at corpus scale, or only on one hand-picked plan?

`robustness.py` reports 0 for every offline plan. That is a diagnosis, not a
demonstration: a metric that cannot move is indistinguishable from a constant.
This lab takes all 69 plannable cases, buys headroom in each of them, and asks
three questions with answers that can be wrong:

1. Does a plan with radius >= 5 exist for (almost) every case?
2. What does it cost in score and in shooting minutes?
3. Does any case fall apart -- no compliant variant, or a variant that only
   passes because it stopped being the same plan?

The expectations are fixed constants below, written before the first run. If the
numbers change, the report changes; if the expectations fail, the command exits
non-zero instead of describing a failure in prose.

    python -m evals.robustness_lab --write
    python -m evals.robustness_lab --check
"""

from __future__ import annotations

import argparse
import json
from math import fsum
from pathlib import Path
from typing import Any

from evals.run_eval import load_cases
from shotplan.agents import MockProvider
from shotplan.domain.models import PlanRequest
from shotplan.pipeline import run_plan
from shotplan.robustness import frontier

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPORT = ROOT / "docs" / "robustness-lift.md"

# Written before running, not after. A lab that tunes its own thresholds is a
# lab that always passes.
TARGET_RADIUS = 5
MIN_CASES_WITH_TARGET = 0.90
MAX_MEDIAN_SCORE_LOSS = 0.03
MAX_SINGLE_SCORE_LOSS = 0.10


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return round(ordered[middle], 4)
    return round((ordered[middle - 1] + ordered[middle]) / 2, 4)


def run_lab() -> dict[str, Any]:
    provider = MockProvider(mode="good")
    rows: list[dict[str, Any]] = []
    skipped: list[str] = []

    for case in load_cases():
        request = PlanRequest.from_dict(case["request"])
        result = run_plan(request, provider=provider, max_repairs=1)
        if result.status != "ok" or not result.plan.slots or not result.validation.hard_pass:
            skipped.append(case["id"])
            continue

        options = frontier(result.plan, request)
        base = options[0]
        # The cheapest point that reaches the target, not the most robust one:
        # the question is what five minutes cost, not what the ceiling is.
        reached = [o for o in options if o.radius_minutes >= TARGET_RADIUS]
        picked = min(reached, key=lambda o: -o.score) if reached else options[-1]
        rows.append(
            {
                "case_id": case["id"],
                "radius_before": base.radius_minutes,
                "radius_after": picked.radius_minutes,
                "score_before": base.score,
                "score_after": picked.score,
                "score_delta": round(picked.score - base.score, 4),
                "shoot_minutes_before": base.shoot_minutes,
                "shoot_minutes_after": picked.shoot_minutes,
                "hard_pass": picked.hard_pass,
                "reached_target": picked.radius_minutes >= TARGET_RADIUS,
            }
        )

    measured = len(rows)
    reached = [r for r in rows if r["reached_target"]]
    losses = [r["score_delta"] for r in rows]
    return {
        "cases_total": measured + len(skipped),
        "cases_measured": measured,
        "cases_skipped": skipped,
        "cases_reaching_target": len(reached),
        "reach_share": round(fsum(r["reached_target"] for r in rows) / measured, 4) if measured else 0.0,
        "radius_before_median": _median([r["radius_before"] for r in rows]),
        "radius_after_median": _median([r["radius_after"] for r in rows]),
        "radius_after_min": min((r["radius_after"] for r in rows), default=0.0),
        "score_before_median": _median([r["score_before"] for r in rows]),
        "score_after_median": _median([r["score_after"] for r in rows]),
        "score_delta_median": _median(losses),
        "score_delta_worst": min(losses, default=0.0),
        "shoot_minutes_delta_median": _median(
            [float(r["shoot_minutes_after"] - r["shoot_minutes_before"]) for r in rows]
        ),
        "variants_hard_pass": sum(1 for r in rows if r["hard_pass"]),
        "rows": rows,
    }


def problems(data: dict[str, Any]) -> list[str]:
    out: list[str] = []
    if not data["cases_measured"]:
        return ["no measurable case: the lab proved nothing"]
    if data["variants_hard_pass"] != data["cases_measured"]:
        out.append(
            f"{data['cases_measured'] - data['variants_hard_pass']} lifted variant(s) violate a hard rule"
        )
    if data["reach_share"] < MIN_CASES_WITH_TARGET:
        out.append(
            f"only {data['reach_share']:.1%} of cases reach {TARGET_RADIUS} minutes "
            f"(expected >= {MIN_CASES_WITH_TARGET:.0%})"
        )
    if data["score_delta_median"] < -MAX_MEDIAN_SCORE_LOSS:
        out.append(
            f"median score loss {abs(data['score_delta_median']):.4f} exceeds "
            f"{MAX_MEDIAN_SCORE_LOSS}"
        )
    if data["score_delta_worst"] < -MAX_SINGLE_SCORE_LOSS:
        worst = min(data["rows"], key=lambda r: r["score_delta"])
        out.append(
            f"case {worst['case_id']} lost {abs(worst['score_delta']):.4f} score, "
            f"beyond the {MAX_SINGLE_SCORE_LOSS} per-case budget"
        )
    return out


def build_report(data: dict[str, Any], failures: list[str]) -> str:
    lines = [
        "# 鲁棒半径能买到多少：69 个用例上的对照",
        "",
        "命令：`python -m evals.robustness_lab --write` ｜ 由代码生成，请勿手改",
        "",
        "## 为什么要做这个实验",
        "",
        "单份方案上的 `--frontier` 只能证明「这个例子能动」。要证明的是一个**指标**能不能动：",
        f"在同一批用例上把半径抬到至少 {TARGET_RADIUS} 分钟，代价有多大，会不会有方案直接崩掉。",
        "阈值写在代码里、写在第一次运行之前；跑出来不达标就退出非零，而不是在报告里描述失败。",
        "",
        "## 结果",
        "",
        "| 指标 | 值 |",
        "| --- | ---: |",
        f"| 可测量方案 | {data['cases_measured']} / {data['cases_total']} |",
        f"| 抬到 ≥{TARGET_RADIUS} 分钟的方案 | {data['cases_reaching_target']} "
        f"（{data['reach_share']:.1%}） |",
        f"| 半径中位数（抬升前 → 后） | {data['radius_before_median']:g} → "
        f"{data['radius_after_median']:g} 分 |",
        f"| 抬升后最小半径 | {data['radius_after_min']:g} 分 |",
        f"| 得分中位数（前 → 后） | {data['score_before_median']:.3f} → "
        f"{data['score_after_median']:.3f} |",
        f"| 得分变化中位数 / 最差 | {data['score_delta_median']:+.4f} / "
        f"{data['score_delta_worst']:+.4f} |",
        f"| 拍摄时长变化中位数 | {data['shoot_minutes_delta_median']:+.0f} 分 |",
        f"| 变体硬约束通过 | {data['variants_hard_pass']} / {data['cases_measured']} |",
        "",
        "## 判定",
        "",
    ]
    if failures:
        lines.append("**未通过**：")
        lines += [f"- {item}" for item in failures]
    else:
        lines.append(
            f"**通过**：{data['reach_share']:.1%} 的用例能买到 ≥{TARGET_RADIUS} 分钟半径，"
            f"得分中位损失 {abs(data['score_delta_median']):.4f}，最差 "
            f"{abs(data['score_delta_worst']):.4f}，所有变体仍通过硬约束。"
        )
    lines += [
        "",
        "## 这说明什么，不说明什么",
        "",
        "- 说明：半径不是常数，它可以被抬高；抬高的代价是拍摄时长，不是靠放宽规则。",
        "- 不说明：抬升后的方案更好。分数下降本身就是代价，值不值得由客户决定，不由代码决定。",
        "- 不说明：真实模型输出同样可抬升。这里测的是离线 mock 的确定性实现，"
        "真实模型的方案排布不同，必须单独跑一遍。",
        "",
        "## 逐用例",
        "",
        "| case | 半径 | 得分 | 拍摄时长 |",
        "| --- | ---: | ---: | ---: |",
    ]
    for row in data["rows"]:
        lines.append(
            f"| {row['case_id']} | {row['radius_before']:g} → {row['radius_after']:g} | "
            f"{row['score_before']:.3f} → {row['score_after']:.3f} | "
            f"{row['shoot_minutes_before']} → {row['shoot_minutes_after']} |"
        )
    if data["cases_skipped"]:
        lines += [
            "",
            f"未纳入的用例（{len(data['cases_skipped'])} 个）："
            + ", ".join(data["cases_skipped"]),
            "",
            "这些是不可满足需求或生成失败的用例——没有方案，也就没有半径可抬。",
        ]
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="robustness lift lab")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--report-path", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    data = run_lab()
    failures = problems(data)
    rendered = build_report(data, failures)

    if args.json:
        print(json.dumps({k: v for k, v in data.items() if k != "rows"}, ensure_ascii=False, indent=2))

    if args.check:
        existing = args.report_path.read_text(encoding="utf-8") if args.report_path.exists() else ""
        if existing.strip() != rendered.strip():
            print(f"{args.report_path.name} 与实验不一致，运行 --write")
            return 1
    if args.write:
        args.report_path.parent.mkdir(parents=True, exist_ok=True)
        args.report_path.write_text(rendered, encoding="utf-8")
        print(f"wrote {args.report_path}")

    if not args.json and not args.write:
        print(
            f"cases={data['cases_measured']} reach={data['reach_share']:.1%} "
            f"radius={data['radius_before_median']:g}->{data['radius_after_median']:g} "
            f"score_delta={data['score_delta_median']:+.4f}"
        )
    if failures:
        for item in failures:
            print(f"  - {item}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
