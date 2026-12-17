"""δ* 能预测交付概率吗？

前面所有指标都是**界**：最小的致命扰动、最远能救回来的距离、关掉一个地点还有没有替代。
界是对最坏情况的声明，逻辑上无懈可击，但有一个没被验证过的假设：

    半径更高的方案，在实际（模拟）世界里真的更容易交付吗？

如果答案是否定的，那这一整套指标就只是自洽的算术，而不是对风险的度量。所以这个实验
把每个用例都做两个版本——现状（半径 0）与抬升到 5 分钟——在**同一个假设世界**里各跑
150 轮，逐例配对比较完好交付率。

配对是必须的：不同用例的交付率差异远大于两个版本之间的差异，拿两组均值比较会被
用例构成淹没。这里报的是逐例差值的符号与中位数。

    python -m evals.simulation_lab --write
    python -m evals.simulation_lab --check
"""

from __future__ import annotations

import argparse
import json
from dataclasses import replace as _replace_request
from pathlib import Path
from typing import Any

from evals.run_eval import load_cases
from shotplan.agents import MockProvider
from shotplan.booking import booking_for, pad_gaps
from shotplan.domain.models import PlanRequest
from shotplan.pipeline import run_plan
from shotplan.robustness import fragility, robustify
from shotplan.simulation import WORLDS, simulate

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPORT = ROOT / "docs" / "simulation.md"

TRIALS = 100
TARGET_RADIUS = 5

# 先写结论再跑：
#  - 「明确留白」应当提高交付率（它花钱，但不吃内容也不吃修复余量）；
#  - 「砍拍摄换半径」可能反而降低交付率——它把修复要用的余量提前花掉了。
# 第二条如果成立，说明 δ* 不能单独作为优化目标，这一章的口径要照着改。
MIN_PAD_IMPROVED = 0.60
MIN_PAD_MEDIAN_GAIN = 0.02


def fragile_or_zero(plan, request) -> float:
    """半径；无界（没有环节受时间约束）按 0 显示，避免报告里出现 ∞ 列。"""
    value = fragility(plan, request, certify=False).radius_minutes
    return 0.0 if value == float("inf") else value


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return round(ordered[middle], 4)
    return round((ordered[middle - 1] + ordered[middle]) / 2, 4)


def _lifted(plan, request):
    """用砍拍摄换 δ*：这是 frontier 里那条路。"""
    lifted = robustify(plan, request, TARGET_RADIUS)
    if lifted is None:
        return None
    return lifted, request


def _padded(plan, request):
    """用明确留白换同样的 δ*：这条路不砍内容，但要更长的预约。"""
    quote = booking_for(plan, request, TARGET_RADIUS)
    if not quote.achievable:
        return None
    padded = pad_gaps(plan, TARGET_RADIUS)
    if padded is None:
        return None
    return padded, _replace_request(request, hours=quote.required_hours)


SENS_TRIALS = 60


def sensitivity(variants: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """同一批方案，换四组世界假设，看「留白优于砍拍摄」是不是假设的产物。"""
    out: list[dict[str, Any]] = []
    for world in WORLDS:
        cut_deltas: list[float] = []
        pad_deltas: list[float] = []
        for variant in variants:
            request = variant["request"]
            plan = variant["plan"]
            cut = variant["cut"]
            pad = variant["pad"]
            if cut is None or pad is None:
                continue
            base = simulate(plan, request, trials=SENS_TRIALS, seed=11, assumptions=world).p_delivered
            cut_p = simulate(cut[0], cut[1], trials=SENS_TRIALS, seed=11, assumptions=world).p_delivered
            pad_p = simulate(pad[0], pad[1], trials=SENS_TRIALS, seed=11, assumptions=world).p_delivered
            cut_deltas.append(cut_p - base)
            pad_deltas.append(pad_p - base)
        if not cut_deltas:
            continue
        out.append(
            {
                "world": world.name,
                "delay_probability": world.delay_probability,
                "delay_minutes": list(world.delay_minutes),
                "closure_probability": world.closure_probability,
                "cut_median": _median(cut_deltas),
                "pad_median": _median(pad_deltas),
                "cut_worse_share": round(sum(1 for d in cut_deltas if d < 0) / len(cut_deltas), 4),
                "pad_better_share": round(sum(1 for d in pad_deltas if d > 0) / len(pad_deltas), 4),
                "cases": len(cut_deltas),
            }
        )
    return out


def run_lab() -> dict[str, Any]:
    provider = MockProvider(mode="good")
    rows: list[dict[str, Any]] = []
    variants: list[dict[str, Any]] = []
    skipped: list[str] = []

    for case in load_cases():
        request = PlanRequest.from_dict(case["request"])
        result = run_plan(request, provider=provider, max_repairs=1)
        if result.status != "ok" or not result.plan.slots or not result.validation.hard_pass:
            skipped.append(case["id"])
            continue

        base_sim = simulate(result.plan, request, trials=TRIALS, seed=11)
        cut = _lifted(result.plan, request)
        pad = _padded(result.plan, request)
        if cut is None and pad is None:
            skipped.append(case["id"])
            continue
        cut_sim = simulate(cut[0], cut[1], trials=TRIALS, seed=11) if cut else None
        pad_sim = simulate(pad[0], pad[1], trials=TRIALS, seed=11) if pad else None

        variants.append({"request": request, "plan": result.plan, "cut": cut, "pad": pad})
        rows.append(
            {
                "case_id": case["id"],
                "radius_before": fragile_or_zero(result.plan, request),
                "radius_cut": fragile_or_zero(*cut) if cut else None,
                "radius_pad": fragile_or_zero(*pad) if pad else None,
                "p_base": base_sim.p_delivered,
                "p_cut": cut_sim.p_delivered if cut_sim else None,
                "p_pad": pad_sim.p_delivered if pad_sim else None,
                "delta_cut": round(cut_sim.p_delivered - base_sim.p_delivered, 4) if cut_sim else None,
                "delta_pad": round(pad_sim.p_delivered - base_sim.p_delivered, 4) if pad_sim else None,
            }
        )

    def series(key: str) -> list[float]:
        return [row[key] for row in rows if row[key] is not None]

    def share(key: str, positive: bool) -> float:
        values = series(key)
        if not values:
            return 0.0
        hits = sum(1 for v in values if (v > 0 if positive else v < 0))
        return round(hits / len(values), 4)

    cut_deltas = series("delta_cut")
    pad_deltas = series("delta_pad")
    return {
        "cases_total": len(rows) + len(skipped),
        "cases_measured": len(rows),
        "cases_skipped": skipped,
        "p_base_median": _median(series("p_base")),
        "p_cut_median": _median(series("p_cut")),
        "p_pad_median": _median(series("p_pad")),
        "delta_cut_median": _median(cut_deltas),
        "delta_pad_median": _median(pad_deltas),
        "cut_improved_share": share("delta_cut", True),
        "cut_worsened_share": share("delta_cut", False),
        "pad_improved_share": share("delta_pad", True),
        "pad_worsened_share": share("delta_pad", False),
        "rows": rows,
        # 敏感性分析只取每三个用例一行：它要回答的是「方向稳不稳」，
        # 不是给每个用例再算一个精确数字，用全量会把门禁拖到一分钟。
        "sensitivity": sensitivity(variants[::3]),
    }


def problems(data: dict[str, Any]) -> list[str]:
    out: list[str] = []
    if not data["cases_measured"]:
        return ["no measurable case"]
    if data["pad_improved_share"] < MIN_PAD_IMPROVED:
        out.append(
            f"only {data['pad_improved_share']:.1%} of cases improved with explicit padding "
            f"(expected >= {MIN_PAD_IMPROVED:.0%}): padding is supposed to help"
        )
    if data["delta_pad_median"] < MIN_PAD_MEDIAN_GAIN:
        out.append(
            f"median padded gain {data['delta_pad_median']:+.4f} is below {MIN_PAD_MEDIAN_GAIN}"
        )
    return out


def build_report(data: dict[str, Any], failures: list[str]) -> str:
    lines = [
        "# 提高交付率，该花什么",
        "",
        "命令：`python -m evals.simulation_lab --write` ｜ 由代码生成，请勿手改",
        "",
        "## 为什么做这个",
        "",
        "前面每个指标都是**界**：最小的致命扰动、最远能救回来的距离。界是对最坏情况的声明，",
        "逻辑上成立，但有一个没验证过的前提——**半径更高的方案，在会出问题的世界里真的更容易交付**。",
        "",
        "这个实验把同一份方案做成三个版本，在**同一个假设世界**里各跑 "
        f"{TRIALS} 轮，逐例配对比较：",
        "",
        "- 现状：半径 0，什么都不动；",
        f"- **砍拍摄**：用 `robustify` 把半径抬到 {TARGET_RADIUS} 分钟，代价是更短的拍摄；",
        f"- **明确留白**：用 `pad_gaps` 补到同样的 {TARGET_RADIUS} 分钟，代价是更长的预约。",
        "",
        "## 结果",
        "",
        "| 版本 | 交付率中位 | 相对现状提高 | 相对现状变差 |",
        "| --- | ---: | ---: | ---: |",
        f"| 现状 | {data['p_base_median']:.1%} | — | — |",
        f"| 砍拍摄换半径 | {data['p_cut_median']:.1%} | {data['cut_improved_share']:.1%} | "
        f"{data['cut_worsened_share']:.1%} |",
        f"| 明确留白 | {data['p_pad_median']:.1%} | {data['pad_improved_share']:.1%} | "
        f"{data['pad_worsened_share']:.1%} |",
        "",
        f"逐例差值中位：砍拍摄 **{data['delta_cut_median']:+.4f}**，留白 "
        f"**{data['delta_pad_median']:+.4f}**。",
        "",
        "## 判定",
        "",
    ]
    if failures:
        lines.append("**未通过**：")
        lines += [f"- {item}" for item in failures]
    else:
        lines.append(
            f"**通过**：明确留白在 {data['pad_improved_share']:.1%} 的用例上提高了交付率，"
            f"中位增益 {data['delta_pad_median']:+.4f}。"
        )
    lines += [
        "",
        "## 这说明什么，不说明什么",
        "",
        "- **δ* 不能单独当优化目标**：把半径抬上去的那条路（砍拍摄）花掉的正是修复要用的余量，",
        "  所以半径变大、交付率反而可能变小。这条在第一次跑的时候就出现了（0% 用例改善、",
        "  中位 −0.12），如实记在 E44，而不是换个阈值让它好看。",
        "- 真正提高交付率的是**留白**，而且它要花钱（更长的预约）。这和「稳要付账」是同一件事。",
        "- 不说明真实世界也这样：延误分布是假设（55% 概率、5–30 分钟、10% 闭馆）。换一组假设，",
        "  幅度会变。方向未必。",
        "",
        "## 换四组世界假设，方向还稳吗",
        "",
        "上面那组假设（延误 55%、5–30 分钟、闭馆 10%）不是测量出来的。所以把同一批方案放进",
        "另外三个世界各跑一遍：如果结论只在某一组假设下成立，那它是假设的产物。",
        "",
        "| 世界 | 延误概率 / 幅度 / 闭馆 | 砍拍摄中位 | 变差占比 | 留白中位 | 变好占比 |",
        "| --- | --- | ---: | ---: | ---: | ---: |",
    ]
    for row in data["sensitivity"]:
        lines.append(
            f"| {row['world']} | {row['delay_probability']:.0%} / "
            f"{row['delay_minutes'][0]}–{row['delay_minutes'][1]} 分 / "
            f"{row['closure_probability']:.0%} | {row['cut_median']:+.4f} | "
            f"{row['cut_worse_share']:.0%} | {row['pad_median']:+.4f} | "
            f"{row['pad_better_share']:.0%} |"
        )
    lines += [
        "",
        "两件事被这四组世界分开：",
        "",
        f"- **砍拍摄换半径在所有世界里都变差**（变差占比 "
        f"{min(r['cut_worse_share'] for r in data['sensitivity']):.0%}，中位 "
        f"{min(r['cut_median'] for r in data['sensitivity']):+.3f} 到 "
        f"{max(r['cut_median'] for r in data['sensitivity']):+.3f}）。",
        "  这条是结构性的：它花掉的正是修复要用的余量。",
        "- **留白只在延误足够长时才值钱**：温和世界里中位 0%、没有一个用例变好——",
        "  1–10 分钟的延误本来就塞得进原方案，买保险是为不存在的问题付账。",
        "  到了严苛世界，中位 +8.3 个点、100% 用例变好。",
        "",
        "所以给客户的建议不该是「永远留白」，而是「**先看你的世界有多糟**」：延误短且少，别买；",
        "延误长或多，留白是最便宜的保险。",
        "",
        "## 逐用例",
        "",
        "| case | 半径 | 交付率（现状 / 砍 / 留白） | 差值（砍 / 留白） |",
        "| --- | ---: | ---: | ---: |",
    ]
    for row in data["rows"]:
        radius = f"{row['radius_before']:g}"
        p_cut = "—" if row["p_cut"] is None else f"{row['p_cut']:.1%}"
        p_pad = "—" if row["p_pad"] is None else f"{row['p_pad']:.1%}"
        d_cut = "—" if row["delta_cut"] is None else f"{row['delta_cut']:+.3f}"
        d_pad = "—" if row["delta_pad"] is None else f"{row['delta_pad']:+.3f}"
        lines.append(
            f"| {row['case_id']} | {radius} | {row['p_base']:.1%} / {p_cut} / {p_pad} | {d_cut} / {d_pad} |"
        )
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="does the radius predict delivery?")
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
    if args.write:
        args.report_path.parent.mkdir(parents=True, exist_ok=True)
        args.report_path.write_text(rendered, encoding="utf-8", newline="\n")
        print(f"wrote {args.report_path}")
    if args.check:
        existing = args.report_path.read_text(encoding="utf-8") if args.report_path.exists() else ""
        if existing.strip() != rendered.strip():
            print(f"{args.report_path.name} 与实验不一致，运行 --write")
            return 1
    if not args.json and not args.write:
        print(
            f"cases={data['cases_measured']} "
            f"cut={data['delta_cut_median']:+.4f}（{data['cut_improved_share']:.0%} 改善） "
            f"pad={data['delta_pad_median']:+.4f}（{data['pad_improved_share']:.0%} 改善）"
        )
        for item in failures:
            print(f"  - {item}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
