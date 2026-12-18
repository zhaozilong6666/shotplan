"""P4 场景树的可机械检查证据：十个事件、R 分数、修复提升。

前面的 `simulation_lab` 在假设世界里做蒙特卡洛，回答「大概率能不能交付」。
这个实验回答另一个问题：**具体哪一个事件让方案失效，修复器能不能在那个
已经变了的世界里把它救回来**。两者互补，不能互相替代。

    python -m evals.counterfactual_lab --write
    python -m evals.counterfactual_lab --check
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from shotplan.counterfactual import SCENARIOS, run_all, summarize

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPORT = ROOT / "docs" / "counterfactual.md"
MIN_REPAIRS = 3


def run_lab() -> dict[str, Any]:
    first = summarize(run_all())
    second = summarize(run_all())
    first["deterministic"] = _stable(first, second)
    return first


def _stable(first: dict[str, Any], second: dict[str, Any]) -> bool:
    keys = ("scenarios", "survived", "delivered", "repairs", "r_base", "r_repaired", "outcomes")
    return all(first[key] == second[key] for key in keys)


def problems(data: dict[str, Any]) -> list[str]:
    out: list[str] = []
    if data["scenarios"] != len(SCENARIOS) or data["scenarios"] != 10:
        out.append(f"expected 10 scenarios, got {data['scenarios']}")
    if not data["deterministic"]:
        out.append("same seeds produced different outcomes")
    if any(not row["base_pass"] for row in data["outcomes"]):
        out.append("a baseline plan failed before any perturbation")
    if any(not row["target"] for row in data["outcomes"]):
        out.append("a scenario selected no target")
    if data["repairs"] < MIN_REPAIRS:
        out.append(f"only {data['repairs']} scenario(s) repaired; expected >= {MIN_REPAIRS}")
    if data["r_repaired"] <= data["r_base"]:
        out.append("repair did not raise R")
    discrete = [row for row in data["outcomes"] if row["channel"] in ("weather", "room_down")]
    if not any(not row["after_pass"] and row["rule_codes"] for row in discrete):
        out.append("discrete channels produced no observable failure")
    if data["weakest"] is None:
        out.append("no weakest assumption could be named")
    return out


def build_report(data: dict[str, Any], failures: list[str]) -> str:
    lines = [
        "# 反事实场景树：十个事件下的稳健性",
        "",
        "命令：`python -m evals.counterfactual_lab --write` ｜ 由代码生成，请勿手改",
        "",
        "## 为什么做这个",
        "",
        "`robustness.md` 给的是界（最小致命扰动），`simulation.md` 给的是假设世界里的",
        "统计交付率。这里补中间一层：一份方案在**具体事件**下会不会失效，以及修复器",
        "能不能在那个已经变了的世界里把它救回来。没有这一层，「稳健」只是一个总分，",
        "说不出哪个假设最脆弱。",
        "",
        "## 结果",
        "",
        "| 口径 | 通过场景 | R |",
        "| --- | ---: | ---: |",
        f"| 原样扛住 | {data['survived']}/{data['scenarios']} | {data['r_base']:.1%} |",
        f"| 允许一次修复 | {data['delivered']}/{data['scenarios']} | {data['r_repaired']:.1%} |",
        "",
        f"修复提升 **{data['r_repaired'] - data['r_base']:+.1%}**（{data['repairs']} 个场景从失败修到通过）。",
        "同一方案在两个领域上用同一套 validate / perturb / repair 接口；目标选择只用",
        "场景自带的种子，重复运行逐项相同。",
        "",
        "## 十个标准场景",
        "",
        "| 场景 | 领域 | 通道 | 目标 | 事件 | 扰动后 | 修复 | 失败码 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in data["outcomes"]:
        after = "通过" if row["after_pass"] else "失败"
        repair = row["repair"] or "—"
        codes = ", ".join(row["rule_codes"]) or "—"
        lines.append(
            f"| {row['id']} | {row['domain']} | `{row['channel']}` | {row['target']} | "
            f"{row['story']} | {after} | {repair} | {codes} |"
        )
    lines += ["", "## 最脆弱的假设", ""]
    weakest = data["weakest"]
    if weakest:
        codes = ", ".join(weakest["rule_codes"]) or "—"
        lines += [
            f"**{weakest['id']}**：{weakest['story']}（目标 {weakest['target']}，"
            f"失败码 {codes}）。",
            "",
            "离散事件在这里露出连续半径看不到的失败：房间/地点没了就是没了，",
            "不是「再晚几分钟」。若没有已复核的替代，修复器也没有可重排的空间。",
        ]
    lines += [
        "",
        "## 判定",
        "",
    ]
    if failures:
        lines.append("**未通过**：")
        lines += [f"- {item}" for item in failures]
    else:
        lines.append(
            f"**通过**：十个场景全部可复现，{data['repairs']} 个场景从失败修到通过，"
            "离散通道产生了新的可观测失败。"
        )
    lines += [
        "",
        "## 口径与边界",
        "",
        "- `R` 是场景比例，不是真实世界概率：换一组事件或目标，数字会变；这里只用于比较。",
        "- 修复只允许一次尝试，算子来自既有的 `ir/repair.py`，没有为场景另写判定。",
        "- 天气闭馆与房间不可用走离散通道；它们产生的 `UNKNOWN_LOCATION` / `UNKNOWN_ROOM`",
        "  不能换算成分钟，也不应被当成「更长的延误」。",
        "- 排队与转场延误共用时间通道：这是事件解释层的复用，不是把两种风险说成同一种。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="counterfactual scenario tree")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--report-path", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    data = run_lab()
    failures = problems(data)
    rendered = build_report(data, failures)
    if args.json:
        print(json.dumps({k: v for k, v in data.items() if k != "outcomes"}, ensure_ascii=False, indent=2))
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
            f"scenarios={data['scenarios']} R={data['r_base']:.1%}→{data['r_repaired']:.1%} "
            f"repairs={data['repairs']} deterministic={data['deterministic']}"
        )
        for item in failures:
            print(f"  - {item}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
