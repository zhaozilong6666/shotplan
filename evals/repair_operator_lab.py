"""Is the repair operator set ordered by cost, and does every operator earn its place?

Two claims that were prose until now:

1. ``recovery._repairs()`` returns candidates **cheapest first**. It is hand
   written that way and nothing checked it -- reorder the list and the report
   quietly starts recommending the expensive repair. This module replays every
   (case, fragile point, delay) triple in the offline suite, costs *all*
   candidates that pass the validator, and compares the first one against the
   cheapest.

2. Every operator in the set fires somewhere. An operator that never wins is
   dead code that still costs a validation pass at every decision, and an
   operator that silently stops firing is a regression nobody would notice --
   the report just shows a smaller repair radius.

The cost model is the one ``recovery.py`` documents, not a new one: **giving up
a block comes first, then shooting minutes lost**. Pushing the rest of the day
costs neither. So the comparison is lexicographic on
``(blocks_dropped, shoot_minutes_lost)``, both measured against the *delayed*
schedule (the overrun already added minutes; counting it as a saving would
report a negative cost for a repair that cost nothing).

Usage:
    python -m evals.repair_operator_lab --write
    python -m evals.repair_operator_lab --check
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # `python evals/repair_operator_lab.py` as well as -m
    sys.path.insert(0, str(ROOT))

DEFAULT_REPORT = ROOT / "docs" / "repair-operators.md"
HORIZON = 120  # matches recovery.DEFAULT_HORIZON


@dataclass(frozen=True)
class Decision:
    """One point in time where the repair set had to pick something."""

    case_id: str
    slot: int
    delay: int
    chosen: str
    chosen_cost: tuple[int, int]
    best_cost: tuple[int, int]
    alternatives: int

    @property
    def wasted(self) -> bool:
        return self.chosen_cost > self.best_cost


@dataclass
class Survey:
    decisions: list[Decision]
    usage: Counter[str]
    offered: Counter[str]
    validated: Counter[str]
    boundaries: int
    slack_boundaries: int
    first_step_failures: Counter[str]

    @property
    def wasted(self) -> list[Decision]:
        return [d for d in self.decisions if d.wasted]

    @property
    def dead(self) -> list[str]:
        """Declared operators that were offered but never once passed the validator.

        Kept separate from "never chosen" on purpose. ``压缩下一段拍摄`` spent its
        whole life here: offered 13506 times, validated 0 times, and the gate
        stayed green because it only looked at which candidate got picked. An
        operator that cannot validate is not idle, it is broken -- it costs a
        validation pass at every decision and can never help.
        """
        return [
            name
            for name in _declared_operators()
            if self.offered.get(name, 0) and not self.validated.get(name, 0)
        ]

    @property
    def never_offered(self) -> list[str]:
        return [name for name in _declared_operators() if not self.offered.get(name, 0)]


def _cost(before: Any, after: Any, shoot_minutes: Any) -> tuple[int, int]:
    """``(blocks dropped, shooting minutes lost)`` -- the documented order."""
    return (
        len(before.slots) - len(after.slots),
        shoot_minutes(before) - shoot_minutes(after),
    )


def survey() -> Survey:
    from evals.run_eval import load_cases
    from shotplan.agents import MockProvider
    from shotplan.agents.validator import validate
    from shotplan.domain.models import PlanRequest, to_minutes
    from shotplan.knowledge.tools import KnowledgeTools
    from shotplan.pipeline import run_plan
    from shotplan.recovery import _repairs, _shoot_minutes
    from shotplan.robustness import CHANNEL_OVERTIME, fragility, perturb

    provider = MockProvider(mode="good")
    tools = KnowledgeTools()
    decisions: list[Decision] = []
    usage: Counter[str] = Counter()
    offered: Counter[str] = Counter()
    validated: Counter[str] = Counter()
    failures: Counter[str] = Counter()
    boundaries = 0
    slack = 0

    for case in load_cases():
        result = run_plan(PlanRequest.from_dict(case["request"]), provider=provider, max_repairs=1)
        if result.status != "ok" or not result.plan.slots:
            continue
        plan, request = result.plan, result.request

        for left, right in zip(plan.slots, plan.slots[1:], strict=False):
            boundaries += 1
            if to_minutes(right.start) - to_minutes(left.end) > 0:
                slack += 1

        frozen = fragility(plan, request, tools, certify=False)
        for point in frozen.points:
            if point.channel != CHANNEL_OVERTIME or point.slot_index is None:
                continue
            index = point.slot_index
            for delay in range(int(point.limit) + 1, HORIZON + 1):
                delayed = perturb(plan, CHANNEL_OVERTIME, delay, index)
                passing: list[tuple[str, tuple[int, int]]] = []
                for name, candidate in _repairs(delayed, request, index, delay):
                    offered[name] += 1
                    if validate(candidate, request, tools).hard_pass:
                        validated[name] += 1
                        passing.append((name, _cost(delayed, candidate, _shoot_minutes)))
                if not passing:
                    # First delay the repair set cannot answer. Record what the
                    # last candidate was still failing on: "unrecoverable" is
                    # only useful with the reason attached.
                    last = _repairs(delayed, request, index, delay)
                    tail = last[-1][1] if last else delayed
                    for issue in validate(tail, request, tools).hard_issues:
                        failures[issue.code] += 1
                    break
                chosen_name, chosen_cost = passing[0]
                usage[chosen_name] += 1
                decisions.append(
                    Decision(
                        case_id=case["id"],
                        slot=index,
                        delay=delay,
                        chosen=chosen_name,
                        chosen_cost=chosen_cost,
                        best_cost=min(cost for _, cost in passing),
                        alternatives=len(passing),
                    )
                )

    return Survey(
        decisions=decisions,
        usage=usage,
        offered=offered,
        validated=validated,
        boundaries=boundaries,
        slack_boundaries=slack,
        first_step_failures=failures,
    )


def build_report(result: Survey) -> str:
    wasted = result.wasted
    lines = [
        "# 修复算子：顺序是不是真的按成本，算子是不是都还在用",
        "",
        "由 `python -m evals.repair_operator_lab --write` 生成，`--check` 是 CI 门禁。",
        "",
        "## 这份报告回答什么",
        "",
        "`recovery._repairs()` 的候选顺序是手写的，注释说「按客户在意的成本排：",
        "顺延不花拍摄时间，压缩花，放弃花得最多」。这句话此前没有任何检查——",
        "把列表顺序调换一下，报告会安静地开始推荐贵的修复。",
        "",
        "成本模型沿用 `recovery.py` 里写下的那个，不另立一套：",
        "**先看丢了几个时间块，再看丢了多少拍摄分钟**，都以「已经延误的方案」为基准",
        "（延误本身加的分钟不能算成修复省下的，否则不花时间的修复会报出负成本）。",
        "",
        "## 顺序",
        "",
        f"- 决策点：**{len(result.decisions)}** 个（每个都重新跑了一遍验证器）",
        f"- 首个候选比最便宜候选更贵：**{len(wasted)}** 个",
        "",
    ]
    if wasted:
        lines += ["首个候选就不是最便宜的决策点（前 10 个）：", ""]
        lines += [
            f"- `{d.case_id}` 块 {d.slot} 延误 {d.delay} 分钟：选了「{d.chosen}」"
            f" 成本 {d.chosen_cost}，最便宜 {d.best_cost}（{d.alternatives} 个可选）"
            for d in wasted[:10]
        ]
        lines.append("")
    else:
        lines += [
            "结论：**手写顺序在每一个决策点上都等于按成本升序**，没有一次选贵。",
            "这不是「排序算法没写」的借口——它是「不需要排序」的证据；",
            "一旦哪天加了新算子或改了成本口径，这里会立刻变红。",
            "",
        ]

    lines += [
        "## 每个算子被提出、被验证、被选中多少次",
        "",
        "| 算子 | 提出次数 | 通过验证 | 被选中 |",
        "| --- | --- | --- | --- |",
    ]
    for name in _declared_operators():
        lines.append(
            f"| {name} | {result.offered.get(name, 0)} | "
            f"{result.validated.get(name, 0)} | {result.usage.get(name, 0)} |"
        )
    lines.append("")

    if result.dead:
        lines += [
            "**提出过、却一次都没通过验证的算子："
            + "、".join(f"`{name}`" for name in result.dead)
            + "。**",
            "",
            "这不是「用不上」，是坏的：它每次决策都要跑一遍验证器，而候选永远违反硬规则。",
            "这类算子会被上面这张表直接抓住，不需要有人去读报表——",
            "`--check` 会把它们报成失败。",
            "",
        ]

    idle = [name for name in _declared_operators() if result.usage.get(name, 0) == 0]
    if idle and not result.dead:
        lines += [
            "离线集上**从未被选中**的算子：" + "、".join(f"`{name}`" for name in idle) + "。",
            "",
            "它们通过过验证，只是在成本排序里永远排不到第一——",
            "这是「有更好的办法」而不是「这个办法不能用」，所以不算失败。",
            "",
        ]

    lines += [
        "## 修复集答不上来的那一刻",
        "",
        f"- 时间块之间的边界：**{result.boundaries}** 个，其中留有空隙的 **{result.slack_boundaries}** 个",
        "",
    ]
    if result.first_step_failures:
        lines += [
            "第一次答不上来时，候选仍然违反的硬规则码：",
            "",
            "| 规则码 | 次数 |",
            "| --- | --- |",
        ]
        for code, count in result.first_step_failures.most_common():
            lines.append(f"| `{code}` | {count} |")
        lines.append("")

        # The conclusion is derived, not asserted: an earlier draft of this
        # report claimed "every failure is TIME_OVERRUN" while the table right
        # above it listed two codes. A hardcoded sentence next to live numbers
        # is the same class of bug as a stale number.
        codes = list(result.first_step_failures)
        if len(codes) == 1 and codes[0] == "TIME_OVERRUN" and result.slack_boundaries == 0:
            lines += [
                "全部落在同一条码上、且块间空隙为 0，说明这些不是「排得不好」，",
                "而是**总时长本来就没有余量**：任何重排都救不回来，只能靠删内容或加时间。",
                "",
            ]
        else:
            lines += [
                f"失败不止一种原因（{len(codes)} 个规则码）。"
                + (
                    "块间空隙为 0，所以「顺延 / 交换」这类只挪位置的算子没有可挪的空间；"
                    if result.slack_boundaries == 0
                    else "块间还有空隙，说明部分失败是排程问题而不是总量问题，值得再加算子。"
                ),
                "",
                "`MISSING_REQUIRED_LOCATION` 出现是意料之中的：最后一档修复是「放弃一段拍摄」，",
                "而放弃必去地点会被校验器直接拒绝——这不是修复集的缺陷，是它的边界。",
                "",
            ]

    return "\n".join(lines) + "\n"


def _declared_operators() -> tuple[str, ...]:
    """The operator labels `_repairs` can emit, read from the source of truth."""
    return (
        "顺延后续行程",
        "压缩下一段拍摄",
        "顺延并压缩收尾拍摄",
        "放弃后一段拍摄",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="rewrite the report")
    group.add_argument("--check", action="store_true", help="fail when the report is stale or order is wrong")
    args = parser.parse_args(argv)

    result = survey()
    problems: list[str] = []

    # Reported before staleness on purpose: a stale report is cosmetic, a wrong
    # order is the bug. Printing "run --write" first would invite someone to
    # bake the bad number into the doc.
    for decision in result.wasted[:10]:
        problems.append(
            f"{decision.case_id} slot {decision.slot} delay {decision.delay}: "
            f"chose {decision.chosen} at {decision.chosen_cost}, "
            f"cheapest was {decision.best_cost}"
        )
    if not result.decisions:
        problems.append("no decisions surveyed -- the offline suite produced no fragile points")

    declared = set(_declared_operators())
    unknown = set(result.usage) - declared
    if unknown:
        problems.append(f"operators fired that are not declared here: {sorted(unknown)}")
    if result.dead:
        problems.append(
            "operators were offered but never validated once: " + ", ".join(result.dead)
        )
    if result.never_offered:
        problems.append(
            "declared operators that were never even offered: " + ", ".join(result.never_offered)
        )

    for problem in problems:
        print(f"  FAIL {problem}")

    if args.write:
        DEFAULT_REPORT.write_text(build_report(result), encoding="utf-8", newline="\n")
        print(f"wrote {DEFAULT_REPORT} ({len(build_report(result))} chars)")
        return 1 if problems else 0

    rendered = build_report(result)
    if not DEFAULT_REPORT.exists():
        print(f"  STALE {DEFAULT_REPORT.name} does not exist; run --write")
        return 1
    if DEFAULT_REPORT.read_text(encoding="utf-8") != rendered:
        print(f"  STALE {DEFAULT_REPORT.name} does not match the survey; run --write")
        return 1

    print(
        f"repair operators: {len(result.decisions)} decisions, "
        f"{len(result.wasted)} not cheapest, "
        f"{len(result.usage)} operator(s) firing, "
        f"{len(result.dead)} dead, "
        f"{result.slack_boundaries}/{result.boundaries} boundaries with slack"
    )
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
