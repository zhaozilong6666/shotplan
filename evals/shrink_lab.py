"""失败输入最小化门禁：fuzz 抓到崩溃时，能否把混乱 brief 缩到责任字段？

一个 fuzz 崩溃的 brief 通常 9 个字段全是垃圾，工程师无法一眼看出哪个字段
是真凶。Delta debugging（Zeller 2002）把输入看成字段集合，反复试「去掉哪
一半仍失败」，收敛到 1-minimal：再删任一个字段都不再失败。

本实验验证三件事：

1. **收敛性**：多个字段全垃圾的失败 brief，能归约到只保留真正的责任字段；
2. **判定独立性**：用独立函数复验 1-minimal，不依赖归约自身的 probe；
3. **负对照**：基线（不失败）输入不会被伪造出一个最小失败集。

关于「失败」的来源：当前 fuzz 全绿，没有真实崩溃可归约。为了得到一个
**确定、可复现、可判定**的失败样例，本实验在 pipeline 边界注入一个受控故障
（非法日期字符串到达 planner 就抛异常），模拟 fuzz 抓到的契约违反。这是
故障注入的测试夹具，不是产品缺陷；报告里如实标注。若将来 fuzz 抓到真实
崩溃，可用同一套 ddmin 归约同一条路径。

归约算法本身在 ``src/shotplan/failure_minimize.py``，stdlib-only，不含
pipeline 依赖；本实验只负责把它接到一个真实失败判定上并做成门禁。

用法：
    python -m evals.shrink_lab --write
    python -m evals.shrink_lab --check
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import shotplan.pipeline as pipeline  # noqa: E402
from shotplan.agents import MockProvider  # noqa: E402
from shotplan.domain.models import PlanRequest  # noqa: E402
from shotplan.failure_minimize import (  # noqa: E402
    ddmin,
    is_one_minimal,
    minimize_brief,
)

DEFAULT_REPORT = ROOT / "docs" / "failure-minimization.md"

# 受控故障：这个非法日期到达 planner 就抛异常，模拟 fuzz 抓到的契约违反。
TRIGGER = "2026-02-30"
BASELINE: dict[str, Any] = {
    "city": "xian", "date": "2026-10-04", "hours": 6.0, "budget_cny": 1500,
    "party_size": 1, "styles": ["tang"], "preferences": [],
    "must_include": [], "avoid": [],
}
FAILING: dict[str, Any] = {
    "city": "beijing", "date": TRIGGER, "hours": -1, "budget_cny": 10**12,
    "party_size": -5, "styles": ["🎎" * 80], "preferences": ["x"],
    "must_include": ["nope"], "avoid": ["also-nope"],
}
FIELDS = list(BASELINE)


def _install_fault() -> Any:
    """在 pipeline 边界装一个确定性故障，返回卸载用的原始函数。"""
    original = pipeline.run_plan

    def faulty(request: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(request, PlanRequest) and request.date == TRIGGER:
            raise ValueError("INJECTED: illegal date reached planner")
        return original(request, *args, **kwargs)

    pipeline.run_plan = faulty
    return original


def build_fails() -> Any:
    """返回一个判定 brief 是否触发契约违反的谓词。"""
    original = _install_fault()
    provider = MockProvider("good")

    def fails(brief: dict[str, Any]) -> bool:
        try:
            result = pipeline.run_plan(
                PlanRequest.from_dict(brief), provider=provider, max_repairs=1
            )
        except ValueError as exc:
            return "INJECTED" in str(exc)
        except Exception:  # noqa: BLE001 - 任何异常都算契约违反
            return True
        return result.status not in {"ok", "infeasible", "error"}

    fails._original = original  # type: ignore[attr-defined]
    return fails


def run_lab() -> dict[str, Any]:
    fails = build_fails()
    try:
        if not fails(FAILING):
            raise RuntimeError("injected fault did not trigger on the failing brief")
        if fails(BASELINE):
            raise RuntimeError("baseline brief triggered the fault unexpectedly")

        reduction, minimal = minimize_brief(FAILING, BASELINE, fails, FIELDS)
        responsible = list(reduction.components)

        # 判定独立性：不依赖归约内部的 probe，重新验一遍 1-minimal。
        def test_subset(subset: list[str]) -> bool:
            candidate = dict(BASELINE)
            for key in subset:
                candidate[key] = FAILING[key]
            return fails(candidate)

        one_minimal = is_one_minimal(responsible, test_subset)
        still_fails = fails(minimal)
        baseline_clean = not test_subset([])

        # 负对照：对一个不失败的「假 failing」调用 ddmin，必须返回未收敛。
        no_failure = ddmin(FIELDS, lambda subset: False)

        checks = {
            "single_culprit": responsible == ["date"],
            "one_minimal": one_minimal,
            "still_fails": still_fails,
            "baseline_clean": baseline_clean,
            "negative_not_converged": no_failure.converged is False,
            "calls_bounded": 0 < reduction.test_calls <= 200,
        }
        return {
            "checks": checks,
            "all_pass": all(checks.values()),
            "responsible": responsible,
            "minimal_brief": minimal,
            "test_calls": reduction.test_calls,
            "history": reduction.history,
            "field_count_before": len(FIELDS),
            "field_count_after": len(responsible),
        }
    finally:
        pipeline.run_plan = fails._original  # type: ignore[attr-defined]


def render(result: dict[str, Any]) -> str:
    checks = result["checks"]
    lines = [
        "# 失败输入最小化（Delta Debugging）",
        "",
        "> 由 `python -m evals.shrink_lab --write` 生成；`--check` 比对本文与实测。",
        "",
        "模糊测试证明「任何输入都不会让系统崩」。但一旦真抓到崩溃，",
        "原始 brief 往往 9 个字段全是垃圾；工程师需要知道哪个字段才是真凶。",
        "本实验把 Zeller 的 delta debugging 接进来：把 brief 看成字段集合，",
        "反复试「去掉哪一半仍失败」，收敛到 1-minimal。",
        "",
        "## 失败来源（如实标注）",
        "",
        "当前 fuzz 全绿，没有真实崩溃可归约。为得到确定、可复现、可判定的",
        f"失败样例，在 pipeline 边界注入受控故障：日期恰为 `{TRIGGER}` 时抛异常，",
        "模拟 fuzz 抓到的契约违反。**这是测试夹具，不是产品缺陷**。",
        "真实崩溃出现时，归约走同一条路径（`fails` 谓词可替换）。",
        "",
        "## 结果",
        "",
        f"- 归约前字段数：**{result['field_count_before']}**；归约后：**{result['field_count_after']}**",
        f"- 责任字段：`{', '.join(result['responsible'])}`",
        f"- 归约验证调用次数：**{result['test_calls']}**",
        "",
        "| 检查 | 期望 | 结果 |",
        "| --- | --- | --- |",
    ]
    for name, ok in checks.items():
        lines.append(f"| `{name}` | 成立 | {'通过' if ok else '失败'} |")
    lines += [
        "",
        "## 最小失败 brief（保留责任字段，其余回基线）",
        "",
        "```json",
        _json(result["minimal_brief"]),
        "```",
        "",
        "## 边界与不声称的事",
        "",
        "- **1-minimal ≠ 全局最小**：保证「再删任一个字段就失败」，不声称是所有",
        "  最小失败集里最小的一个。多字段组合失败时可能只找到其中一个。",
        "- **test 必须确定性**：归约假设同一候选调用两次结果一致；本项目固定",
        "  `MockProvider` 与种子，随机 provider 下不保证收敛。",
        "- **不判断失败本身**：什么叫失败由 `fails` 谓词决定，本实验只做归约。",
        "- 受控故障只覆盖「字段取特定值触发」这一类；字段缺失（fuzz 会删字段）",
        "  是另一类变化，本实验不混在一起。",
        "",
    ]
    return "\n".join(lines)


def _json(obj: Any) -> str:
    import json
    return json.dumps(obj, ensure_ascii=False, indent=2)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.write == args.check:
        parser.error("give exactly one of --write / --check")

    result = run_lab()
    report = render(result)
    if args.write:
        DEFAULT_REPORT.write_text(report, encoding="utf-8", newline="\n")
        print(f"wrote {DEFAULT_REPORT} ({len(report)} chars)")
    else:
        if not DEFAULT_REPORT.exists():
            print(f"  STALE {DEFAULT_REPORT.name} missing; run --write")
            return 1
        if DEFAULT_REPORT.read_text(encoding="utf-8") != report:
            print(f"  STALE {DEFAULT_REPORT.name} does not match; run --write")
            return 1

    print(
        f"shrink lab: {sum(result['checks'].values())}/{len(result['checks'])} checks, "
        f"{result['field_count_before']}->{result['field_count_after']} fields, "
        f"{result['test_calls']} probe calls"
    )
    return 0 if result["all_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
