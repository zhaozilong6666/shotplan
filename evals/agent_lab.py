"""Agent 的决策表：同一句话，它选择问、协商、做，还是停。

这个实验不测「方案好不好」——那由评测集管。它测**决策本身**，因为 agent 与脚本的差别
就在这儿：脚本永远按同一顺序跑完六段；agent 会先判断「现在该做什么」。

表格是**写死在代码里**的期望，不是从运行结果反推的：
- 关键信息是猜的（城市、时长没说到）→ 必须 `ask`，不许生成；
- 需求不可行 → 必须 `negotiate`，不许生成；
- 信息齐全且可行 → `plan`，通过则 `deliver`，不通过则 `stop`（不许把不合格的东西交出去）；
- 追问之后给答案 → 继续推进，不许从头再猜。

    python -m evals.agent_lab --write
    python -m evals.agent_lab --check
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from shotplan.agent import run_agent

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPORT = ROOT / "docs" / "agent-decisions.md"

# 期望写在运行之前：每一行是「这个输入、这些回答，应该走哪几步、以什么结局结束」。
CASES: tuple[dict[str, Any], ...] = (
    {
        "id": "A01",
        "text": "想拍汉服",
        "answers": {},
        "expect_outcome": "needs_input",
        "expect_actions": ["ask"],
        "why": "城市和时长都没说，猜哪个都会让方案骨架变形",
    },
    {
        "id": "A02",
        "text": "想去西安拍汉服",
        "answers": {},
        "expect_outcome": "needs_input",
        "expect_actions": ["ask"],
        "why": "城市说到了，时长没说——时长决定能去几个地方",
    },
    {
        "id": "A03",
        "text": "想拍汉服，6 小时",
        "answers": {},
        "expect_outcome": "needs_input",
        "expect_actions": ["ask"],
        "why": "时长说到了，城市没说——默认西安是 to-do，不是答案",
    },
    {
        "id": "A04",
        "text": "想去西安拍汉服",
        "answers": {"hours": 6},
        "expect_outcome": "delivered",
        "expect_actions": ["plan", "deliver"],
        "why": "追问得到回答后继续推进，而不是重新解析一遍",
    },
    {
        "id": "A05",
        "text": "10月4日去西安拍唐制，6小时，预算1500",
        "answers": {},
        "expect_outcome": "delivered",
        "expect_actions": ["plan", "deliver"],
        "why": "信息齐全且可行，直接做",
    },
    {
        "id": "A06",
        "text": "10月4日去西安拍汉服，6小时，预算100",
        "answers": {},
        "expect_outcome": "infeasible",
        "expect_actions": ["negotiate"],
        "why": "预算低于理论下限，生成只会浪费一次调用",
    },
)


def run_lab() -> dict[str, Any]:
    rows = []
    for case in CASES:
        run = run_agent(case["text"], answers=dict(case["answers"]))
        actions = [action.kind for action in run.actions]
        rows.append(
            {
                "id": case["id"],
                "text": case["text"],
                "answers": case["answers"],
                "outcome": run.outcome,
                "actions": actions,
                "expect_outcome": case["expect_outcome"],
                "expect_actions": list(case["expect_actions"]),
                "why": case["why"],
                "ok": run.outcome == case["expect_outcome"] and actions == list(case["expect_actions"]),
            }
        )
    return {
        "rows": rows,
        "passed": sum(1 for row in rows if row["ok"]),
        "total": len(rows),
    }


def problems(data: dict[str, Any]) -> list[str]:
    return [
        f"{row['id']} 期望 {row['expect_actions']} / {row['expect_outcome']}，"
        f"实际 {row['actions']} / {row['outcome']}"
        for row in data["rows"]
        if not row["ok"]
    ]


def build_report(data: dict[str, Any], failures: list[str]) -> str:
    lines = [
        "# Agent 的决策表",
        "",
        "命令：`python -m evals.agent_lab --write` ｜ 由代码生成，请勿手改",
        "",
        "## 为什么单独测决策",
        "",
        "流水线的六段顺序是写死的：preflight → retrieve → generate → parse → validate → repair。",
        "它算得对，但它不**决定**任何事。agent 与它的差别是：面对同一句话，先判断现在该做什么。",
        "",
        "| 动作 | 什么时候 |",
        "| --- | --- |",
        "| `ask` | 关键信息是猜的（城市、时长没说到），猜错整份方案作废 |",
        "| `negotiate` | 按这个需求做不出可执行方案，生成只是浪费 |",
        "| `plan` | 信息齐全且需求可行 |",
        "| `deliver` | 做出来了且硬约束全过 |",
        "| `stop` | 做出来了但修复用尽仍不合格——交出去就是骗人 |",
        "",
        "## 结果",
        "",
        "| 用例 | 输入 | 回答 | 动作 | 结局 | 期望 | 通过 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in data["rows"]:
        answers = ", ".join(f"{k}={v}" for k, v in row["answers"].items()) or "—"
        lines.append(
            f"| {row['id']} | {row['text']} | {answers} | {' → '.join(row['actions'])} | "
            f"{row['outcome']} | {' → '.join(row['expect_actions'])} / {row['expect_outcome']} | "
            f"{'是' if row['ok'] else '**否**'} |"
        )
    lines += ["", "## 判定", ""]
    if failures:
        lines.append("**未通过**：")
        lines += [f"- {item}" for item in failures]
    else:
        lines.append(f"**通过**：{data['passed']}/{data['total']} 条决策与写死的期望一致。")
    lines += [
        "",
        "## 每一条为什么这么定",
        "",
    ]
    for row in data["rows"]:
        lines.append(f"- **{row['id']}**：{row['why']}")
    lines += [
        "",
        "## 不说明什么",
        "",
        "- 不说明决策器是最优的：它是规则的、确定的、可测的基线。换成模型只需要替换 `decide`，",
        "  动作集与判定不变——但模型版必须先在这张表上跑通。",
        "- 不说明「问」在真实对话里够礼貌：这里只管该不该问，不管怎么措辞。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="agent decision table")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--report-path", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    data = run_lab()
    failures = problems(data)
    rendered = build_report(data, failures)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    if args.write:
        args.report_path.parent.mkdir(parents=True, exist_ok=True)
        args.report_path.write_text(rendered, encoding="utf-8")
        print(f"wrote {args.report_path}")
    if args.check:
        existing = args.report_path.read_text(encoding="utf-8") if args.report_path.exists() else ""
        if existing.strip() != rendered.strip():
            print(f"{args.report_path.name} 与实验不一致，运行 --write")
            return 1
    if not args.json and not args.write:
        print(f"passed={data['passed']}/{data['total']}")
        for item in failures:
            print(f"  - {item}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
