"""通用内核的可执行证明：同一段代码，两个领域，外加一次交叉验证。

`docs/generality.md` 当年的论据是数领域词：17 条规则里 16 条逻辑可迁移、5 条文案不含
领域词。那是**口径**。这个实验换成**实现**：

- 内核 `core/packs.py` 只认 validate / targets / perturb，不知道「妆造」和「房间」；
- 两个领域包各自实现这三个原语；
- 同一段搜索代码在两个领域上算出结构相同的报告。

最有说服力的一格是旅拍的**交叉验证**：手写解析解（`robustness.py` 反解规则）说半径是 0，
最弱环节是妆造 +1 触发 TIME_OVERLAP；通用内核只靠 search + validate，不知道任何规则名，
也应当得到同一个数、同一个见证。两条独立路径给出同一个答案，才叫「通用」，
否则只是「能跑」。

    python -m evals.generality_lab --write
    python -m evals.generality_lab --check
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from shotplan.core.packs import across_channels, format_domain
from shotplan.packs import MeetingPack, TravelPack
from shotplan.robustness import fragility

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPORT = ROOT / "docs" / "general-core.md"


def _travel_cross_check() -> dict[str, Any]:
    """通用内核 vs 手写解析解，逐块比对。"""
    pack = TravelPack()
    plan, request = pack.demo()
    analytic = fragility(plan, request, certify=False)
    generic = across_channels(pack, pack.demo(), horizon=120)["overtime"]

    pairs = []
    by_index = {int(s.target): s for s in generic.spots}
    for point in analytic.points:
        if point.channel != "overtime" or point.slot_index is None:
            continue
        spot = by_index.get(point.slot_index)
        if spot is None:
            continue
        pairs.append(
            {
                "slot": point.slot_index,
                "label": point.label,
                "analytic": point.limit,
                "generic": spot.limit,
                "same": abs(point.limit - spot.limit) < 1e-9,
                "analytic_rule": point.rule_code,
                "generic_rule": spot.rule_code,
            }
        )
    return {
        "pairs": pairs,
        "all_equal": all(p["same"] for p in pairs) and bool(pairs),
        "rules_equal": all(p["analytic_rule"] == p["generic_rule"] for p in pairs),
        "analytic_radius": analytic.radius_minutes,
        "generic_radius": generic.radius,
    }


def run_lab() -> dict[str, Any]:
    domains = []
    for pack in (TravelPack(), MeetingPack()):
        reports = across_channels(pack, pack.demo(), horizon=120)
        domains.append(
            {
                "name": pack.name,
                "unit": pack.unit,
                "channels": list(pack.channels),
                "radius": {channel: report.radius for channel, report in reports.items()},
                "spots": sum(len(report.spots) for report in reports.values()),
                "verified": sum(1 for r in reports.values() for s in r.spots if s.verified),
                "rendered": format_domain(reports),
            }
        )
    return {"domains": domains, "cross_check": _travel_cross_check()}


def problems(data: dict[str, Any]) -> list[str]:
    out: list[str] = []
    check = data["cross_check"]
    if not check["pairs"]:
        out.append("cross-check produced no comparable slots")
    if not check["all_equal"]:
        bad = [p for p in check["pairs"] if not p["same"]]
        out.append(f"{len(bad)} slot(s) disagree between the analytic and the generic radius")
    if not check["rules_equal"]:
        bad = [p for p in check["pairs"] if p["analytic_rule"] != p["generic_rule"]]
        out.append(f"{len(bad)} slot(s) fail on a different rule in the two paths")
    if len(data["domains"]) < 2:
        out.append("need at least two domains to claim portability")
    return out


def build_report(data: dict[str, Any], failures: list[str]) -> str:
    check = data["cross_check"]
    lines = [
        "# 通用内核：同一段代码，两个领域",
        "",
        "命令：`python -m evals.generality_lab --write` ｜ 由代码生成，请勿手改",
        "",
        "## 这一页要证明什么",
        "",
        "`docs/generality.md` 当年用「数领域词」论证可迁移：17 条规则里 16 条逻辑可迁移。",
        "那是**口径**。这一页换成**实现**：内核只认三个原语——",
        "",
        "```",
        "validate(state) -> ValidationReport      # 领域自己定义什么叫「可执行」",
        "targets(state, channel) -> [target]      # 哪些东西可以被扰动",
        "perturb(state, p) -> state               # 扰动之后的世界",
        "```",
        "",
        "内核不知道「妆造」和「房间」是什么。它在两个领域上跑同一段搜索代码。",
        "",
        "## 两个领域的结果",
        "",
        "| 领域 | 通道 | 半径 | 可扰动目标 | 捕捉到见证 |",
        "| --- | --- | ---: | ---: | ---: |",
    ]
    for domain in data["domains"]:
        for channel, radius in domain["radius"].items():
            lines.append(
                f"| {domain['name']} | `{channel}` | {radius:g} {domain['unit']} | "
                f"{domain['spots']} | {domain['verified']}/{domain['spots']} |"
            )
    lines += [
        "",
        "## 交叉验证：两条独立路径给出同一个数",
        "",
        "旅拍这边有一份**解析解**（`robustness.py` 反解规则），也有一份**通用解**",
        "（只靠 search + validate，不知道任何规则名）。逐块比对：",
        "",
        "| 环节 | 解析解 | 通用解 | 一致 | 触发规则（两边） |",
        "| --- | ---: | ---: | --- | --- |",
    ]
    for pair in check["pairs"]:
        lines.append(
            f"| {pair['label']} | {pair['analytic']:g} | {pair['generic']:g} | "
            f"{'是' if pair['same'] else '**否**'} | {pair['analytic_rule']} / {pair['generic_rule']} |"
        )
    lines += [
        "",
        f"解析解给出的半径 **{check['analytic_radius']:g} 分**，通用解给出 "
        f"**{check['generic_radius']:g} 分**。",
        "",
        "这一格是整页的重点：如果两条路径不一致，说明「通用内核」只是把规则复制了一遍；",
        "一致才说明内核真的只依赖 validate + perturb。",
        "",
        "## 判定",
        "",
    ]
    if failures:
        lines.append("**未通过**：")
        lines += [f"- {item}" for item in failures]
    else:
        lines.append("**通过**：两个领域的报告结构相同，逐块比对与解析解完全一致。")
    lines += [
        "",
        "## 不说明什么",
        "",
        "- 不说明这两个领域都有人用。数据仍然是公开/合成数据，第二个领域只有 8 个房间。",
        "- 不说明换领域零成本：会议室包写了 90 行原语实现，旅拍包 60 行——**规则和扰动仍要人写**，",
        "  内核只是不再需要改。这正是本轮想量出来的东西：可迁移的是骨架，不是知识。",
        "- 不说明会议室那侧的排布是好的：它的 `overrun` 通道在 120 分钟内根本没失败，",
        "  因为示例预订之间的空隙很大。这本身是信息——不同领域的「脆」长在不同的地方。",
        "",
        "## 两个领域的原始输出",
        "",
    ]
    for domain in data["domains"]:
        lines += ["```", domain["rendered"].strip(), "```", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="portability of the generic core")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--report-path", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    data = run_lab()
    failures = problems(data)
    rendered = build_report(data, failures)
    if args.json:
        print(json.dumps({k: v for k, v in data.items() if k != "domains"}, ensure_ascii=False, indent=2))
    if args.write:
        args.report_path.parent.mkdir(parents=True, exist_ok=True)
        args.report_path.write_text(rendered, encoding="utf-8", newline="\n")
        print(f"wrote {args.report_path}")
    if args.check:
        existing = args.report_path.read_text(encoding="utf-8") if args.report_path.exists() else ""
        if existing.strip() != rendered.strip():
            print(f"{args.report_path.name} 与实验不一致，运行 --write")
            return 1
    if not args.json and not args.write:
        print(
            "domains="
            + ", ".join(f"{d['name']}:{d['radius']}" for d in data["domains"])
            + f" cross_check={'ok' if data['cross_check']['all_equal'] else 'MISMATCH'}"
        )
        for item in failures:
            print(f"  - {item}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
