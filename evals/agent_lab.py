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
from shotplan.agents.mock import MockProvider

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPORT = ROOT / "docs" / "agent-decisions.md"
MODEL_REPORT = ROOT / "docs" / "agent-decider-ab.md"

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
    # 以下七条把决策表的覆盖面从「六种基本情况」拉到「六个可行性码各有一条」。
    # 期望同样写死在测量之前：来自 check_feasibility 的规则，不是来自观察输出。
    {
        "id": "A07",
        "text": "10月4日去西安拍汉服，1小时，预算1500",
        "answers": {},
        "expect_outcome": "infeasible",
        "expect_actions": ["negotiate"],
        "why": "1 小时短于「妆造→转场→拍摄」的最短闭环（1.5 小时）",
    },
    {
        "id": "A08",
        "text": "10月4日去西安拍汉服，6小时，预算300",
        "answers": {},
        "expect_outcome": "infeasible",
        "expect_actions": ["negotiate"],
        "why": "300 元低于最低可执行成本 350 元；差 50 元不是「省一点」能解决的",
    },
    {
        "id": "A09",
        "text": "10月4日去西安拍汉服，6小时，预算1500",
        "answers": {"must_include": ["qinglong_temple"], "avoid": ["qinglong_temple"]},
        "expect_outcome": "infeasible",
        "expect_actions": ["negotiate"],
        "why": "同一地点既必去又排除：约束自相矛盾，生成出来的东西必然违约",
    },
    {
        "id": "A10",
        "text": "10月4日去西安拍汉服，6小时，预算1500",
        "answers": {"must_include": ["not_in_the_kb"]},
        "expect_outcome": "infeasible",
        "expect_actions": ["negotiate"],
        "why": "必去地点不在知识库：模型只会编一个听起来像的地点",
    },
    {
        "id": "A11",
        "text": "10月4日去西安拍汉服，预算1500",
        "answers": {},
        "expect_outcome": "needs_input",
        "expect_actions": ["ask"],
        "why": "日期和预算都说了，但时长没说——时长决定能去几个地方，属于关键字段",
    },
    {
        "id": "A12",
        "text": "想拍汉服",
        "answers": {"city": "xian", "hours": 6},
        "expect_outcome": "delivered",
        "expect_actions": ["plan", "deliver"],
        "why": "两个关键字段都被回答后直接推进，不再重问一遍",
    },
    {
        "id": "A13",
        "text": "10月4日去西安拍汉服，6小时，预算350",
        "answers": {},
        "expect_outcome": "delivered",
        "expect_actions": ["plan", "deliver"],
        "why": "350 元正好等于最低可执行成本：边界上可行，判据必须用 < 而不是 <=",
    },
    {
        "id": "A14",
        "text": "10月4日去西安拍汉服，6小时，预算1500，别去青龙寺",
        "answers": {},
        "expect_outcome": "delivered",
        "expect_actions": ["plan", "deliver"],
        "why": "排除一条地点是正常约束，不是不可行——只有与必去冲突才该协商",
    },
    # 下面三条是一组对照：同一份 brief，只换生成器。这样 stop 才是「模型/生成器不合格」，
    # 而不是「这份需求本身做不出来」——后者在 A06–A10 已经被 negotiate 覆盖。
    {
        "id": "A15",
        "text": "10月4日去西安拍汉服，6小时，预算1500",
        "answers": {},
        "provider": "naive",
        "expect_outcome": "failed",
        "expect_actions": ["plan", "stop"],
        "why": ("生成器坚持给不合格方案、修复提示无效——交出去就是骗人。"
                "这不是人造场景：真实模型 80 例里 C28/C62 正是「修 1 次仍不合格」"
                "（evals/real-model-replication.json），两条都必须走到 stop"),
    },
    {
        "id": "A16",
        "text": "10月4日去西安拍汉服，6小时，预算1500",
        "answers": {},
        "provider": "good",
        "expect_outcome": "delivered",
        "expect_actions": ["plan", "deliver"],
        "why": "与 A15 完全同一句话，只把生成器换成合格的那个：证明失败归因于生成器，不是需求",
    },
    {
        "id": "A17",
        "text": "10月4日去西安拍汉服，6小时，预算100",
        "answers": {},
        "provider": "naive",
        "expect_outcome": "infeasible",
        "expect_actions": ["negotiate"],
        "why": "即使生成器会产出废方案，也要在生成前就拒绝：先判可行再生成，省掉一次注定失败的调用",
    },
)


def run_lab(decider: Any | None = None) -> dict[str, Any]:
    rows = []
    for case in CASES:
        mode = case.get("provider", "good")
        provider = MockProvider(mode=mode) if mode else None
        run = run_agent(
            case["text"],
            answers=dict(case["answers"]),
            provider=provider,
            decider=decider,
        )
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
                "provider": case.get("provider", "good"),
                "ok": run.outcome == case["expect_outcome"] and actions == list(case["expect_actions"]),
                "model_action": run.audit.get("model_action") if run.audit else None,
                "override": run.audit.get("override") if run.audit else "",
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
        "| 用例 | 输入 | 回答 | 生成器 | 动作 | 结局 | 期望 | 通过 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in data["rows"]:
        answers = ", ".join(f"{k}={v}" for k, v in row["answers"].items()) or "—"
        lines.append(
            f"| {row['id']} | {row['text']} | {answers} | {row.get('provider', 'good')} | "
            f"{' → '.join(row['actions'])} | "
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
        "  动作集与判定不变。模型版已经在这张表上跑过并全部通过；采纳与推翻的条数",
        "  每次会略有不同（模型不确定），见 [agent-decider-ab.md](agent-decider-ab.md)。",
        "- 不说明「问」在真实对话里够礼貌：这里只管该不该问，不管怎么措辞。",
        "",
    ]
    return "\n".join(lines)


def build_model_report(data: dict[str, Any], failures: list[str]) -> str:
    """模型决策器的对照表：它提案了什么，守卫是否推翻，最终是否与期望一致。"""
    overridden = [row for row in data["rows"] if row.get("override")]
    agreed = [row for row in data["rows"] if row.get("model_action") and not row.get("override")]
    lines = [
        "# 模型决策器：同一张表，提案 vs 守卫",
        "",
        "命令：`python -m evals.agent_lab --decider model --write` ｜ 由代码生成，请勿手改",
        "",
        "## 这一页要回答什么",
        "",
        "`docs/agent-decisions.md` 用规则决策器跑 14 条，全过。但那只能说明规则是对的，",
        "不能说明**换模型会更好**。这里把同一个 `decide` 换成模型：它只负责提案，",
        "守卫（缺关键字段 → ask、不可行 → negotiate、可行却要协商 → plan）负责处置。",
        "",
        "## 结果",
        "",
        "| 用例 | 模型提案 | 守卫改写 | 最终动作 | 结局 | 期望 | 通过 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in data["rows"]:
        lines.append(
            f"| {row['id']} | {row.get('model_action') or '—'} | "
            f"{row.get('override') or '—'} | {' → '.join(row['actions'])} | "
            f"{row['outcome']} | {' / '.join(row['expect_actions'])} / {row['expect_outcome']} | "
            f"{'是' if row['ok'] else '否'} |"
        )
    lines += [
        "",
        "## 汇总",
        "",
        f"- 通过：{data['passed']}/{data['total']}",
        f"- 模型提案未被推翻：{len(agreed)} 条",
        f"- 被守卫推翻：{len(overridden)} 条",
        "",
        "## 怎么读这张表",
        "",
        "- **推翻不是坏消息**：它说明守卫在工作。只有「推翻后仍然错」才是模型的错。",
        "- 若模型在 `ask` 上过度保守（什么都想先问），守卫会把它改回 `plan`，代价是多一次调用。",
        "- 若模型在 `negotiate` 上过度乐观（什么都想做），守卫会改成 `negotiate`，",
        "  避免一次注定失败的生成。",
        "",
        "## 判定",
        "",
        ("**通过**：模型提案 + 守卫在这张表上与期望一致。" if not failures
         else "**未通过**：" + "；".join(failures)),
        "",
        "## 不说明什么",
        "",
        "- 不说明模型比规则好：这张表 17 条仍然太窄，规则本来就能全过；",
        "- 不说明模型稳定：同一张表两次运行的推翻条数不同（A08 一次被推翻、一次自己判对），",
        "  所以守卫是必需项，不是安全网。",
        "- 不说明模型能替代 `check_feasibility`：它没有拿到预算下限与最短时长，",
        "  算术仍由代码做；",
        "- 不说明换模型后延迟可接受：每题多一次模型调用。",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="agent decision table")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--report-path", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--decider", choices=("rule", "model"), default="rule")
    args = parser.parse_args(argv)

    decider = None
    if args.decider == "model":
        from shotplan.agents.openai_compatible import OpenAICompatibleProvider
        from shotplan.config import get_settings

        settings = get_settings()
        if not settings.llm_api_key:
            print("no API key configured; the model decider needs a real provider")
            return 2
        decider = OpenAICompatibleProvider(settings)
        if args.report_path == DEFAULT_REPORT:
            args.report_path = MODEL_REPORT

    data = run_lab(decider)
    failures = problems(data)
    rendered = (
        build_report(data, failures) if args.decider == "rule"
        else build_model_report(data, failures)
    )
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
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
        print(f"passed={data['passed']}/{data['total']}")
        for item in failures:
            print(f"  - {item}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
