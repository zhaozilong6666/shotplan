"""Command line entry point. Works with a bare Python install."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from .agent import format_run as format_agent_run
from .agent import run_agent
from .agents import MockProvider, PlanProvider, build_provider
from .booking import booking_headroom, format_booking
from .config import configure_logging, get_settings
from .domain.constraints import RULES
from .domain.errors import ShotplanError
from .domain.models import PlanRequest
from .faults import fault_tolerance, format_faults
from .pipeline import run_plan
from .quote import format_recommendation, recommend
from .recovery import format_recovery, recovery_headroom
from .robustness import format_frontier, format_report, fragility, frontier
from .storage import RunStore
from .tracing import trace_to_markdown


def _print_infeasible(result: Any) -> None:
    feasibility = result.feasibility or {}
    print("\n需求不可满足：未生成方案（避免输出看似合理但无法执行的行程）")
    print("-" * 78)
    for reason in feasibility.get("reasons", []):
        print(f"  [{reason['code']}] {reason['message']}")
        print(f"    缺口：{reason['shortfall']}")
        print(f"    建议：{reason['suggestion']}")
    minimums = feasibility.get("minimums", {})
    print("-" * 78)
    print(f"  最低预算 {minimums.get('min_budget_cny')} 元 "
          f"（最简妆造 {minimums.get('min_styling_cny')} + "
          f"最低场地 {minimums.get('min_location_cny')} + "
          f"转场 {minimums.get('transfer_cost_cny')}）")
    print(f"  最短时长 {minimums.get('min_hours')} 小时  ｜  "
          f"支持城市：{', '.join(minimums.get('supported_cities', []))}")
    print()
    print(trace_to_markdown(result.trace))


def _print_plan(result: Any) -> None:
    if result.status == "infeasible":
        _print_infeasible(result)
        return
    plan, report = result.plan, result.validation
    print(f"\n方案 {plan.plan_id}  |  {plan.city}  {plan.date}  |  provider={plan.provider}")
    print("-" * 78)
    for slot in plan.slots:
        print(
            f"  {slot.start}-{slot.end}  {slot.activity:<7} {slot.label:<18} "
            f"{slot.location_id:<24} {slot.cost_cny:>5} 元"
        )
    print("-" * 78)
    print(f"  总花费 {plan.total_cost_cny} 元 / 预算 {result.request.budget_cny} 元")
    print(f"  得分 {report.score:.3f}  硬约束 {'通过' if report.hard_pass else '未通过'}")
    for key, value in report.scores.items():
        print(f"    {key:<14} {value:.3f}")
    if report.issues:
        print("  问题:")
        for issue in report.issues:
            print(f"    [{issue.severity}] {issue.code}: {issue.message}")
    if plan.alternatives:
        print("  备选:")
        for alt in plan.alternatives:
            print(f"    - ({alt.get('trigger')}) {alt.get('description')}")
    if result.explanations:
        print("  为什么这样排:")
        for entry in result.explanations:
            print(
                f"    {entry['start']}-{entry['end']}  {entry['label']} "
                f"({entry['location_id']})"
            )
            for reason in entry["reasons"]:
                print(f"      - {reason}")
    print()
    print(trace_to_markdown(result.trace))


def cmd_plan(args: argparse.Namespace) -> int:
    request = PlanRequest(
        city=args.city,
        date=args.date,
        hours=args.hours,
        budget_cny=args.budget,
        party_size=args.party,
        styles=args.style.split(",") if args.style else [],
        preferences=args.preference.split(",") if args.preference else [],
        avoid=args.avoid.split(",") if args.avoid else [],
    )
    settings = get_settings()
    provider: PlanProvider
    if args.mock_mode:
        provider = MockProvider(mode=args.mock_mode)
    else:
        if settings.provider != "mock":
            # A paid call must never be silent. `load_dotenv` resolves `.env`
            # next to the installed package, not in the current directory, so a
            # fresh clone can inherit a developer's provider without either file
            # mentioning the other. Running the quick-start in a clone once spent
            # a real call exactly this way.
            print(
                f"注意：provider={settings.provider}，这次会调用真实模型并产生费用。"
                "纯离线演示用 --mock-mode good，或设 SHOTPLAN_SKIP_DOTENV=1。",
                file=sys.stderr,
            )
        provider = build_provider(settings)
    store = RunStore(settings.db_path) if args.persist else None
    result = run_plan(request, provider=provider, store=store, settings=settings)
    if args.ir:
        _emit_plan_ir(result, args)
    elif args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    else:
        _print_plan(result)
    if args.out and not args.ir:
        Path(args.out).write_text(
            json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"\n已写入 {args.out}")
    if result.status == "infeasible":
        return 3
    return 0 if result.validation.hard_pass else 2


def _emit_plan_ir(result: Any, args: argparse.Namespace) -> None:
    """Print the plan as Plan IR instead of the plan itself.

    Read-only view: the plan has already been generated and validated exactly
    as it would be without `--ir`, so a caller can diff the IR against the
    normal output without the flag changing behaviour. An infeasible or failed
    run has no slots to translate, and an IR built from an empty plan would
    read as "a plan with nothing in it" rather than "no plan" -- so that case
    falls back to the ordinary report instead of emitting a misleading shell.
    """
    if result.status != "ok" or not result.plan.slots:
        print(
            f"--ir: 本次没有可翻译的方案（status={result.status}），以下为普通输出。",
            file=sys.stderr,
        )
        _print_plan(result)
        return
    from .ir.travel import to_ir

    ir = to_ir(result.plan, result.request)
    payload = json.dumps(ir.to_dict(), ensure_ascii=False, indent=2)
    if getattr(args, "out", None):
        from pathlib import Path

        Path(args.out).write_text(payload + "\n", encoding="utf-8", newline="\n")
        print(f"已写入 {args.out}")
        return
    print(payload)


def _request_from_args(args: argparse.Namespace) -> PlanRequest:
    return PlanRequest(
        city=args.city,
        date=args.date,
        hours=args.hours,
        budget_cny=args.budget,
        party_size=args.party,
        styles=args.style.split(",") if args.style else [],
        preferences=args.preference.split(",") if args.preference else [],
        avoid=args.avoid.split(",") if args.avoid else [],
    )


def _print_timeline(plan: Any) -> None:
    print(f"\n方案 {plan.plan_id}  |  {plan.city}  {plan.date}  |  provider={plan.provider}")
    print("-" * 88)
    for slot in plan.slots:
        print(
            f"  {slot.start}-{slot.end}  {slot.activity:<7} {slot.label:<18} "
            f"{slot.location_id:<24} {slot.cost_cny:>5} 元"
        )


def cmd_fragility(args: argparse.Namespace) -> int:
    """Report how much delay the plan absorbs before a hard rule breaks."""
    request = _request_from_args(args)
    settings = get_settings()
    provider: PlanProvider = (
        MockProvider(mode=args.mock_mode) if args.mock_mode else build_provider(settings)
    )
    result = run_plan(request, provider=provider, settings=settings)
    if result.status == "infeasible":
        _print_infeasible(result)
        return 3

    report = fragility(result.plan, result.request)
    faults = fault_tolerance(result.plan, result.request)
    recovery = recovery_headroom(result.plan, result.request)
    booking = booking_headroom(result.plan, result.request)
    if args.frontier:
        options = frontier(result.plan, result.request)
        if args.json:
            print(json.dumps([option.to_dict() for option in options], ensure_ascii=False, indent=2))
        else:
            _print_timeline(result.plan)
            print(format_frontier(options))
            print()
        return 0
    if args.json:
        print(
            json.dumps(
                {
                    "plan": result.plan.to_dict(),
                    "validation": result.validation.to_dict(),
                    "fragility": report.to_dict(),
                    "faults": faults.to_dict(),
                    "recovery": recovery.to_dict(),
                    "booking": booking.to_dict(),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        _print_timeline(result.plan)
        print(format_report(report))
        print(format_faults(faults))
        print(format_recovery(recovery))
        print(format_booking(booking))
        print()
    # Exit 4 means "the radius could not be reproduced by the validator". A
    # number that cannot produce a failing witness must not pass silently.
    return 0 if report.verified else 4


def cmd_agent(args: argparse.Namespace) -> int:
    """先决定做什么：问 / 协商 / 做 / 停。"""
    answers: dict[str, Any] = {}
    for item in args.answer or []:
        key, _, value = item.partition("=")
        key = key.strip()
        answers[key] = float(value) if key == "hours" else (
            int(value) if key in ("budget_cny", "party_size") else value.strip()
        )
    run = run_agent(args.text, answers=answers, provider=MockProvider(mode=args.mock_mode) if args.mock_mode else None)
    if args.json:
        print(json.dumps(run.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(format_agent_run(run))
    return 0 if run.outcome == "delivered" else 3


def cmd_quote(args: argparse.Namespace) -> int:
    """四条路摆一张表：不动 / 砍拍摄 / 多订留白，各自的价钱与交付率。"""
    request = _request_from_args(args)
    settings = get_settings()
    provider: PlanProvider = (
        MockProvider(mode=args.mock_mode) if args.mock_mode else build_provider(settings)
    )
    result = run_plan(request, provider=provider, settings=settings)
    if result.status == "infeasible":
        _print_infeasible(result)
        return 3

    options = recommend(result.plan, result.request, world=args.world)
    if args.json:
        print(json.dumps([o.to_dict() for o in options], ensure_ascii=False, indent=2))
    else:
        _print_timeline(result.plan)
        print(format_recommendation(options, args.world))
        print()
    return 0


def cmd_rules(_args: argparse.Namespace) -> int:
    print(f"{'CODE':<20} {'SEVERITY':<9} RULE / WHY")
    print("-" * 100)
    for rule in RULES:
        print(f"{rule['code']:<20} {rule['severity']:<9} {rule['rule']}")
        print(f"{'':<30} └─ {rule['why']}")
    return 0


def cmd_config(_args: argparse.Namespace) -> int:
    print(json.dumps(get_settings().masked(), ensure_ascii=False, indent=2))
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    store = RunStore(get_settings().db_path)
    if args.prune is not None:
        removed = store.prune(args.prune)
        print(f"已删除 {removed} 条旧运行记录，保留最近 {args.prune} 条")
    if args.prune_days:
        removed = store.prune_older_than(args.prune_days)
        print(f"已删除 {removed} 条超过 {args.prune_days} 天的运行记录")
    rows = store.recent(args.limit)
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    try:
        from evals.run_eval import main as eval_main
    except ImportError:
        print(
            "eval 需要源码仓库（evals/ 不随 wheel 发布）："
            "请在项目根目录运行 python -m evals.run_eval",
            file=sys.stderr,
        )
        return 1

    return eval_main(
        ["--write-report"] if args.write_report else []
    )


def cmd_stats(args: argparse.Namespace) -> int:
    from .observability import build_dashboard

    store = RunStore(get_settings().db_path)
    print(json.dumps(build_dashboard(store, args.limit), ensure_ascii=False, indent=2))
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    from .export import plan_to_ics, plan_to_markdown

    settings = get_settings()
    store = RunStore(settings.db_path)
    payload = store.get(args.run_id)
    if payload is None:
        print(f"run not found: {args.run_id}", file=sys.stderr)
        return 1
    try:
        text = plan_to_ics(payload) if args.format == "ics" else plan_to_markdown(payload)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {args.out}")
    else:
        sys.stdout.write(text)
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    try:
        import uvicorn
    except ImportError:
        print("serve 需要可选依赖：python -m pip install -e '.[api]'", file=sys.stderr)
        return 1
    if getattr(args, "persist_mode", None):
        # Export before uvicorn imports the app (also covers --reload, whose
        # worker subprocess inherits this environment).
        os.environ["SHOTPLAN_PERSIST_MODE"] = args.persist_mode
    cfg = get_settings()
    print(f"persist_mode={cfg.persist_mode}；async 模式下「运行统计」页可看写入积压")
    uvicorn.run("shotplan.api:app", host=args.host, port=args.port, reload=args.reload)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shotplan",
        description="可评测、带硬约束校验的旅拍方案 Agent",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("plan", help="生成一份方案")
    p.add_argument("--city", default="xian")
    p.add_argument("--date", default="2026-10-04")
    p.add_argument("--hours", type=float, default=6.0)
    p.add_argument("--budget", type=int, default=1500)
    p.add_argument("--party", type=int, default=1)
    p.add_argument("--style", default="tang", help="逗号分隔，如 tang,song")
    p.add_argument("--preference", default="")
    p.add_argument("--avoid", default="")
    p.add_argument("--mock-mode", choices=["good", "naive"], help="强制使用离线 mock")
    p.add_argument("--json", action="store_true", help="输出完整 JSON")
    p.add_argument(
        "--ir",
        action="store_true",
        help="输出 Plan IR（只读视图；方案本身照常生成与校验）",
    )
    p.add_argument("--out", help="把结果写入文件")
    p.add_argument("--persist", action="store_true", help="写入 SQLite 运行历史")
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("rules", help="列出全部硬/软约束")
    p.set_defaults(func=cmd_rules)

    p = sub.add_parser("fragility", help="鲁棒半径：这份方案还能扛多久延误/多少预算缩水")
    p.add_argument("--city", default="xian")
    p.add_argument("--date", default="2026-10-04")
    p.add_argument("--hours", type=float, default=6.0)
    p.add_argument("--budget", type=int, default=1500)
    p.add_argument("--party", type=int, default=1)
    p.add_argument("--style", default="tang", help="逗号分隔，如 tang,song")
    p.add_argument("--preference", default="")
    p.add_argument("--avoid", default="")
    p.add_argument("--mock-mode", choices=["good", "naive"], help="强制使用离线 mock")
    p.add_argument("--json", action="store_true", help="输出完整 JSON")
    p.add_argument(
        "--frontier", action="store_true",
        help="输出代价曲线：多一分钟抗延误要牺牲多少拍摄时长与分数",
    )
    p.set_defaults(func=cmd_fragility)

    p = sub.add_parser("agent", help="先决定做什么：问 / 协商 / 做 / 停")
    p.add_argument("--text", required=True, help="客户原话")
    p.add_argument("--answer", action="append", default=[],
                   help="回答上一轮追问，形如 hours=6；可重复")
    p.add_argument("--mock-mode", choices=["good", "naive"], help="强制使用离线 mock")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_agent)

    p = sub.add_parser("quote", help="怎么办：不动 / 砍拍摄 / 多订留白，价钱与交付率")
    p.add_argument("--city", default="xian")
    p.add_argument("--date", default="2026-10-04")
    p.add_argument("--hours", type=float, default=6.0)
    p.add_argument("--budget", type=int, default=1500)
    p.add_argument("--party", type=int, default=1)
    p.add_argument("--style", default="tang")
    p.add_argument("--preference", default="")
    p.add_argument("--avoid", default="")
    p.add_argument("--mock-mode", choices=["good", "naive"], help="强制使用离线 mock")
    p.add_argument(
        "--world", choices=["default", "mild", "severe", "stormy"], default="default",
        help="世界假设：默认 / 温和 / 严苛 / 坏天（延误高度相关）",
    )
    p.add_argument("--json", action="store_true", help="输出完整 JSON")
    p.set_defaults(func=cmd_quote)

    p = sub.add_parser("config", help="显示当前配置（隐藏密钥）")
    p.set_defaults(func=cmd_config)

    p = sub.add_parser("history", help="查看最近运行记录")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument(
        "--prune", type=int, default=None,
        help="先只保留最近 N 条运行记录（SQLite 体积治理）",
    )
    p.add_argument(
        "--prune-days", type=int, default=None,
        help="先删除超过 N 天的运行记录（也可用 SHOTPLAN_RETENTION_DAYS 在启动时自动执行）",
    )
    p.set_defaults(func=cmd_history)

    p = sub.add_parser("eval", help="运行评测集")
    p.add_argument("--write-report", action="store_true")
    p.set_defaults(func=cmd_eval)

    p = sub.add_parser("stats", help="按 provider / prompt 版本聚合运行质量")
    p.add_argument("--limit", type=int, default=200)
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("export", help="把已存方案导出为 Markdown / ICS")
    p.add_argument("--run-id", required=True)
    p.add_argument("--format", choices=["md", "ics"], default="md")
    p.add_argument("--out", help="输出文件；不填则写到 stdout")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("serve", help="启动 Web / API")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--reload", action="store_true")
    p.add_argument(
        "--persist-mode", choices=["off", "sync", "async", "batch"],
        help="运行历史写入策略；async 时「运行统计」页可视化写入积压",
    )
    p.set_defaults(func=cmd_serve)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        configure_logging(get_settings())
        return args.func(args)
    except ShotplanError as exc:
        print(f"shotplan error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, KeyError) as exc:
        print(f"invalid input: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
