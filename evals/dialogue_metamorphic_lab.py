"""多轮对话变质测试：语义保持的追问变换下，最终 brief 必须不变。

单轮变质测试（evals/metamorphic_lab.py）比对的是 brief→plan，轨迹变质
（evals/trace_metamorphic_lab.py）比对的是 brief→RunTrace，但两者都从一份
**已经填好的表单**出发。真实对话里，表单是被一句句追问改出来的——这一层
从来没有被变质关系覆盖过：一个「插入寒暄」或「重复同一句」的 bug，会让
同样的意图走出不同的 brief，而逐点用例只测固定序列，看不见。

方法借鉴 MORTAR（Multi-turn Metamorphic Testing for Dialogue Systems,
arXiv:2412.15557）的对话级变换族，落到 followup.py 的确定性规则上：

- **noop 插入**：插入会被拒答的寒暄/提问/新任务，最终 brief 不变；
- **幂等复制**：把一条绝对值调整重复一次（预算定 800 / 时长四小时 /
  换城市），最终 brief 不变——拒绝「重复一次就累加两次」的实现；
- **可交换**：两条独立字段的调整交换顺序，最终 brief 不变；
- **同义改述**：同一意图换说法（换到苏州 / 改成苏州 / 去苏州吧），
  最终 brief 不变。

每条变换在两条不同的起始 brief（xian/1500 与 chengdu/1200）上各跑一次，
并额外要求变换后的 final brief 能通过 ``check_feasibility`` 且能被
``run_plan(MockProvider(good))`` 生成——防止「不变」是靠两边都坏掉达成的。
不调真实模型，完全可复现；``--check`` 报过期或违反均退出码 1。

用法：
    python -m evals.dialogue_metamorphic_lab --write
    python -m evals.dialogue_metamorphic_lab --check
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from shotplan.agents import MockProvider  # noqa: E402
from shotplan.domain.feasibility import check_feasibility  # noqa: E402
from shotplan.domain.models import PlanRequest  # noqa: E402
from shotplan.followup import apply_followup  # noqa: E402
from shotplan.knowledge.tools import get_tools  # noqa: E402
from shotplan.pipeline import run_plan  # noqa: E402

DEFAULT_REPORT = ROOT / "docs" / "dialogue-metamorphic.md"
FAMILIES = ("noop", "idempotent", "commutative", "paraphrase")
MIN_CHECKED = 20  # 低于此数说明门禁空转

# 两条起始 brief：不同城市、不同预算，避免 MR 只在一条白名单路径上成立。
BASES = (
    ("xian", 1500, 6.0),
    ("chengdu", 1200, 5.0),
)


def _brief(city: str, budget: int, hours: float) -> dict[str, Any]:
    return {
        "city": city,
        "date": "2026-10-04",
        "hours": hours,
        "budget_cny": budget,
        "styles": ["tang"],
        "preferences": [],
    }


# (族, 编号, 标签, 源序列, 变换后序列, 语义保持说明)
TRANSFORMS: tuple[tuple[str, str, str, list[str], list[str], str], ...] = (
    ("noop", "D-01", "首插寒暄", ["预算定两千"], ["今天天气不错", "预算定两千"],
     "寒暄被拒答，不改变 brief"),
    ("noop", "D-02", "尾插提问", ["预算定两千"], ["预算定两千", "几点开门?"],
     "提问被拒答，不改变 brief"),
    ("noop", "D-03", "中插新任务", ["预算定两千", "换到苏州"],
     ["预算定两千", "帮我订酒店", "换到苏州"],
     "新任务被拒答，夹在中间也不污染下一轮"),
    ("idempotent", "D-04", "绝对预算重复", ["预算定八百"],
     ["预算定八百", "预算定八百"], "绝对值设两次仍是一次"),
    ("idempotent", "D-05", "绝对时长重复", ["时长四小时"],
     ["时长四小时", "时长四小时"], "绝对值设两次不累加"),
    ("idempotent", "D-06", "城市切换重复", ["换到苏州"],
     ["换到苏州", "换到苏州"], "同一城市切两次不变"),
    ("commutative", "D-07", "预算×城市", ["预算定两千", "换到苏州"],
     ["换到苏州", "预算定两千"], "两个独立字段交换顺序"),
    ("commutative", "D-08", "时长×城市", ["时长四小时", "换到苏州"],
     ["换到苏州", "时长四小时"], "两个独立字段交换顺序"),
    ("commutative", "D-09", "预算×时长", ["预算定两千", "时长四小时"],
     ["时长四小时", "预算定两千"], "两个独立字段交换顺序"),
    ("paraphrase", "D-10", "城市/改成", ["换到苏州"], ["改成苏州"],
     "同一城市意图换动词"),
    ("paraphrase", "D-11", "城市/去", ["换到苏州"], ["去苏州吧"],
     "同一城市意图换句式"),
    ("paraphrase", "D-12", "时长/省略", ["时长四小时"], ["四小时"],
     "同一时长意图省略量词"),
)


@dataclass(frozen=True)
class DialogueCase:
    mr_id: str
    family: str
    label: str
    base_city: str
    source: str
    follow: str
    source_sig: str
    follow_sig: str
    note: str
    held: bool
    generatable: bool


def _run_turns(brief: dict[str, Any], says: list[str]) -> tuple[dict[str, Any], list[str]]:
    request = PlanRequest(**brief).normalized()
    changes: list[str] = []
    for say in says:
        result = apply_followup(request, say)
        request = result.request
        changes.append(f"{say} → {'; '.join(result.changes) or '未识别'}")
    final = request.to_dict()
    final.pop("request_id", None)
    return final, changes


def _sig(brief: dict[str, Any]) -> str:
    return (
        f"city={brief.get('city')} hours={brief.get('hours')} "
        f"budget={brief.get('budget_cny')} styles={brief.get('styles')} "
        f"prefs={brief.get('preferences')}"
    )


def _generatable(brief: dict[str, Any], provider: Any, kb: Any) -> bool:
    """变换后的 brief 必须仍然可行且可生成，防止「两边都坏」冒充不变。"""
    req = PlanRequest(**brief).normalized()
    if not check_feasibility(req, kb).feasible:
        return False
    result = run_plan(req, provider=provider, max_repairs=1)
    return result.status == "ok" and bool(result.plan.slots)


def run_lab() -> dict[str, Any]:
    provider = MockProvider(mode="good")
    kb = get_tools()
    cases: list[DialogueCase] = []
    for city, budget, hours in BASES:
        brief = _brief(city, budget, hours)
        for family, mr_id, label, source, follow, note in TRANSFORMS:
            ds, source_changes = _run_turns(brief, source)
            df, follow_changes = _run_turns(brief, follow)
            held = _sig(ds) == _sig(df)
            generatable = _generatable(df, provider, kb)
            cases.append(
                DialogueCase(
                    mr_id=mr_id,
                    family=family,
                    label=f"{label}/{city}",
                    base_city=city,
                    source=" | ".join(source_changes),
                    follow=" | ".join(follow_changes),
                    source_sig=_sig(ds),
                    follow_sig=_sig(df),
                    note=note,
                    held=held,
                    generatable=generatable,
                )
            )
    violations = [c for c in cases if not c.held or not c.generatable]
    return {
        "cases": cases,
        "total": len(cases),
        "violations": violations,
        "by_family": {f: [c for c in cases if c.family == f] for f in FAMILIES},
    }


def render(result: dict[str, Any]) -> str:
    cases: list[DialogueCase] = result["cases"]
    violations: list[DialogueCase] = result["violations"]
    lines = [
        "# 多轮对话变质测试：语义保持变换下最终 brief 不变",
        "",
        "由 `python -m evals.dialogue_metamorphic_lab --write` 生成；`--check` 比对本文与实测。",
        "方法借鉴 MORTAR（arXiv:2412.15557）的对话级变换族，落在 `followup.py` 的确定性规则上：",
        "输入关系（语义保持的追问变换）⇒ 输出关系（最终 brief 不变）。",
        "每条变换在两条起始 brief（xian/1500 与 chengdu/1200）上各跑一次，",
        "且变换后的 brief 必须通过 `check_feasibility` 并被 `MockProvider(good)` 生成，",
        "防止「两边都坏」冒充不变。不调真实模型，完全可复现。",
        "",
        f"共 {result['total']} 个 case；违反 {len(violations)} 个。",
        "",
        "## 判定明细",
        "",
        "| 关系 | 族 | case | brief 不变 | 变换后可生成 | 说明 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for c in cases:
        lines.append(
            f"| {c.mr_id} | {c.family} | {c.label} | "
            f"{'是' if c.held else '否'} | {'是' if c.generatable else '否'} | {c.note} |"
        )
    if violations:
        lines += ["", "## 违反（brief 漂移或变换后不可生成）", ""]
        for c in violations:
            lines += [
                f"- **{c.mr_id} {c.label}**",
                f"  - 源：{c.source_sig}",
                f"  - 变换：{c.follow_sig}",
                f"  - 源轨迹：{c.source}",
                f"  - 变换轨迹：{c.follow}",
            ]
    sample = next((c for c in cases if c.held and c.generatable), None)
    if sample:
        lines += [
            "",
            "## 一个 case 长什么样",
            "",
            f"- {sample.mr_id} {sample.label}：{sample.note}",
            f"  - 源：{sample.source}",
            f"  - 变换：{sample.follow}",
            f"  - 最终 brief：{sample.source_sig}",
        ]
    lines += [
        "",
        "## 边界与不声称的事",
        "",
        "- 四族变换覆盖 noop 插入 / 幂等复制 / 可交换 / 同义改述，不等于任意对话变换都测过。",
        "- 只比对最终 brief 的 city/hours/budget/styles/preferences，不比对 recognition 文案。",
        "- 起始 brief 固定两条；跨更多城市/预算属于后续扩展，不在本实验范围。",
        f"- 门禁要求纳入判定 ≥ {MIN_CHECKED} 个 case，防止空转。",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.write == args.check:
        parser.error("give exactly one of --write / --check")

    result = run_lab()
    report = render(result)
    problems: list[str] = []
    if result["total"] < MIN_CHECKED:
        problems.append(f"only {result['total']} cases (< {MIN_CHECKED}); gate would be vacuous")
    for c in result["violations"]:
        problems.append(f"{c.mr_id} {c.label}: held={c.held} generatable={c.generatable}")

    if args.write:
        DEFAULT_REPORT.write_text(report, encoding="utf-8", newline="\n")
        print(f"wrote {DEFAULT_REPORT} ({len(report)} chars)")
        return 1 if problems else 0

    if not DEFAULT_REPORT.exists():
        print(f"  STALE {DEFAULT_REPORT.name} missing; run --write")
        return 1
    if DEFAULT_REPORT.read_text(encoding="utf-8") != report:
        print(f"  STALE {DEFAULT_REPORT.name} does not match; run --write")
        return 1
    for problem in problems:
        print(f"  FAIL {problem}")
    print(
        f"dialogue metamorphic: {result['total']} checked, "
        f"{len(result['violations'])} violations"
    )
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
