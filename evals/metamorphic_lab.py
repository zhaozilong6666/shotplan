"""变质测试（Metamorphic Testing）：brief→plan 的语义保持变换不变量。

变质测试缓解 oracle problem：不判断单个输出「对不对」，而是对输入做语义保持
变换，要求输出之间满足必然关系；关系被违反即发现缺陷，无需逐点标注期望输出。

shotplan 已有确定性校验器（oracle），但 ``check_feasibility`` 与 ``run_plan``
的**结构性性质**（单调性、不变性）逐点测试覆盖不到：每个点单独看都对，关系
错了却看不见。本实验室把这类性质写成 15 条可机械判定的变质关系（MR），跨
8 城 × 多配置运行，任一违反退出码 1。

不调真实模型，MockProvider(mode="good")，结果可复现。

用法：
    python -m evals.metamorphic_lab --write
    python -m evals.metamorphic_lab --check
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from shotplan.agents import MockProvider  # noqa: E402
from shotplan.domain.feasibility import check_feasibility  # noqa: E402
from shotplan.domain.models import PlanRequest  # noqa: E402
from shotplan.knowledge.tools import get_tools  # noqa: E402
from shotplan.pipeline import run_plan  # noqa: E402

DEFAULT_REPORT = ROOT / "docs" / "metamorphic-testing.md"
E2E_CITIES = ("xian", "chengdu", "beijing", "hangzhou")


@dataclass(frozen=True)
class MRResult:
    mr_id: str
    family: str
    case: str
    held: bool
    detail: str = ""


def _report_equal(kb: Any, a: PlanRequest, b: PlanRequest) -> bool:
    return check_feasibility(a, kb).to_dict() == check_feasibility(b, kb).to_dict()


def _slot_sig(result: Any) -> tuple[tuple[str, str, str, str], ...]:
    if not result.plan:
        return ()
    return tuple((s.start, s.end, s.activity, s.location_id) for s in result.plan.slots)


def _passes(result: Any) -> bool:
    return result.status == "ok" and result.validation.hard_pass and bool(result.plan.slots)


# --- 不变性 MR：语义保持变换后输出必须完全相同 -------------------------------- #
def mr_case_invariance(kb: Any) -> list[MRResult]:
    out = []
    for city in kb.city_ids():
        a = PlanRequest(city=city.upper(), styles=["TANG"], hours=6.0, budget_cny=1000, request_id="fixed")
        b = replace(a, city=city, styles=["tang"])
        out.append(MRResult("MR-01", "invariance", city, _report_equal(kb, a, b)))
    return out


def mr_request_id_invariance(kb: Any) -> list[MRResult]:
    base = PlanRequest(city="xian", hours=6.0, budget_cny=1000, request_id="fixed")
    other = replace(base, request_id="a-completely-different-id")
    return [MRResult("MR-02", "invariance", "xian", _report_equal(kb, base, other))]


def mr_normalized_idempotent(kb: Any) -> list[MRResult]:
    base = PlanRequest(
        city="XIAN", hours=99.0, budget_cny=-5, styles=["TANG", " tang "],
        avoid=[" NOPE "], request_id="fixed",
    )
    n1 = base.normalized()
    n2 = n1.normalized()
    return [MRResult("MR-03", "invariance", "normalize-twice", n1 == n2)]


def mr_unknown_avoid_noop(kb: Any) -> list[MRResult]:
    out = []
    for city in kb.city_ids():
        base = PlanRequest(city=city, hours=6.0, budget_cny=1000, styles=["tang"], request_id="fixed")
        more = replace(base, avoid=["unknown_place_xyz"])
        out.append(MRResult("MR-04", "invariance", city, _report_equal(kb, base, more)))
    return out


def mr_avoid_order(kb: Any) -> list[MRResult]:
    out = []
    for city in kb.city_ids():
        locs = kb.locations(city)
        if len(locs) < 2:
            continue
        a, b = locs[0]["id"], locs[1]["id"]
        base = PlanRequest(city=city, hours=6.0, budget_cny=1000, styles=["tang"], request_id="fixed")
        follow = replace(base, avoid=[b, a])
        out.append(MRResult("MR-05", "invariance", city, _report_equal(kb, replace(base, avoid=[a, b]), follow)))
    return out


def mr_must_order(kb: Any) -> list[MRResult]:
    out = []
    for city in kb.city_ids():
        locs = kb.locations(city)
        if len(locs) < 2:
            continue
        a, b = locs[0]["id"], locs[1]["id"]
        base = PlanRequest(city=city, hours=6.0, budget_cny=1000, styles=["tang"], request_id="fixed")
        follow = replace(base, must_include=[b, a])
        out.append(MRResult("MR-06", "invariance", city, _report_equal(kb, replace(base, must_include=[a, b]), follow)))
    return out


def mr_clamp_stability(kb: Any) -> list[MRResult]:
    base = PlanRequest(city="xian", hours=6.0, budget_cny=1000, request_id="fixed")
    pairs = (
        ("hours-above-cap", replace(base, hours=99.0), replace(base, hours=12.0)),
        ("hours-below-floor", replace(base, hours=-5.0), replace(base, hours=1.0)),
        ("budget-below-zero", replace(base, budget_cny=-5), replace(base, budget_cny=0)),
    )
    return [MRResult("MR-07", "invariance", label, _report_equal(kb, x, y)) for label, x, y in pairs]


# --- 单调性 MR：约束放松后可行性不得退化 --------------------------------------- #
def mr_budget_monotone(kb: Any) -> list[MRResult]:
    out = []
    for city in kb.city_ids():
        for hours in (1.5, 3.0, 6.0):
            # 1.5h can only shoot in the styling studio: its floor is ~850
            # (styling + studio + transfer), so the 350 boundary only applies
            # to bookings long enough to reach an outdoor spot.
            base_budget = 350 if hours > 1.5 else 1500
            base = PlanRequest(city=city, hours=hours, budget_cny=base_budget, styles=["tang"], request_id="fixed")
            if not check_feasibility(base, kb).feasible:
                continue
            hi = replace(base, budget_cny=5000)
            out.append(MRResult("MR-08", "monotonicity", f"{city}/{hours}h", check_feasibility(hi, kb).feasible))
    return out


def mr_hours_monotone(kb: Any) -> list[MRResult]:
    out = []
    for city in kb.city_ids():
        for must in ([], [kb.locations(city)[0]["id"]]):
            base = PlanRequest(
                city=city, hours=3.0, budget_cny=5000, styles=["tang"], must_include=must, request_id="fixed"
            )
            if not check_feasibility(base, kb).feasible:
                continue
            hi = replace(base, hours=12.0)
            out.append(
                MRResult("MR-09", "monotonicity", f"{city}/must={bool(must)}", check_feasibility(hi, kb).feasible)
            )
    return out


def mr_avoid_cannot_improve(kb: Any) -> list[MRResult]:
    out = []
    for city in kb.city_ids():
        free = [item["id"] for item in kb.locations(city) if item["cost_cny"] == 0]
        if not free:
            continue
        base = PlanRequest(city=city, hours=6.0, budget_cny=1000, styles=["tang"], request_id="fixed")
        more = replace(base, avoid=[free[0]])
        base_f = check_feasibility(base, kb).feasible
        more_f = check_feasibility(more, kb).feasible
        held = (not more_f) or base_f
        out.append(MRResult("MR-10", "monotonicity", city, held, f"feasible {base_f}->{more_f}"))
    return out


def mr_avoid_free_raises_floor(kb: Any) -> list[MRResult]:
    """ADR 0024 的回归关系：排除全部免费场地，成本下限必须严格上升。"""
    out = []
    for city in kb.city_ids():
        free = [item["id"] for item in kb.locations(city) if item["cost_cny"] == 0]
        if not free:
            continue
        base = PlanRequest(city=city, hours=6.0, budget_cny=1000, styles=["tang"], request_id="fixed")
        avoided = replace(base, avoid=free)
        m0 = check_feasibility(base, kb).minimums["min_budget_cny"]
        m1 = check_feasibility(avoided, kb).minimums["min_budget_cny"]
        out.append(MRResult("MR-11", "monotonicity", city, m1 > m0, f"floor {m0}->{m1}"))
    return out


def mr_must_paid_raises_floor(kb: Any) -> list[MRResult]:
    out = []
    for city in kb.city_ids():
        paid = [item for item in kb.locations(city) if item["cost_cny"] > 0]
        if not paid:
            continue
        base = PlanRequest(city=city, hours=6.0, budget_cny=1000, styles=["tang"], request_id="fixed")
        more = replace(base, must_include=[paid[0]["id"]])
        m0 = check_feasibility(base, kb).minimums["min_budget_cny"]
        m1 = check_feasibility(more, kb).minimums["min_budget_cny"]
        out.append(MRResult("MR-12", "monotonicity", city, m1 >= m0, f"floor {m0}->{m1}"))
    return out


# --- 端到端 MR：变换不改变管线的硬校验结果 ------------------------------------- #
def mr_e2e_budget(kb: Any, provider: Any) -> list[MRResult]:
    out = []
    for city in E2E_CITIES:
        base = PlanRequest(city=city, hours=6.0, budget_cny=800, styles=["tang"], request_id="fixed")
        big = replace(base, budget_cny=5000)
        ok_b = _passes(run_plan(base, provider=provider, max_repairs=1))
        ok_big = _passes(run_plan(big, provider=provider, max_repairs=1))
        held = (not ok_b) or ok_big
        out.append(MRResult("MR-13", "end-to-end", city, held, f"hard_pass {ok_b}->{ok_big}"))
    return out


def mr_e2e_case(kb: Any, provider: Any) -> list[MRResult]:
    out = []
    for city in E2E_CITIES:
        base = PlanRequest(city=city, hours=6.0, budget_cny=1500, styles=["tang"], request_id="fixed")
        up = replace(base, city=city.upper(), styles=["TANG"])
        rb = run_plan(base, provider=provider, max_repairs=1)
        ru = run_plan(up, provider=provider, max_repairs=1)
        held = (_passes(rb), _slot_sig(rb)) == (_passes(ru), _slot_sig(ru))
        out.append(MRResult("MR-14", "end-to-end", city, held))
    return out


def mr_e2e_unknown_avoid(kb: Any, provider: Any) -> list[MRResult]:
    out = []
    for city in E2E_CITIES:
        base = PlanRequest(city=city, hours=6.0, budget_cny=1500, styles=["tang"], request_id="fixed")
        more = replace(base, avoid=["unknown_place_xyz"])
        rb = run_plan(base, provider=provider, max_repairs=1)
        rm = run_plan(more, provider=provider, max_repairs=1)
        held = (rb.status, _slot_sig(rb)) == (rm.status, _slot_sig(rm))
        out.append(MRResult("MR-15", "end-to-end", city, held))
    return out


MRS = (
    ("MR-01", "invariance", "city/styles 大小写不影响可行性判定", mr_case_invariance),
    ("MR-02", "invariance", "request_id 不影响可行性判定", mr_request_id_invariance),
    ("MR-03", "invariance", "normalized 幂等", mr_normalized_idempotent),
    ("MR-04", "invariance", "avoid 未知地点是空操作", mr_unknown_avoid_noop),
    ("MR-05", "invariance", "avoid 列表顺序不影响判定", mr_avoid_order),
    ("MR-06", "invariance", "must_include 列表顺序不影响判定", mr_must_order),
    ("MR-07", "invariance", "越界字段 clamp 到边界等价", mr_clamp_stability),
    ("MR-08", "monotonicity", "预算提高不使可行方案变不可行", mr_budget_monotone),
    ("MR-09", "monotonicity", "时长延长不使可行 brief 变不可行", mr_hours_monotone),
    ("MR-10", "monotonicity", "增加 avoid 不改善可行性", mr_avoid_cannot_improve),
    ("MR-11", "monotonicity", "排除全部免费场地抬高成本下限（ADR 0024）", mr_avoid_free_raises_floor),
    ("MR-12", "monotonicity", "必去收费场地不降低成本下限", mr_must_paid_raises_floor),
    ("MR-13", "end-to-end", "预算提高不使硬校验退化", mr_e2e_budget),
    ("MR-14", "end-to-end", "大小写变换不改变生成的方案", mr_e2e_case),
    ("MR-15", "end-to-end", "avoid 未知地点不改变生成的方案", mr_e2e_unknown_avoid),
)


def run_lab() -> dict[str, Any]:
    kb = get_tools()
    provider = MockProvider(mode="good")
    results: list[MRResult] = []
    for _mr_id, family, _desc, fn in MRS:
        results.extend(fn(kb, provider) if family == "end-to-end" else fn(kb))
    problems = [r for r in results if not r.held]
    return {"results": results, "problems": problems, "total": len(results)}


def render(result: dict[str, Any]) -> str:
    lines = [
        "# 变质测试：brief→plan 的语义保持变换不变量",
        "",
        "由 `python -m evals.metamorphic_lab --write` 生成；`--check` 比对本文与实测。",
        "",
        "## 为什么是变质测试",
        "",
        "变质测试（Metamorphic Testing）缓解 oracle problem：不判断单个输出「对不对」，",
        "而是对输入做语义保持变换，要求输出之间满足必然关系。关系被违反即发现缺陷，",
        "无需逐点标注期望输出。shotplan 已有确定性校验器（oracle），但",
        "`check_feasibility` 与 `run_plan` 的**结构性性质**（单调性、不变性）逐点测试",
        "覆盖不到：每个点单独都对，关系错了却看不见。这里把这类性质写成 15 条 MR。",
        "",
        "来源：[Segura et al. 综述](https://eprints.whiterose.ac.uk/id/eprint/110335/1/segura16-tse.pdf)、",
        "[MT4NLP 关系目录](https://mt4nlp.github.io/)、",
        "[LLMorph (ICSME'25)](http://github.com/steven-b-cho/llmorph)、",
        "[plumbline](https://github.com/Bhargs24/plumbline)、",
        "[When-the-Trigger-Fails](https://github.com/Wyllgner/When-the-Trigger-Fails)。",
        "",
        "## MR 清单与实测",
        "",
        "| MR | 族 | 关系 | 检查点 | 通过 | 状态 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    by_mr: dict[str, list[MRResult]] = {}
    for r in result["results"]:
        by_mr.setdefault(r.mr_id, []).append(r)
    for mr_id, family, desc, _fn in MRS:
        rs = by_mr.get(mr_id, [])
        passed = sum(r.held for r in rs)
        status = "通过" if rs and passed == len(rs) else "失败"
        lines.append(f"| {mr_id} | {family} | {desc} | {len(rs)} | {passed} | {status} |")
    lines += [
        "",
        f"合计 **{result['total']}** 个检查点，违反 **{len(result['problems'])}** 个。",
        "",
        "## 与历史缺陷的对应",
        "",
        "- **MR-11** 对应 ADR 0024：`check_feasibility` 曾按全城最低价算成本下限，",
        "  忽略 `avoid`，导致排除了全部免费场地后 400 元预算仍被判可行、生成却 BUDGET_EXCEEDED。",
        "  MR-11 要求「排除全部免费场地后下限必须严格上升」，旧实现会违反，新实现通过。",
        "- **MR-01 / MR-14** 对应 `PlanRequest.normalized()` 的大小写归一化；若归一化漂移，两条立即报红。",
        "- **MR-04 / MR-15** 锁定「未知 id 是空操作」，防止将来把 `avoid` 的未知 id 当成硬错误。",
        "",
        "## 边界与不声称的事",
        "",
        "- 这些 MR 是**必要性质**，不是充分条件：全部通过不等于方案正确，只等于已知的",
        "  结构不变量没被破坏。逐点正确性仍由主集、盲测与校验器负责。",
        "- 端到端 MR 用 `MockProvider(mode=\"good\")`，测的是管线结构，不是真实模型输出。",
        "- 变换集是有限的：新增加语义保持变换时需补 MR，否则该维度仍是盲区。",
        "",
    ]
    if result["problems"]:
        lines += ["## 违反明细", ""]
        for r in result["problems"]:
            lines.append(f"- **{r.mr_id}** `{r.case}`：{r.detail or '关系不成立'}")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.write == args.check:
        parser.error("give exactly one of --write / --check")

    result = run_lab()
    for p in result["problems"]:
        print(f"  VIOLATED {p.mr_id} {p.case}: {p.detail or 'relation does not hold'}")

    report = render(result)
    if args.write:
        DEFAULT_REPORT.write_text(report, encoding="utf-8", newline="\n")
        print(f"wrote {DEFAULT_REPORT} ({len(report)} chars)")
        return 1 if result["problems"] else 0

    if not DEFAULT_REPORT.exists():
        print(f"  STALE {DEFAULT_REPORT.name} missing; run --write")
        return 1
    if DEFAULT_REPORT.read_text(encoding="utf-8") != report:
        print(f"  STALE {DEFAULT_REPORT.name} does not match; run --write")
        return 1
    print(f"metamorphic: {result['total']} checks, {len(result['problems'])} violations")
    return 1 if result["problems"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
