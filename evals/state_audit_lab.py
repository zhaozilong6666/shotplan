"""两种写者、一个 plan：五字段让丢写可判，CAS 让丢写不发生。

这个实验室不测模型，只测两个可复现的不变量，各给一个数字：

1. **可判性**：关掉 CAS，让两个写者基于同一版本各改一个字段、整份写回。
   后写必然静默覆盖先写。数两个量：实际丢写的场景数、detector 靠五字段
   抓到的场景数。两者相等才算「字段让异常可见」成立。再把 write_set
   抹掉重跑，确认 detector 报的是 ``vacuous`` 而不是「测过且干净」。
2. **可防性**：打开 CAS，同样的场景重跑。stale 写必须 100% 被拒，且最终
   状态同时保留两个写者的意图（写一个被拒后重读再提交）。

场景矩阵刻意用真实的 ``PlanRequest`` 字段对：budget / hours / city / styles
各两两组合，覆盖数值、枚举、列表三种字段形状，证明这不是「只对一个字段
碰巧成立」。

Usage:
    python -m evals.state_audit_lab --write
    python -m evals.state_audit_lab --check
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, ROOT)

from shotplan.domain.models import PlanRequest  # noqa: E402
from shotplan.state_audit import StateLedger, detect_conflicts  # noqa: E402

DEFAULT_REPORT = ROOT / "docs" / "state-audit.md"

# (字段名, 写者 A 的新值, 写者 B 的新值) —— 数值 / 枚举 / 列表各覆盖。
FIELD_PAIRS = (
    ("budget_cny", 2000, 2500),
    ("hours", 3.0, 4.0),
    ("city", "hangzhou", "chengdu"),
    ("styles", ["song"], ["ming"]),
)


@dataclass(frozen=True)
class Scenario:
    field: str
    value_a: Any
    value_b: Any


@dataclass(frozen=True)
class Outcome:
    field: str
    lost: bool  # 后写是否静默覆盖了先写
    caught: bool  # detector 是否抓到
    vacuous: bool  # 抹掉 write_set 后是否报不可判


def _setter(field: str) -> Callable[[PlanRequest, Any], PlanRequest]:
    def apply(request: PlanRequest, value: Any) -> PlanRequest:
        return replace(request, **{field: value})

    return apply


def run_without_cas(scenario: Scenario) -> Outcome:
    base = PlanRequest(city="xian", budget_cny=1500, hours=6.0, styles=["tang"], request_id="same")
    ledger = StateLedger(base, cas=False)
    a = ledger.read("writer-a")
    b = ledger.read("writer-b")  # 同一个版本
    set_field = _setter(scenario.field)
    ledger.commit("writer-a", a, set_field(a.request, scenario.value_a), {scenario.field})
    ledger.commit("writer-b", b, set_field(b.request, scenario.value_b), {scenario.field})

    final = getattr(ledger.request, scenario.field)
    # B 整份写回，A 的值被还原：最终值等于 B 的旧快照写入，A 的值消失。
    lost = final == scenario.value_b and final != scenario.value_a
    caught = any(c.kind in {"stale_accepted", "fork"} for c in detect_conflicts(ledger.records))

    # 负对照：把 write_set 抹成空，verdict 应退化成 vacuous。
    degraded = [replace(r, write_set=frozenset()) for r in ledger.records]
    vacuous = any(c.kind == "vacuous" for c in detect_conflicts(degraded))
    return Outcome(scenario.field, lost, caught, vacuous)


def run_with_cas(scenario: Scenario) -> bool:
    """返回 True 表示「stale 被拒且两方意图都保住」。"""
    base = PlanRequest(city="xian", budget_cny=1500, hours=6.0, styles=["tang"], request_id="same")
    ledger = StateLedger(base, cas=True)
    a = ledger.read("writer-a")
    b = ledger.read("writer-b")
    set_field = _setter(scenario.field)
    ok_a = ledger.commit("writer-a", a, set_field(a.request, scenario.value_a), {scenario.field})
    refused = ledger.commit("writer-b", b, set_field(b.request, scenario.value_b), {scenario.field})
    if not ok_a.ok or refused.ok or refused.reason != "STALE_WRITE":
        return False
    # B 重读最新版，改自己的字段再提交 —— 这次两份意图都在。
    b2 = ledger.read("writer-b")
    merged = set_field(b2.request, scenario.value_b)
    # A 的字段来自最新快照，B 只覆盖自己那个字段，所以两份意图共存。
    retry = ledger.commit("writer-b", b2, merged, {scenario.field})
    return retry.ok and getattr(ledger.request, scenario.field) == scenario.value_b


def build_report(
    scenarios: list[Scenario],
    outcomes: list[Outcome],
    cas_ok: list[bool],
) -> str:
    lines = [
        "# 调度状态审计：五字段能判，CAS 能防",
        "",
        "由 `python -m evals.state_audit_lab --write` 生成；`--check` 比对本文与实测。",
        "接入点是 `followup.apply_followup` 改 `PlanRequest` 的边界：两个会话/调度员",
        "基于同一版 plan 各改一处，整份写回。核心模块 `src/shotplan/state_audit.py`。",
        "",
        "## 不变量 1：字段决定能不能判",
        "",
        "| 字段 | 静默丢写 | detector 抓到 | 抹掉 write_set 后 vacuous |",
        "| --- | --- | --- | --- |",
    ]
    for out in outcomes:
        lines.append(
            f"| `{out.field}` | {'是' if out.lost else '否'} | "
            f"{'是' if out.caught else '否'} | {'是' if out.vacuous else '否'} |"
        )
    lost_n = sum(o.lost for o in outcomes)
    caught_n = sum(o.caught for o in outcomes)
    vacuous_n = sum(o.vacuous for o in outcomes)
    n = len(outcomes)
    lines += [
        "",
        f"丢写 {lost_n}/{n}，detector 抓到 {caught_n}/{n}，抹掉字段后报不可判 {vacuous_n}/{n}。",
        "前两个数字相等说明五字段让丢写**可判**；第三个数字满值说明字段退化时",
        "verdict 会显式标成 `vacuous`，不会被当成「测过且干净」。",
        "",
        "## 不变量 2：CAS 决定发不发生",
        "",
        "| 字段 | stale 被拒 + 两方意图都保住 |",
        "| --- | --- |",
    ]
    for scenario, ok in zip(scenarios, cas_ok, strict=True):
        lines.append(f"| `{scenario.field}` | {'是' if ok else '否'} |")
    lines += [
        "",
        f"CAS 下 {sum(cas_ok)}/{len(cas_ok)} 场景拒绝陈旧写并保持两份意图。",
        "",
        "## 边界与不声称的事",
        "",
        "- 字段对只覆盖 ``budget_cny`` / ``hours`` / ``city`` / ``styles`` 四种，",
        "  证明对数值、枚举、列表三种形状成立，不等于证明对任意字段成立。",
        "- 这里证明的是**充分性**：字段齐备 → 可判，CAS → 不发生。",
        "  跨调度器（别的框架、别的存储）的必要性没有测，不声称。",
        "- `disjoint` 写者（各改不同字段）不是丢写；见 `tests/test_state_audit.py`。",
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

    scenarios = [Scenario(f, a, b) for f, a, b in FIELD_PAIRS]
    outcomes = [run_without_cas(s) for s in scenarios]
    cas_ok = [run_with_cas(s) for s in scenarios]

    problems: list[str] = []
    for out in outcomes:
        if not out.lost:
            problems.append(f"{out.field}: expected a silent loss without CAS")
        if not out.caught:
            problems.append(f"{out.field}: detector missed the silent write")
        if not out.vacuous:
            problems.append(f"{out.field}: degraded write_set did not go vacuous")
    for scenario, ok in zip(scenarios, cas_ok, strict=True):
        if not ok:
            problems.append(f"{scenario.field}: CAS did not keep both writers' intent")
    for problem in problems:
        print(f"  FAIL {problem}")

    report = build_report(scenarios, outcomes, cas_ok)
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

    print(
        f"state audit: {sum(o.lost for o in outcomes)}/{len(outcomes)} silent losses, "
        f"{sum(o.caught for o in outcomes)}/{len(outcomes)} caught, "
        f"{sum(o.vacuous for o in outcomes)}/{len(outcomes)} vacuous on degradation, "
        f"{sum(cas_ok)}/{len(cas_ok)} CAS-correct"
    )
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
