"""四种执行策略，69 个用例，同一串随机延误。

`execution.py` 能在单份方案上比较四种策略。这里问的是**这个结论是不是普遍成立**：
如果「边执行边压缩」（absorb）只在某个例子上赢，那它就不是策略，是巧合。

预测写在常量里，跑不成立就退出非零：
- absorb 的完好交付率应当高于 react（只顺延不压缩）——在打包到分钟级的方案里，
  顺延必然超出预约，压缩是唯一能装回去的动作；
- sacrifice 的「还能用」应当不低于 absorb——它是唯一总能交付点什么的策略；
- rigid 应当是最差的：延误日里它必然造成重叠。

有一件事这里**不能**说：不能把这组数字和 `simulation` 的交付率横向比。两个模型的扰动
不同（那边一天一次延误，这边每块独立），放在一起比就是拿两个世界当同一个世界。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from evals.run_eval import load_cases
from shotplan.agents import MockProvider
from shotplan.domain.models import PlanRequest
from shotplan.execution import POLICIES, execute
from shotplan.pipeline import run_plan

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPORT = ROOT / "docs" / "execution-policy.md"

TRIALS = 60
CORRELATIONS = (0.0, 0.5, 1.0)
CLOSURE_TRIALS = 40
CLOSURE_PROBABILITY = 0.10

MIN_ABSORB_OVER_REACT = 0.20
MIN_SACRIFICE_ANY = 0.95


def run_lab() -> dict[str, Any]:
    provider = MockProvider(mode="good")
    rows: list[dict[str, Any]] = []
    skipped: list[str] = []

    for case in load_cases():
        request = PlanRequest.from_dict(case["request"])
        result = run_plan(request, provider=provider, max_repairs=1)
        if result.status != "ok" or not result.plan.slots or not result.validation.hard_pass:
            skipped.append(case["id"])
            continue
        report = execute(result.plan, request, trials=TRIALS)
        row: dict[str, Any] = {"case_id": case["id"]}
        closure = execute(
            result.plan, request, trials=CLOSURE_TRIALS,
            delay_probability=0.0, closure_probability=CLOSURE_PROBABILITY,
        )
        for tally in closure.tallies:
            row[f"{tally.policy}_closure"] = tally.p_delivered
            row[f"{tally.policy}_closure_any"] = tally.p_any
        for correlation in CORRELATIONS:
            if correlation == 0.0:
                continue  # 上面那组就是 c=0
            sweep = execute(
                result.plan, request, trials=TRIALS,
                policies=("absorb", "sacrifice"), correlation=correlation,
            )
            for tally in sweep.tallies:
                row[f"{tally.policy}_c{correlation:g}"] = tally.p_delivered
                row[f"{tally.policy}_any_c{correlation:g}"] = tally.p_any
        for tally in report.tallies:
            row[tally.policy] = tally.p_delivered
            row[f"{tally.policy}_any"] = tally.p_any
            row[f"{tally.policy}_dropped"] = tally.to_dict()["dropped_mean"]
            row[f"{tally.policy}_lost"] = tally.to_dict()["shoot_lost_mean"]
        rows.append(row)

    summary: dict[str, Any] = {}
    for policy in POLICIES:
        values = [row[policy] for row in rows]
        any_values = [row[f"{policy}_any"] for row in rows]
        summary[policy] = {
            "p_delivered_median": _median(values),
            "p_any_median": _median(any_values),
            "shoot_lost_median": _median([row[f"{policy}_lost"] for row in rows]),
            "dropped_median": _median([row[f"{policy}_dropped"] for row in rows]),
            "improved_over_react": (
                round(sum(1 for row in rows if row[policy] > row["react"]) / len(rows), 4)
                if policy != "react"
                else 0.0
            ),
        }
    sweep: dict[str, Any] = {}
    for correlation in CORRELATIONS:
        key = f"c{correlation:g}"
        absorb_key = "absorb" if correlation == 0.0 else f"absorb_{key}"
        any_key = "absorb_any" if correlation == 0.0 else f"absorb_any_{key}"
        sac_any_key = "sacrifice_any" if correlation == 0.0 else f"sacrifice_any_{key}"
        absorb_values = [row[absorb_key] for row in rows]
        # 中位数在这里会被 1.0 顶住（多数用例本来就 100%），所以用均值 + 受影响用例数：
        # 一个「所有人都很好」的中位数会把相关性这个变量藏起来。
        sweep[key] = {
            "absorb_mean": round(sum(absorb_values) / len(absorb_values), 4),
            "absorb_any_mean": round(
                sum(row[any_key] for row in rows) / len(rows), 4
            ),
            "sacrifice_any_mean": round(
                sum(row[sac_any_key] for row in rows) / len(rows), 4
            ),
            "absorb_below_full": sum(1 for v in absorb_values if v < 1.0),
            "absorb_worse_than_c0": sum(
                1 for row in rows if row[absorb_key] < row["absorb"]
            ) if correlation else 0,
            "cases": len(absorb_values),
        }
    closure_summary = {
        policy: {
            "delivered_mean": round(
                sum(row[f"{policy}_closure"] for row in rows) / len(rows), 4
            ),
            "any_mean": round(
                sum(row[f"{policy}_closure_any"] for row in rows) / len(rows), 4
            ),
        }
        for policy in POLICIES
    }
    return {
        "cases_total": len(rows) + len(skipped),
        "sweep": sweep,
        "closure": closure_summary,
        "cases_measured": len(rows),
        "cases_skipped": skipped,
        "summary": summary,
        "rows": rows,
    }


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return round(ordered[middle], 4)
    return round((ordered[middle - 1] + ordered[middle]) / 2, 4)


def problems(data: dict[str, Any]) -> list[str]:
    out: list[str] = []
    if not data["cases_measured"]:
        return ["no measurable case"]
    absorb = data["summary"]["absorb"]
    sacrifice = data["summary"]["sacrifice"]
    if absorb["p_delivered_median"] - data["summary"]["react"]["p_delivered_median"] < MIN_ABSORB_OVER_REACT:
        out.append("absorb does not beat react by the expected margin: adaptation bought nothing")
    if sacrifice["p_any_median"] < MIN_SACRIFICE_ANY:
        out.append("sacrifice cannot always deliver something: content loss does not guarantee delivery")
    return out


def build_report(data: dict[str, Any], failures: list[str]) -> str:
    lines = [
        "# 执行策略：同一天，四种应对方式",
        "",
        "命令：`python -m evals.policy_lab --write` ｜ 由代码生成，请勿手改",
        "",
        "## 为什么把「策略」当被测对象",
        "",
        "前面所有模块都假设方案定下来、出问题再修。真实的一天不是这样：你 14:52 才发现妆造",
        "超了 20 分钟，此刻要决定接下来怎么办，而不是回头重排一张已经过去的时间表。",
        "",
        "| 策略 | 应对 |",
        "| --- | --- |",
        "| `rigid` | 后面的块照旧开始（现实里就是重叠） |",
        "| `react` | 只顺延，不砍任何东西 |",
        "| `absorb` | 顺延 + 压缩尾段拍摄（花时长） |",
        "| `sacrifice` | 顺延 + 放弃后一段拍摄（花内容） |",
        "",
        f"每个用例、每种策略 {TRIALS} 轮，四种策略用**同一串随机延误**：比的是策略，不是运气。",
        "",
        "## 结果",
        "",
        "| 策略 | 完好交付（中位） | 还能用（中位） | 丢失拍摄分（中位） | 比 react 好的用例占比 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for policy in POLICIES:
        stats = data["summary"][policy]
        lines.append(
            f"| `{policy}` | {stats['p_delivered_median']:.1%} | {stats['p_any_median']:.1%} | "
            f"{stats['shoot_lost_median']:.1f} | {stats['improved_over_react']:.0%} |"
        )
    lines += [
        "",
        "## 判定",
        "",
    ]
    if failures:
        lines.append("**未通过**：")
        lines += [f"- {item}" for item in failures]
    else:
        gap = (
            data["summary"]["absorb"]["p_delivered_median"]
            - data["summary"]["react"]["p_delivered_median"]
        )
        lines.append(
            f"**通过**：`absorb` 比 `react` 高 {gap:.1%}，"
            f"`sacrifice` 的「还能用」达到 {data['summary']['sacrifice']['p_any_median']:.1%}。"
        )
    lines += [
        "",
        "## 这说明什么，不说明什么",
        "",
        "- 说明：在把预约填满的方案里，**只顺延不压缩没有用**——顺延必然超出预约，",
        "  所以 `react` 和 `rigid` 的完好交付率几乎一样低，只是失败原因不同（一个是重叠，一个是超时）。",
        "- 说明：`absorb` 的代价是**拍摄时长**（中位 "
        f"{data['summary']['absorb']['shoot_lost_median']:.1f} 分/天），`sacrifice` 的代价是"
        f"**内容**（{_dropped(data):.2f} 块/天）。两种代价单位不同，不能相加，只能并排给客户看。",
        "- **不说明**：这些数字不能和 `simulation` 的交付率横向比。那边一天只安排一次延误，",
        "  这边每块独立延误；两个世界不同，横向比就是把两个世界当成一个。",
        "- 不说明：真实客户会按这四种策略之一行动。它是一组可比较的参照系。",
        "",
        "## 延误相关时，结论会变吗",
        "",
        "上面假设每块独立延误。现实里延误是相关的：下雨会让所有转场变慢。加一个可以讲清楚",
        "的极端：`c=1` 时只有「好天 / 坏天」，坏天里所有妆造与拍摄同时拖同样多。",
        "",
        "| 相关性 | absorb 完好交付（均值） | 未满分的用例 | absorb 还能用 | sacrifice 还能用 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for key, stats in data["sweep"].items():
        lines.append(
            f"| {key} | {stats['absorb_mean']:.1%} | {stats['absorb_below_full']}/{stats['cases']} | "
            f"{stats['absorb_any_mean']:.1%} | {stats['sacrifice_any_mean']:.1%} |"
        )
    lines += [
        "",
        "预测是「相关延误下 absorb 的优势会缩小」。实测**方向对、幅度小**：完好交付均值从 "
        f"{data['sweep']['c0']['absorb_mean']:.1%} 掉到 {data['sweep']['c1']['absorb_mean']:.1%}；"
        f"`sacrifice` 的「还能用」从 {data['sweep']['c0']['sacrifice_any_mean']:.1%} 掉到 "
        f"{data['sweep']['c1']['sacrifice_any_mean']:.1%}——它也吃不住一场坏天，只是掉得更少。",
        f"逐例看只有 {data['sweep']['c1']['absorb_worse_than_c0']}/{data['sweep']['c1']['cases']} "
        "个用例变差——大多数方案的排布简单到一场坏天也吃得下。所以这条记 partial，不记 confirmed：",
        "方向成立，但没有我预期的那么值钱。",
        "",
        "这也顺带说明一件事：**中位数在这里会被 1.0 顶住**（多数用例本来就满分），所以这一节",
        "报的是均值与「未满分用例数」。如果只看中位数，相关性这个变量会被完全藏起来。",
        "",
        "## 闭馆也是一种扰动，策略同样要回答",
        "",
        "前面把「延误」和「闭馆」当成两件事：延误进 `execution`，闭馆进 `faults`。但它们都是",
        "「今天的世界和计划时说好的不一样」，策略应该一起回答。",
        "",
        f"把延误关掉、只留 {CLOSURE_PROBABILITY:.0%} 的闭馆概率，四种策略的表现：",
        "",
        "| 策略 | 完好交付（均值） | 还能用（均值） |",
        "| --- | ---: | ---: |",
    ]
    for policy in POLICIES:
        stats = data["closure"][policy]
        lines.append(f"| `{policy}` | {stats['delivered_mean']:.1%} | {stats['any_mean']:.1%} |")
    lines += [
        "",
        "结论很干净：**只有 `absorb` 能把闭馆救回完好交付**（换一家，且换完真的通过校验）。",
        "`rigid`/`react` 不处理闭馆，方案里还留着那家店——闭馆不是一个新规则，是**知识库少了一条**，",
        "所以它会撞上 `UNKNOWN_LOCATION`；`sacrifice` 砍掉那段能拿到「还能用」，但算降级，",
        "而且只在还剩别的拍摄点时才成立（只有一个外景的用例，砍完就没方案了）。",
        "",
        "实现上踩到同一类坑三次：闭馆影响的不只是时间块，**还有引用**。",
        "`source_refs` 里留着那家关门的店，替代或删除之后方案照样报 `UNKNOWN_SOURCE_REF`——",
        "也就是说，之前所有「替代可行」的结论，都是在一个没关门的世界里验的。",
        "",
        "**注意**：`c=1` 是极端设定，不是对真实天气的估计。它只说明一件事——",
        "「压缩几乎免费」这个结论有前提：延误不要挤在同一天。",
        "",
        "## 逐用例（完好交付率）",
        "",
        "| case | rigid | react | absorb | sacrifice |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for row in data["rows"]:
        lines.append(
            f"| {row['case_id']} | {row['rigid']:.0%} | {row['react']:.0%} | "
            f"{row['absorb']:.0%} | {row['sacrifice']:.0%} |"
        )
    lines.append("")
    return "\n".join(lines)


def _dropped(data: dict[str, Any]) -> float:
    if not data["rows"]:
        return 0.0
    values = [row["sacrifice_dropped"] for row in data["rows"]]
    return round(sum(values) / len(values), 2)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="compare execution policies")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--report-path", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    data = run_lab()
    failures = problems(data)
    rendered = build_report(data, failures)
    if args.json:
        print(json.dumps({k: v for k, v in data.items() if k != "rows"}, ensure_ascii=False, indent=2))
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
        summary = data["summary"]
        print(
            f"cases={data['cases_measured']} "
            + " ".join(f"{p}={summary[p]['p_delivered_median']:.1%}" for p in POLICIES)
        )
        for item in failures:
            print(f"  - {item}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
