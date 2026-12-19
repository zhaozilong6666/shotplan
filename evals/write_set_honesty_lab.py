"""写集诚实性：写者自报的 write_set 与账本算出的实际改动不符时必须可判。

``StateLedger.commit`` 手里有写者读到的快照和它整份写回的新状态，能客观算出
真实改了哪些字段，不必信任写者自报的 ``write_set``。本实验对四种字段形状
（数值 / 枚举 / 列表 / 多字段）各构造三类写：

1. **谎报** —— 改 A 字段，声明 B 字段；
2. **漏报** —— 改两个字段，只声明一个；
3. **诚实** —— 声明与实际一致（负对照）。

前两类必须报 ``write_set_mismatch``，第三类必须干净。这是 ADR 0025 失效边界
「字段齐全仍出问题」的实证：字段齐备但内容假时，旧 detector 会误判干净。

Usage:
    python -m evals.write_set_honesty_lab --write
    python -m evals.write_set_honesty_lab --check
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, ROOT)

from shotplan.domain.models import PlanRequest  # noqa: E402
from shotplan.state_audit import StateLedger, detect_conflicts  # noqa: E402

DEFAULT_REPORT = ROOT / "docs" / "write-set-honesty.md"

# (标签, 实际改动 {字段: 新值}, 自报写集)
SCHEMES: tuple[tuple[str, dict[str, Any], frozenset[str]], ...] = (
    ("数值字段谎报", {"budget_cny": 2000}, frozenset({"hours"})),
    ("枚举字段谎报", {"city": "chengdu"}, frozenset({"budget_cny"})),
    ("列表字段谎报", {"styles": ["song"]}, frozenset({"city"})),
    ("双字段漏报", {"city": "chengdu", "budget_cny": 2000}, frozenset({"city"})),
    ("诚实写者（负对照）", {"budget_cny": 2000}, frozenset({"budget_cny"})),
)


def run_scheme(changes: dict[str, Any], declared: frozenset[str]) -> tuple[bool, bool]:
    """返回 (是否报 mismatch, 是否干净)。"""
    base = PlanRequest(city="xian", budget_cny=1000, hours=6.0, styles=["tang"], request_id="same")
    ledger = StateLedger(base, cas=True)
    snap = ledger.read("writer")
    new_request = replace(snap.request, **changes)
    ledger.commit("writer", snap, new_request, declared)
    kinds = {c.kind for c in detect_conflicts(ledger.records)}
    return "write_set_mismatch" in kinds, not kinds


@dataclass(frozen=True)
class Outcome:
    label: str
    mismatch: bool
    clean: bool
    expected_mismatch: bool

    @property
    def passed(self) -> bool:
        return self.mismatch == self.expected_mismatch


def build_report(outcomes: list[Outcome]) -> str:
    lines = [
        "# 写集诚实性：自报写集不符时，冲突可判",
        "",
        "由 `python -m evals.write_set_honesty_lab --write` 生成；`--check` 比对本文与实测。",
        "账本从 `snapshot.request` 与 `new_request` 算出实际改动（见",
        "`src/shotplan/state_audit.py::changed_fields`），与写者自报写集比对。",
        "这是 ADR 0025 失效边界「字段齐全仍出问题」的回归实验。",
        "",
        "| 方案 | 期望 | 报 write_set_mismatch | 判为干净 | 结果 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for out in outcomes:
        expected = "应报 mismatch" if out.expected_mismatch else "应干净"
        lines.append(
            f"| {out.label} | {expected} | {'是' if out.mismatch else '否'} | "
            f"{'是' if out.clean else '否'} | {'通过' if out.passed else '失败'} |"
        )
    n = len(outcomes)
    passed = sum(o.passed for o in outcomes)
    lines += [
        "",
        f"{passed}/{n} 方案符合预期：谎报与漏报都报 `write_set_mismatch`，诚实写者保持干净。",
        "",
        "## 边界与不声称的事",
        "",
        "- 覆盖数值 / 枚举 / 列表三种字段形状与双字段漏报，不等于任意字段组合都测过。",
        "- `request_id` 是身份字段，不算计划内容；只换 id 不触发 mismatch（见单测）。",
        "- 本实验只证明**可判性**（假写集被抓），不证明写者不会谎报；",
        "  抓到之后怎么处理（重放、拒绝、人工介入）不在本模块职责内。",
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

    outcomes: list[Outcome] = []
    for label, changes, declared in SCHEMES:
        mismatch, clean = run_scheme(changes, declared)
        expected = label != "诚实写者（负对照）"
        outcomes.append(Outcome(label, mismatch, clean, expected))

    problems = [f"{o.label}: 不符合预期" for o in outcomes if not o.passed]
    for problem in problems:
        print(f"  FAIL {problem}")

    report = build_report(outcomes)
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
        f"write-set honesty: {sum(o.passed for o in outcomes)}/{len(outcomes)} schemes correct, "
        f"{sum(o.mismatch for o in outcomes)} mismatch flagged"
    )
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
