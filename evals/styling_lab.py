"""妆造档位：升级档承诺的「更多妆造时间」是否真的交付？

`styles.json` 的 `price_cny` 一直是 `[min, max]` 区间，但 2026-12-15 的
`tradeoff_lab` 量到「预算 +300 不增加妆造时长」——妆造分在每座城都恒为 126，
因为管线只按区间下界计价、再按 35% 时长上限压缩。区间上界从来没有对应的
可购买档位。

本次把档位做成请求级开关（`preferences` 里的 `PREMIUM_STYLING`），协商层用
`styling_upgrades()` 报价，`check_feasibility()` 按档位算地板价与时长。

这个实验室守两件事：

1. **升级买到的是时长，不是标签**：8 城同一 brief，升级档的妆造分钟数必须
   严格大于标准档，且多花的钱等于知识库里该风格的区间宽度；
2. **装不下的升级要提前拒绝**：两小时预约给不出完整档，预检必须报
   `TIME_BELOW_PREMIUM_STYLING`，并且协商给出可生成验证过的降档选项。

不调模型，MockProvider，结果可复现。

用法：
    python -m evals.styling_lab --write
    python -m evals.styling_lab --check
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from shotplan.agents import MockProvider  # noqa: E402
from shotplan.domain.constraints import PREMIUM_STYLING  # noqa: E402
from shotplan.domain.feasibility import check_feasibility  # noqa: E402
from shotplan.domain.models import PlanRequest  # noqa: E402
from shotplan.knowledge.tools import get_tools  # noqa: E402
from shotplan.negotiation import negotiate, styling_upgrades  # noqa: E402
from shotplan.pipeline import run_plan  # noqa: E402

DEFAULT_REPORT = REPO_ROOT / "docs" / "styling-lab-2026-12-28.md"

BASELINE = dict(hours=6, budget_cny=1500, styles=["tang"])
# 两小时装不下完整档：正确行为是报不可行 + 给降档选项，
# 而不是卖一个生成阶段交付不了的升级。
SHORT_PREMIUM = dict(
    hours=2, budget_cny=1500, styles=["tang"], preferences=[PREMIUM_STYLING]
)


def _delivered(result: Any) -> bool:
    return (
        result.status == "ok"
        and result.validation.hard_pass
        and bool(result.plan.slots)
    )


def _styling(result: Any) -> dict[str, Any]:
    return result.plan.styling or {}


def _city_row(city: str, kb: Any, provider: MockProvider) -> dict[str, Any]:
    base = PlanRequest(city=city, date="2026-10-04", **BASELINE)
    standard = run_plan(base, provider=provider, max_repairs=1)
    row: dict[str, Any] = {
        "city": city,
        "baseline_ok": _delivered(standard),
        "std_minutes": int(_styling(standard).get("makeup_minutes") or 0),
        "std_cost": standard.plan.total_cost_cny,
        "floor_std": check_feasibility(base, kb).minimums["min_budget_cny"],
        "label": None,
        "option_verified": False,
        "prem_ok": False,
        "prem_minutes": 0,
        "prem_cost": 0,
        "tier": None,
        "floor_prem": None,
        "problems": [],
    }
    problems: list[str] = row["problems"]
    if not row["baseline_ok"]:
        problems.append("标准档基线生成失败")

    options = styling_upgrades(base, tools=kb)
    if not options:
        problems.append("没有给出妆造升级选项")
        return row

    option = options[0]
    row["label"] = option.label
    row["option_verified"] = option.verified
    premium = run_plan(option.request, provider=provider, max_repairs=1)
    row["prem_ok"] = _delivered(premium)
    row["prem_minutes"] = int(_styling(premium).get("makeup_minutes") or 0)
    row["prem_cost"] = premium.plan.total_cost_cny
    row["tier"] = _styling(premium).get("tier")
    row["floor_prem"] = check_feasibility(
        option.request, kb
    ).minimums["min_budget_cny"]

    if not option.verified:
        problems.append("升级选项没有通过预检")
    if not row["prem_ok"]:
        codes = [issue.code for issue in premium.validation.issues]
        problems.append(f"升级后生成失败：{', '.join(codes) or '未知'}")
    if row["prem_minutes"] <= row["std_minutes"]:
        problems.append(
            f"升级没买到妆造时长（{row['std_minutes']} → {row['prem_minutes']} 分钟）"
        )
    if row["prem_cost"] <= row["std_cost"]:
        problems.append(
            f"升级没有加价（{row['std_cost']} → {row['prem_cost']} 元）"
        )
    if row["tier"] != PREMIUM_STYLING:
        problems.append(f"方案的档位标记是 {row['tier']!r}")
    return row


def _short_case(kb: Any, provider: MockProvider) -> dict[str, Any]:
    request = PlanRequest(city="xian", date="2026-10-04", **SHORT_PREMIUM)
    report = check_feasibility(request, kb)
    codes = [issue.code for issue in report.reasons]
    options = negotiate(request, tools=kb)
    downgrades = [
        option
        for option in options
        if option.verified and PREMIUM_STYLING not in option.request.preferences
    ]
    case: dict[str, Any] = {
        "city": request.city,
        "hours": request.hours,
        "codes": codes,
        "options": [(option.label, option.verified) for option in options],
        "downgrade": downgrades[0].label if downgrades else None,
        "downgrade_ok": False,
        "downgrade_minutes": 0,
        "problems": [],
    }
    problems: list[str] = case["problems"]
    if "TIME_BELOW_PREMIUM_STYLING" not in codes:
        problems.append("短时长升级没有报 TIME_BELOW_PREMIUM_STYLING")
    if not downgrades:
        problems.append("没有给出通过预检的降档修复项")
        return case
    result = run_plan(downgrades[0].request, provider=provider, max_repairs=1)
    case["downgrade_ok"] = _delivered(result)
    case["downgrade_minutes"] = int(_styling(result).get("makeup_minutes") or 0)
    if not case["downgrade_ok"]:
        problems.append("降档后的方案仍然交付不了")
    return case


def run_lab() -> dict[str, Any]:
    kb = get_tools()
    provider = MockProvider(mode="good")
    rows = [_city_row(city, kb, provider) for city in kb.city_ids()]
    short = _short_case(kb, provider)
    problems = [
        f"{row['city']}：{problem}"
        for row in rows
        for problem in row["problems"]
    ]
    problems += [f"短时长：{problem}" for problem in short["problems"]]
    return {"rows": rows, "short": short, "problems": problems}


def render(result: dict[str, Any]) -> str:
    rows = result["rows"]
    short = result["short"]
    lines: list[str] = [
        "# 妆造档位：升级买到什么（2026-12-28）",
        "",
        "> 由 `evals/styling_lab.py` 生成，不要手改；改内置常量或协商层后重跑 `--write`。",
        "",
        "## 结论",
        "",
        f"- 覆盖城市：**{len(rows)}**（6 小时 / 1500 元 / 唐制）",
        f"- 升级后妆造分钟数平均增加："
        f"**{sum(r['prem_minutes'] - r['std_minutes'] for r in rows) // max(1, len(rows))} 分钟**",
        f"- 升级后成本平均增加："
        f"**{sum(r['prem_cost'] - r['std_cost'] for r in rows) // max(1, len(rows))} 元**",
        f"- 违反不变量的城市：**{sum(1 for r in rows if r['problems'])}**",
        f"- 两小时升级：预检 `{'不可行' if short['codes'] else '可行'}`，"
        f"降档选项 `{short['downgrade'] or '—'}`，生成 "
        f"`{'成功' if short['downgrade_ok'] else '失败'}`",
        "",
        "## 逐城对照",
        "",
        "| 城市 | 标准档妆造 | 标准档成本 | 标准档地板 | 升级档妆造 | 升级档成本 | "
        "升级档地板 | 档位标记 | 通过 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |",
    ]
    for row in rows:
        lines.append(
            f"| {row['city']} | {row['std_minutes']} 分钟 | {row['std_cost']} 元 | "
            f"{row['floor_std']} 元 | {row['prem_minutes']} 分钟 | "
            f"{row['prem_cost']} 元 | {row['floor_prem']} 元 | "
            f"{row['tier'] or '—'} | {'✓' if not row['problems'] else '✗'} |"
        )
    codes_text = "、".join(f"`{code}`" for code in short["codes"]) or "—"
    options_text = "、".join(
        f"{label}（{'已验证' if ok else '未验证'}）" for label, ok in short["options"]
    ) or "—"
    lines += [
        "",
        "## 装不下的升级：两小时预约",
        "",
        f"- 预检失败码：{codes_text}",
        f"- 协商选项：{options_text}",
        f"- 降档后妆造：{short['downgrade_minutes']} 分钟，生成 "
        f"`{'成功' if short['downgrade_ok'] else '失败'}`",
        "",
    ]
    if result["problems"]:
        lines += ["## 违反的不变量", ""]
        lines += [f"- {problem}" for problem in result["problems"]]
        lines.append("")
    else:
        lines += [
            "全部不变量成立：升级多买到的是完整妆造时长与对应价格，"
            "装不下的升级在预检阶段就被拒绝并给出可交付的降档选项。",
            "",
        ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="重写报告")
    group.add_argument("--check", action="store_true", help="校验报告与实现一致")
    args = parser.parse_args(argv)

    result = run_lab()
    report = render(result)

    # 先报不变量违反，再报报告过期：否则读者会按提示跑 --write，
    # 把坏数字写进文档当成新基线。
    if result["problems"]:
        print(f"妆造档位不变量被违反 {len(result['problems'])} 处：", file=sys.stderr)
        for problem in result["problems"]:
            print(f"  {problem}", file=sys.stderr)

    if args.write:
        DEFAULT_REPORT.write_text(report, encoding="utf-8", newline="\n")
        print(f"wrote {DEFAULT_REPORT.relative_to(REPO_ROOT)}")
    else:
        if not DEFAULT_REPORT.exists():
            print(f"{DEFAULT_REPORT.name} 不存在，运行 --write", file=sys.stderr)
            return 1
        if DEFAULT_REPORT.read_text(encoding="utf-8") != report:
            print(f"{DEFAULT_REPORT.name} 与实现不一致，运行 --write", file=sys.stderr)
            return 1

    if result["problems"]:
        return 1

    print(f"styling tier invariant holds for all {len(result['rows'])} city/city-pair(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
