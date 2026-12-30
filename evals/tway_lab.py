"""组合强度 3：三因子交互会不会破坏预检-生成契约？

pairwise_lab 只覆盖任意两个因子（Kuhn 的「多数缺陷由 ≤2 因子交互触发」）。
2026-12-21 它抓到 `kaifeng / song / 6h / 400` 并修掉了生成端的价格缺陷，
但「≤2」只是经验下界：三个因子同时顶到边界（两小时 × 低预算 × 排除免费点）
仍可能让预检说可行、生成却交不出。

2026-12-24 用 t=3 覆盖同样六因子（city × style × hours × budget × avoid ×
must_include）的 941 个三元组需求，确定性贪心压到 130 个 case，抓到 3 处
两小时 brief：

- `kaifeng/song/2h/400/avoid_free`：预检下界 379，生成 780（兜底进 380 元影棚）
- `chengdu/weijin/2h/800/avoid_free`：预检 350，生成 1130
- `luoyang/song/2h/800`：预检 350，生成 1100

根因四处：风格挑选没为「最便宜可用场地」预留预算、`_choose_points` 为空后
兜底会硬塞买不起的外景、`fits()` 用固定 60 分钟而不是短预约的实际拍摄块、
室内棚兜底不计影棚费。修复后 t=1/2/3 全部 0 不一致。

本实验室把这条不变量做成可回归门禁：确定性 t=3 覆盖（seed=42），逐个比对
`check_feasibility().feasible` 与 `run_plan().validation.hard_pass`，不一致
即退出码 1。用 `max_repairs=0` 保持与发现条件一致、更严格。

2026-12-30 把 12-28 新增的妆造档位补成第七个因子（tier ∈ {standard, 妆造升级}）：
三元组需求从 941 涨到 1355，贪心压到 138 个 case。它当场抓到 4 处升级档不一致
——全部是两小时 × 800 元 × 升级——预检判可行、生成却 BUDGET_EXCEEDED：
`luoyang/weijin/2h/800/avoid_free`、`xian/ming/2h/800/avoid_free`、
`nanjing/tang/2h/800`、`kaifeng/song/2h/800/avoid_free`。穷举七因子 2880 例
另有 12 例带必去地点的升级 brief（hangzhou 2h）预检放行后生成端交出「结束早于
开始」的拍摄块。根因三条，都在档位与预算/时间的交界处：

- 完整妆造块占满预约后没有时间转场，拍摄只能留在妆造影棚，影棚费（380–420 元）
  从来不在预算下界里；
- 生成端把影棚费记在摄影费之后：摄影费按空场地算满 300，总价再被影棚费顶超；
- 预检的必去地点时间账仍按压缩档 60 分钟与「一个地点零转场」估算，升级档下
  实际要走 影棚→必去地点 的转场。

2026-12-30 晚些时候补第八个因子：截止偏好（`14:00前结束`）。预检从不读
`preferences` 里的截止时间，而生成端从 min(日落, 截止) 倒排、最早 09:00 开始：
预约 6 小时却要 14:00 前结束（窗口只有 5 小时）时，预检可行、生成端交出负时长块
（PIPELINE_ERROR）。修复后 `check_feasibility()` 报 `TIME_BELOW_DEADLINE`。

2026-12-30 把第八因子扩成三值：`上午收工` 也进来了。`wants_morning_finish`
此前只影响两处——光线对齐器不把方案推进傍晚、校验器不报 LIGHT_MISUSE——
却没有任何代码要求方案真的在中午前结束：4 小时 × 上午收工交回 14:26–18:26。
现在中午 12:00 是这类 brief 的隐式截止，预检、生成端倒排与硬规则
END_AFTER_DEADLINE 共用 `finish_by_minutes()`；6 小时 × 上午收工被拒（还差 6 分钟）。

2026-12-30 再把最短预约 1.5 小时加进 hours 因子。1.5 小时 = 90 分钟，
压缩妆造 60 + 最短拍摄 30 已经用满，20 分钟转场放不下——只能留在妆造影棚拍，
影棚费（380–420 元）必须进预算地板；必去地点则连从影棚过去的时间都得算。
修好之前宽扫描 2520 例里 195 例预检可行但生成 BUDGET_EXCEEDED（预算 400/800），
1.5h × must_include 还会交出 17:52–17:42 的负时长块（PIPELINE_ERROR）。

不调模型，MockProvider，结果可复现。

用法：
    python -m evals.tway_lab --write
    python -m evals.tway_lab --check
"""

from __future__ import annotations

import argparse
import itertools
import random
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
from shotplan.pipeline import run_plan  # noqa: E402

DEFAULT_REPORT = REPO_ROOT / "docs" / "tway-lab-2026-12-24.md"
SEED = 42
STRENGTH = 3


def _factors(kb: Any) -> list[list[Any]]:
    return [
        list(kb.city_ids()),
        ["tang", "song", "ming", "weijin", "republic"],
        [1.5, 2, 4, 6],
        [400, 800, 1500],
        [None, "avoid_free"],
        [None, "must_paid"],
        [None, PREMIUM_STYLING],
        [None, "14:00前结束", "上午收工"],
    ]


def _t_way_requirements(
    factors: list[list[Any]], strength: int
) -> set[tuple[tuple[int, Any], ...]]:
    """每个需求 = strength 个 (因子下标, 取值) 对。"""
    reqs: set[tuple[tuple[int, Any], ...]] = set()
    for idx in itertools.combinations(range(len(factors)), strength):
        for values in itertools.product(*(factors[i] for i in idx)):
            reqs.add(tuple(zip(idx, values, strict=True)))
    return reqs


def _covers(combo: tuple[Any, ...], req: tuple[tuple[int, Any], ...]) -> bool:
    return all(combo[i] == value for i, value in req)


def _t_way_cases(
    factors: list[list[Any]], strength: int
) -> tuple[list[tuple[Any, ...]], int]:
    """确定性贪心覆盖每个 t 元组需求（seed=42，与 pairwise_lab 同策略）。"""
    reqs = _t_way_requirements(factors, strength)
    rng = random.Random(SEED)
    chosen: list[tuple[Any, ...]] = []
    remaining = set(reqs)
    while remaining:
        best: tuple[Any, ...] | None = None
        best_cov: set[tuple[tuple[int, Any], ...]] | None = None
        for _ in range(1500):
            combo = tuple(rng.choice(f) for f in factors)
            cov = {r for r in remaining if _covers(combo, r)}
            if best_cov is None or len(cov) > len(best_cov):
                best, best_cov = combo, cov
        if not best_cov or best is None:
            break
        chosen.append(best)
        remaining -= best_cov
    return chosen, len(reqs)


def _request(kb: Any, combo: tuple[Any, ...]) -> PlanRequest:
    city = combo[0]
    locs = kb.locations(city) if city in kb.city_ids() else []
    free = [item["id"] for item in locs if int(item["cost_cny"]) == 0]
    paid = [item["id"] for item in locs if int(item["cost_cny"]) > 0]
    avoid = [free[0]] if combo[4] == "avoid_free" and free else []
    must = [paid[0]] if combo[5] == "must_paid" and paid else []
    return PlanRequest(
        city=city,
        date="2026-10-04",
        hours=combo[2],
        budget_cny=combo[3],
        styles=[combo[1]],
        avoid=avoid,
        must_include=must,
        preferences=[value for value in (combo[6], combo[7]) if value],
    )


def run_lab(strength: int = STRENGTH) -> dict[str, Any]:
    kb = get_tools()
    provider = MockProvider(mode="good")
    factors = _factors(kb)
    chosen, requirements = _t_way_cases(factors, strength)
    rows: list[dict[str, Any]] = []

    for combo in chosen:
        request = _request(kb, combo)
        preflight = check_feasibility(request, kb).feasible
        result = run_plan(request, provider=provider, max_repairs=0)
        generated = (
            result.status == "ok"
            and result.validation.hard_pass
            and bool(result.plan.slots)
        )
        rows.append({
            "city": combo[0],
            "style": combo[1],
            "hours": combo[2],
            "budget": combo[3],
            "avoid": combo[4] or "—",
            "must": combo[5] or "—",
            "tier": combo[6] or "standard",
            "deadline": combo[7] or "—",
            "preflight": preflight,
            "generated": generated,
            "consistent": preflight == generated,
            "codes": [issue.code for issue in result.validation.issues],
            "cost": result.plan.total_cost_cny if result.plan else None,
        })

    mismatches = [row for row in rows if not row["consistent"]]
    return {
        "rows": rows,
        "requirements": requirements,
        "strength": strength,
        "total": len(rows),
        "seed": SEED,
        "mismatches": mismatches,
    }


def render(result: dict[str, Any]) -> str:
    lines: list[str] = [
        "# 组合强度 3 一致性（2026-12-24；2026-12-30 加入档位、截止、晨间收工与 1.5 小时地板）",
        "",
        "> 由 `evals/tway_lab.py` 生成，不要手改；请求因子或规划器变了重跑 `--write`。",
        "",
        "## 结论",
        "",
        "- 因子：city × style × hours × budget × avoid × must_include × tier × deadline（含 1.5 小时与 上午收工）",
        f"- 强度：t={result['strength']}（三个因子同时取值的每种组合）",
        f"- 三元组需求数：**{result['requirements']}**",
        f"- 覆盖 case 数：**{result['total']}**（seed={result['seed']}，确定性贪心）",
        f"- 预检与生成不一致：**{len(result['mismatches'])}**",
        "- 修复器档位：`max_repairs=0`（与发现条件一致，最严格）",
        "",
    ]
    if result["mismatches"]:
        lines += [
            "### 预检与生成不一致",
            "",
            "| 城市 | 风格 | 时长 | 预算 | avoid | must | 档位 | 截止 | 预检 | 生成 | 成本 | 失败码 |",
            "| --- | --- | ---: | ---: | --- | --- | --- | --- | --- | --- | ---: | --- |",
        ]
        for row in result["mismatches"]:
            lines.append(
                f"| {row['city']} | {row['style']} | {row['hours']} | {row['budget']} | "
                f"{row['avoid']} | {row['must']} | {row['tier']} | {row['deadline']} | "
                f"{'可行' if row['preflight'] else '不可行'} | "
                f"{'成功' if row['generated'] else '失败'} | "
                f"{row['cost']} | {', '.join(row['codes']) or '—'} |"
            )
        lines.append("")
    else:
        lines += [
            "全部 case 的预检判定与生成结果一致：三因子交互不破坏 `verified` 契约。",
            "",
        ]

    lines += [
        "## 全量明细",
        "",
        "| 城市 | 风格 | 时长 | 预算 | avoid | must | 档位 | 截止 | 预检 | 生成 | 一致 | 成本 |",
        "| --- | --- | ---: | ---: | --- | --- | --- | --- | --- | --- | --- | ---: |",
    ]
    for row in result["rows"]:
        lines.append(
            f"| {row['city']} | {row['style']} | {row['hours']} | {row['budget']} | "
            f"{row['avoid']} | {row['must']} | {row['tier']} | {row['deadline']} | "
            f"{'可行' if row['preflight'] else '不可行'} | "
            f"{'成功' if row['generated'] else '失败'} | "
            f"{'✓' if row['consistent'] else '✗'} | {row['cost']} |"
        )
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="重写报告")
    group.add_argument("--check", action="store_true", help="校验报告与实现一致")
    args = parser.parse_args(argv)

    result = run_lab()
    report = render(result)

    if result["mismatches"]:
        print(
            f"三因子交互下预检与生成不一致 {len(result['mismatches'])} 处：",
            file=sys.stderr,
        )
        for row in result["mismatches"]:
            print(
                f"  {row['city']}/{row['style']}/{row['hours']}h/{row['budget']}: "
                f"preflight={row['preflight']} generated={row['generated']} "
                f"cost={row['cost']} codes={row['codes']}",
                file=sys.stderr,
            )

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

    if result["mismatches"]:
        return 1

    print(
        f"preflight/generation agree on all {result['total']} t={result['strength']} case(s) "
        f"({result['requirements']} triple requirements covered)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
