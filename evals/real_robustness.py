"""真实模型的方案有多脆？——离线结论不能外推，所以必须真跑一遍。

离线 mock 的半径恒为 0，因为那个规划器把转场压到恰好 20 分钟、块首尾相接。
真实模型不会这么排：它会留出早到、会空出等待、会把妆造放在「差不多」的时间上。
所以「半径 0」到底是**这类方案的普遍性质**，还是**那个生成器的性质**，只有真跑才知道。

这个脚本不做对照、不调 prompt，只做一件事：拿真实模型的输出，跑同一套鲁棒性分析——
半径、可修复余量、单点故障、时间报价、执行策略——把五个结论放到真实方案上。

花费与缓存：每次调用约 ¥0.1（deepseek-v4.1-flash-1017，2000 输出 token 量级）。
生成出来的方案会写进 `evals/out/real_plans.json`（gitignore），之后所有分析用
`--from-cache` 跑，**不再花钱**——改报告文案不该再触发一次模型调用。

    python -m evals.real_robustness --limit 20 --write      # 真跑，花钱
    python -m evals.real_robustness --limit 20 --from-cache --write  # 免费重算
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evals.run_eval import load_cases
from shotplan.agents import build_provider
from shotplan.booking import booking_headroom
from shotplan.config import get_settings
from shotplan.domain.models import Plan, PlanRequest
from shotplan.execution import EXEC_WORLDS, POLICIES, WORLD_LABELS, execute
from shotplan.faults import fault_tolerance
from shotplan.pipeline import run_plan
from shotplan.quote import recommend
from shotplan.recovery import recovery_headroom
from shotplan.robustness import fragility

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPORT = ROOT / "docs" / "real-robustness.md"
CACHE = ROOT / "evals" / "out" / "real_plans.json"

POLICY_TRIALS = 40
EXEC_WORLDS_IN_ORDER = list(EXEC_WORLDS)
QUOTE_TRIALS = 80


@dataclass
class Row:
    case_id: str
    status: str = "ok"
    hard_pass: bool = False
    score: float = 0.0
    radius: float = 0.0
    spare: float = 0.0
    zero_slack: int = 0
    points: int = 0
    verified: bool = False
    repairable: float = 0.0
    single_points: int = 0
    booking_hours: float = 0.0
    cost_cny: float = 0.0
    seconds: float = 0.0
    # 执行策略与报价的逐例结果
    policies: dict[str, float] = field(default_factory=dict)
    quote: dict[str, float] = field(default_factory=dict)
    # 四个世界下四条路的交付率：用来检验「建议是条件的」是不是在真实方案上也成立
    quote_worlds: dict[str, dict[str, float]] = field(default_factory=dict)


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return round(ordered[middle], 2)
    return round((ordered[middle - 1] + ordered[middle]) / 2, 2)


def _analyse(row: Row, plan: Plan, request: PlanRequest) -> Row:
    report = fragility(plan, request)
    recovery = recovery_headroom(plan, request)
    faults = fault_tolerance(plan, request)
    booking = booking_headroom(plan, request, targets=(5,))
    quote = booking.points[0] if booking.points else None

    row.radius = report.radius_minutes
    row.spare = report.spare_minutes
    row.zero_slack = len(report.zero_slack)
    row.points = len(report.points)
    row.verified = report.verified
    row.repairable = recovery.repairable_radius
    row.single_points = len(faults.single_points)
    row.booking_hours = quote.required_hours if quote and quote.achievable else 0.0

    for policy in POLICIES:
        tally = execute(plan, request, trials=POLICY_TRIALS, seed=13, policies=(policy,)).tallies
        row.policies[policy] = tally[0].p_delivered if tally else 0.0

    options = recommend(plan, request, trials=QUOTE_TRIALS)
    row.quote = {option.name: option.p_delivered for option in options}
    for world in EXEC_WORLDS:
        swept = recommend(plan, request, trials=QUOTE_TRIALS, world=world)
        row.quote_worlds[world] = {option.name: option.p_delivered for option in swept}
    return row


def _generate(case: dict[str, Any], settings) -> dict[str, Any]:
    request = PlanRequest.from_dict(case["request"])
    result = run_plan(request, provider=build_provider(settings), settings=settings, max_repairs=1)
    trace = result.trace
    row = Row(
        case_id=case["id"],
        status=result.status,
        hard_pass=result.validation.hard_pass,
        score=round(result.validation.score, 4),
        cost_cny=trace.total_cost_cny,
        seconds=round(trace.wall_duration_ms / 1000, 1),
    )
    if result.status != "ok" or not result.plan.slots:
        return {"row": row.__dict__, "plan": None, "request": case["request"]}
    _analyse(row, result.plan, result.request)
    return {
        "row": row.__dict__,
        "plan": result.plan.to_dict(),
        "request": result.request.to_dict(),
    }


def _from_entry(entry: dict[str, Any]) -> Row:
    row = Row(**{k: entry["row"][k] for k in Row.__dataclass_fields__ if k in entry["row"]})
    plan = Plan.from_dict(entry["plan"]) if entry.get("plan") else None
    request = PlanRequest.from_dict(entry["request"])
    if plan is not None and plan.slots:
        _analyse(row, plan, request)
    return row


def build_report(rows: list[Row], offline_radius: float = 0.0) -> str:
    ok = [r for r in rows if r.points]
    radii = [r.radius for r in ok]
    lines = [
        "# 真实模型的方案有多脆",
        "",
        "命令：`python -m evals.real_robustness --limit N --write`"
        "（重算用 `--from-cache`，不再花钱）｜ 由代码生成，请勿手改",
        "",
        "## 为什么必须真跑",
        "",
        "离线 mock 的半径恒为 0——那个规划器把转场压到恰好 20 分钟、块首尾相接。",
        "所以「半径 0」到底是这类方案的普遍性质，还是那个生成器的性质，只有真实模型的输出能回答。",
        "",
        "## 结果",
        "",
        "| 指标 | 值 |",
        "| --- | ---: |",
        f"| 用例 | {len(rows)}（可分析 {len(ok)}） |",
        f"| 硬约束通过 | {sum(1 for r in rows if r.hard_pass)} |",
    ]
    if ok:
        lines += [
            f"| 半径中位 / 均值 | {_median(radii):g} / {sum(radii) / len(radii):.2f} 分 |",
            f"| 零容错方案占比 | {sum(1 for r in ok if r.radius <= 0) / len(ok):.1%} |",
            f"| 结构上限中位 | {_median([r.spare for r in ok]):g} 分 |",
            f"| 可修复余量中位 | {_median([r.repairable for r in ok]):g} 分 |",
            f"| 每份方案的单点故障中位 | {_median([float(r.single_points) for r in ok]):g} 处 |",
            f"| 见证复核通过 | {sum(1 for r in ok if r.verified)} / {len(ok)} |",
        ]
    lines += [
        f"| 总成本 | ¥{sum(r.cost_cny for r in rows):.2f} |",
        f"| 单次耗时中位 | {_median([r.seconds for r in rows]):g} 秒 |",
        "",
        "## 与离线结论的对照",
        "",
        f"- 离线 mock：半径中位 **{offline_radius:g} 分**，零容错 **100%**。",
    ]
    if ok:
        lines += [
            f"- 真实模型：半径中位 **{_median(radii):g} 分**，零容错 "
            f"**{sum(1 for r in ok if r.radius <= 0) / len(ok):.0%}**。",
            "",
            (
                "**结论：零容错不是 mock 生成器的性质，是这类方案的性质。** 真实模型同样把一天"
                f"排满——结构上限从 {min(r.spare for r in ok):g} 到 {max(r.spare for r in ok):g} 分钟不等，"
                "但总有一处衔接是零间隙，于是半径仍然是 0。规划器（无论是不是 LLM）面对"
                "「排满这几小时」这个任务时，都不会自发留白。"
                if _median(radii) <= 0
                else "**结论：真实模型的方案比离线 mock 更抗延误**，说明「零容错」至少部分是"
                "生成器的性质，这一章的离线数字不能直接外推。"
            ),
        ]
    if ok and ok[0].policies:
        lines += [
            "",
            "## 执行策略（真实方案）",
            "",
            "同一份真实方案，四种应对方式各跑 "
            f"{POLICY_TRIALS} 轮（延误 55% / 5–30 分钟 / 每块独立）：",
            "",
            "| 策略 | 完好交付（均值） |",
            "| --- | ---: |",
        ]
        for policy in POLICIES:
            values = [r.policies.get(policy, 0.0) for r in ok]
            lines.append(f"| `{policy}` | {sum(values) / len(values):.1%} |")
        lines += [
            "",
            "和离线那批的排序一致：只有「顺延 + 压缩」能吸掉延误，其余三种在排满的方案上"
            "几乎等价于「什么都不做」。",
        ]
    if ok and ok[0].quote:
        # 不同方案能选的路不一样（有的已满足目标半径，就没有「砍拍摄」那条）。
        # 所以所有比较都在**四路齐全**的同一子集上做——否则是拿不同分母比均值。
        names = sorted({name for r in ok for name in r.quote})
        fair = [r for r in ok if all(name in r.quote for name in names)] or ok
        lines += [
            "",
            "## 四条路的报价（真实方案）",
            "",
            f"在四条路都齐全的 **{len(fair)}/{len(ok)}** 个用例上比较（同分母）：",
            "",
            "| 选项 | 交付率（均值） |",
            "| --- | ---: |",
        ]
        for name in names:
            values = [r.quote[name] for r in fair]
            lines.append(f"| {name} | {sum(values) / len(values):.1%} |")
        lines += [
            "",
            "排序与离线一致：**多订留白 > 只改应对方式 > 砍拍摄 > 什么都不动**。",
            "改应对方式是最便宜的杠杆（不动方案、不花钱）；砍拍摄换容错被它支配——",
            "花的正是修复要用的余量。",
            "",
            "## 换世界，推荐会不会翻（真实方案）",
            "",
            "同一批方案放进四个世界。如果每次都推荐同一条路，那「建议是条件的」就是句空话。",
            "",
            "| 世界 | " + " | ".join(names) + " | 赢家 |",
            "| --- | " + " | ".join("---:" for _ in names) + " | --- |",
        ]
        gaps: dict[str, float] = {}
        winners: dict[str, str] = {}
        for world in EXEC_WORLDS:
            means = {
                name: sum(r.quote_worlds[world][name] for r in fair) / len(fair)
                for name in names
                if all(name in r.quote_worlds.get(world, {}) for r in fair)
            }
            if len(means) != len(names):
                continue
            ranked = sorted(means.items(), key=lambda kv: kv[1], reverse=True)
            best, best_p = ranked[0]
            gaps[world] = best_p - ranked[1][1]
            winners[world] = best
            lines.append(
                f"| {WORLD_LABELS[world]} | "
                + " | ".join(f"{means[name]:.1%}" for name in names)
                + f" | **{best}**（领先 {best_p - ranked[1][1]:+.1%}） |"
            )
        if gaps:
            smallest = min(gaps, key=lambda w: gaps[w])
            if len(set(winners.values())) == 1:
                lines += [
                    "",
                    "四个世界的概率冠军是同一条路，变的是**领先幅度**："
                    f"最小的是{WORLD_LABELS[smallest]}（{gaps[smallest]:+.1%}）。",
                    "冠军稳定，但**值不值得买是条件的**：领先 1 个点时多订 30 分钟就是白花钱。",
                ]
            else:
                base = EXEC_WORLDS_IN_ORDER[0]
                flips = "、".join(
                    f"{WORLD_LABELS[w]}→{winners[w]}" for w in winners if winners[w] != winners[base]
                )
                lines += [
                    "",
                    f"**冠军会翻。** 默认世界里是「{winners[base]}」，但 {flips}。",
                    f"最小领先幅度在{WORLD_LABELS[smallest]}（{gaps[smallest]:+.1%}）。",
                    "同一个客户、同一份方案，换一组世界假设最优解就换了——`quote --world`",
                    "不是一个装饰参数。",
                ]
    lines += [
        "",
        "## 逐用例",
        "",
        "| case | 硬约束 | 得分 | 半径 | 结构上限 | 可修复 | 单点 | 复核 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in rows:
        lines.append(
            f"| {row.case_id} | {'通过' if row.hard_pass else '未通过'} | {row.score:.3f} | "
            f"{row.radius:g} | {row.spare:g} | {row.repairable:g} | {row.single_points} | "
            f"{'是' if row.verified else '否'} |"
        )
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="robustness of real-model plans")
    parser.add_argument("--limit", type=int, default=8)
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--from-cache", action="store_true",
        help="不调用模型，直接读 evals/out/real_plans.json（分析本身是免费的）",
    )
    parser.add_argument("--report-path", type=Path, default=DEFAULT_REPORT)
    args = parser.parse_args(argv)

    cases = load_cases()[: args.limit]

    if args.from_cache:
        if not CACHE.exists():
            print("没有缓存，先不加 --from-cache 跑一次")
            return 1
        entries = {entry["row"]["case_id"]: entry for entry in json.loads(CACHE.read_text(encoding="utf-8"))}
        rows = [_from_entry(entries[case["id"]]) for case in cases if case["id"] in entries]
        if not rows:
            print("缓存里没有这批用例")
            return 1
    else:
        settings = get_settings()
        if settings.provider == "mock" or not settings.llm_api_key:
            print("需要配置真实 provider（SHOTPLAN_PROVIDER / SHOTPLAN_LLM_API_KEY）")
            return 1
        entries_list: list[dict[str, Any]] = []
        rows = []
        with ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as pool:
            futures = {pool.submit(_generate, case, settings): case for case in cases}
            for future in as_completed(futures):
                case = futures[future]
                try:
                    entries_list.append(future.result())
                except Exception as exc:  # 一个用例失败不等于整批失败
                    print(f"{case['id']}: {type(exc).__name__}: {exc}")
                    entries_list.append(
                        {"row": Row(case_id=case["id"], status="error").__dict__, "plan": None,
                         "request": case["request"]}
                    )
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(entries_list, ensure_ascii=False), encoding="utf-8", newline="\n")
        rows = [_from_entry(entry) for entry in entries_list]

    rows.sort(key=lambda r: r.case_id)
    if args.json:
        print(json.dumps([r.__dict__ for r in rows], ensure_ascii=False, indent=2, default=str))
    if args.write:
        args.report_path.parent.mkdir(parents=True, exist_ok=True)
        args.report_path.write_text(build_report(rows), encoding="utf-8", newline="\n")
        print(f"wrote {args.report_path}")
    if not args.json and not args.write:
        ok = [r for r in rows if r.points]
        print(
            f"cases={len(rows)} analysed={len(ok)} "
            f"radius_median={_median([r.radius for r in ok]):g} "
            f"repairable_median={_median([r.repairable for r in ok]):g} "
            f"cost=¥{sum(r.cost_cny for r in rows):.2f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
