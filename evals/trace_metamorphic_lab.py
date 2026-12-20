"""轨迹变质测试：语义保持变换下，RunTrace 的阶段序列必须不变。

现有 15 条变质关系（evals/metamorphic_lab.py）只比对 check_feasibility 报告与
plan.slots，从不看管线**怎么走到**那个结果。但「结果对、路径错」是 AI 应用最
隐蔽的一类回归：一次多余的模型修复、一个被跳过的检索阶段、一个偶发的解析重试，
都可能让同一份 brief 走出不同的调用轨迹——成本、延迟、可解释性随之漂移，而
逐点输出校验看不见。

方法借鉴 When-the-Trigger-Fails（tool-calling agent 的变质测试）与 LLMorph
（MR = 输入关系 ⇒ 输出关系）：对 brief 做**表面保持变换**（大小写、request_id、
未知 avoid、列表顺序、clamp 越界），要求两侧轨迹签名相等。两条防误报规则：

1. **flaky 排除**：每侧独立跑 N 次，只有 N 次签名全同才稳定；任一侧不稳定则
   该 case 被排除，不参与违反判定（基线自己就抖，不能怪变换）。
2. **众数判定**：稳定侧用众数签名作代表并保留投票计数，让「3/3 一致」在报告里
   可审查，而不是隐藏在一次采样里。

轨迹签名只取 ``event.name`` 序列，忽略 duration/tokens/cost/run_id 等非确定字段。
不调真实模型，MockProvider(mode="good")，结果可复现；``--check`` 报过期或违反
均退出码 1。

用法：
    python -m evals.trace_metamorphic_lab --write
    python -m evals.trace_metamorphic_lab --check
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from shotplan.agents import MockProvider  # noqa: E402
from shotplan.domain.models import PlanRequest  # noqa: E402
from shotplan.knowledge.tools import get_tools  # noqa: E402
from shotplan.pipeline import run_plan  # noqa: E402

DEFAULT_REPORT = ROOT / "docs" / "trace-metamorphic.md"
CITIES = ("xian", "chengdu", "beijing", "hangzhou")
RUNS = 3
MIN_CHECKED = 20  # 低于此数说明门禁空转，判失败而不是悄悄通过


@dataclass(frozen=True)
class TraceCase:
    tr_id: str
    family: str
    label: str
    base_sig: str
    follow_sig: str
    base_votes: str
    follow_votes: str
    stable: bool
    excluded: bool
    held: bool


def trace_sig(result: Any) -> tuple[str, ...]:
    """只取事件名序列；duration/token/cost/run_id 全部不是轨迹结构。"""
    return tuple(event.name for event in result.trace.events)


def _fmt_sig(sig: tuple[str, ...]) -> str:
    return " → ".join(sig) if sig else "(空轨迹)"


def vote(request: PlanRequest, provider: Any, runs: int = RUNS) -> tuple[tuple[str, ...], bool, str]:
    """独立跑 runs 次，返回 (众数签名, 是否稳定, 投票计数可读串)。

    稳定 = 所有运行签名全同；否则标 flaky 由调用方排除。众数只用于展示，
    不稳定时不参与违反判定。
    """
    sigs = tuple(trace_sig(run_plan(request, provider=provider, max_repairs=1)) for _ in range(runs))
    counts = Counter(sigs)
    mode, _ = counts.most_common(1)[0]
    stable = len(counts) == 1
    votes = ", ".join(f"{n}×[{_fmt_sig(s)}]" for s, n in sorted(counts.items(), key=lambda kv: -kv[1]))
    return mode, stable, votes


def _pairs(kb: Any) -> list[tuple[str, str, str, PlanRequest, PlanRequest]]:
    """(id, 族, 标签, 源输入, 变换后输入)。变换均为语义保持。"""
    out: list[tuple[str, str, str, PlanRequest, PlanRequest]] = []
    for city in CITIES:
        base = PlanRequest(city=city, hours=6.0, budget_cny=1500, styles=["tang"], request_id="fixed")
        out.append(("T-01", "surface", f"{city}/大小写", base,
                    replace(base, city=city.upper(), styles=["TANG"])))
        out.append(("T-02", "surface", f"{city}/request_id", base,
                    replace(base, request_id="a-different-request-id")))
        out.append(("T-03", "surface", f"{city}/未知 avoid", base,
                    replace(base, avoid=["unknown_place_xyz"])))
        locs = kb.locations(city)
        if len(locs) >= 2:
            a, b = locs[0]["id"], locs[1]["id"]
            out.append(("T-04", "surface", f"{city}/avoid 顺序",
                        replace(base, avoid=[a, b]), replace(base, avoid=[b, a])))
            out.append(("T-05", "surface", f"{city}/must_include 顺序",
                        replace(base, must_include=[a, b]), replace(base, must_include=[b, a])))
        out.append(("T-06", "boundary", f"{city}/clamp 等价",
                    replace(base, hours=99.0, budget_cny=-5), replace(base, hours=12.0, budget_cny=0)))
    return out


def check_case(label: str, pair: tuple[str, str, str, PlanRequest, PlanRequest], provider: Any) -> TraceCase:
    tr_id, family, case_label, base, follow = pair
    sb, stable_b, votes_b = vote(base, provider)
    sf, stable_f, votes_f = vote(follow, provider)
    stable = stable_b and stable_f
    return TraceCase(
        tr_id=tr_id,
        family=family,
        label=case_label,
        base_sig=_fmt_sig(sb),
        follow_sig=_fmt_sig(sf),
        base_votes=votes_b,
        follow_votes=votes_f,
        stable=stable,
        excluded=not stable,
        held=sb == sf,
    )


def run_lab() -> dict[str, Any]:
    kb = get_tools()
    provider = MockProvider(mode="good")
    cases = [check_case(f"{pair[0]}/{pair[2]}", pair, provider) for pair in _pairs(kb)]
    checked = [c for c in cases if not c.excluded]
    violations = [c for c in checked if not c.held]
    return {
        "cases": cases,
        "total": len(cases),
        "excluded": len(cases) - len(checked),
        "checked": len(checked),
        "violations": violations,
        "by_family": {fam: [c for c in cases if c.family == fam] for fam in ("surface", "boundary")},
    }


def render(result: dict[str, Any]) -> str:
    cases: list[TraceCase] = result["cases"]
    checked = result["checked"]
    violations: list[TraceCase] = result["violations"]
    lines = [
        "# 轨迹变质测试：语义保持变换下调用轨迹不变",
        "",
        "由 `python -m evals.trace_metamorphic_lab --write` 生成；`--check` 比对本文与实测。",
        "轨迹签名 = `RunTrace.events` 的 `name` 序列，忽略 duration/tokens/cost/run_id。",
        "方法借鉴 When-the-Trigger-Fails 与 LLMorph 的变质关系：输入关系（语义保持变换）",
        "⇒ 输出关系（轨迹签名相等）。每侧独立跑 3 次：全同才稳定，抖动的 case 排除，",
        "稳定侧取众数签名并保留投票计数。MockProvider 离线复现，不调真实模型。",
        "",
        f"共 {result['total']} 个 case；排除 flaky {result['excluded']} 个；"
        f"纳入判定 {checked} 个；轨迹违反 {len(violations)} 个。",
        "",
        "## 判定明细",
        "",
        "| 关系 | 族 | case | 基线稳定 | 排除 | 轨迹不变 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for c in cases:
        lines.append(
            f"| {c.tr_id} | {c.family} | {c.label} | {'是' if c.stable else '否'} | "
            f"{'是' if c.excluded else '否'} | {'—' if c.excluded else ('是' if c.held else '否')} |"
        )
    if violations:
        lines += ["", "## 轨迹违反（变换前后阶段序列不同）", ""]
        for c in violations:
            lines += [
                f"- **{c.tr_id} {c.label}**",
                f"  - 源轨迹：{c.base_sig}",
                f"  - 变换后：{c.follow_sig}",
                f"  - 投票：源 {c.base_votes}｜变换后 {c.follow_votes}",
            ]
    sample = next((c for c in cases if not c.excluded), None)
    if sample:
        lines += [
            "",
            "## 轨迹长什么样（一个稳定样本）",
            "",
            f"- 源：{sample.base_sig}",
            f"- 投票：{sample.base_votes}",
        ]
    lines += [
        "",
        "## 边界与不声称的事",
        "",
        "- 只覆盖 4 城 × 6 类表面变换；不等于任意语义保持变换都测过。",
        "- 签名只含阶段名，不检验阶段内部的 detail/outcome；同阶段不同决策不在本实验范围。",
        "- flaky 排除意味着基线不稳定的 case 不进违反计数——它报告不确定性，不假装判过。",
        f"- 门禁要求纳入判定 ≥ {MIN_CHECKED} 个，防止全被排除造成空转。",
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
    if result["checked"] < MIN_CHECKED:
        problems.append(
            f"only {result['checked']} cases checked (< {MIN_CHECKED}); gate would be vacuous"
        )
    for c in result["violations"]:
        problems.append(f"{c.tr_id} {c.label}: trace changed {c.base_sig} -> {c.follow_sig}")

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
        f"trace metamorphic: {result['checked']} checked, {result['excluded']} flaky excluded, "
        f"{len(result['violations'])} violations"
    )
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
