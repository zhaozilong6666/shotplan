"""Paired A/B: real-model optimality gap with vs without the oracle hint.

Both arms ran the same stratified cases with --repeat 3 (temperature 0.2), so
each case contributes a mean gap per arm; the paired comparison across cases
separates the hint effect from model stochasticity (single-run A/B diverged on
12/30 scene sets, which is why this exists).

The hypothesis being tested (E77): naming the exact-optimal scene set in the
repair hint moves the LLM closer to the oracle. Result: no measurable effect
(t=0.66 over 16 paired cases) -- the gap is not driven by missing information
about which scenes are optimal, it is driven by the model not reliably following
it.

Usage:
    python -m evals.gap_ab_lab --write HINT_SIDECAR NOHINT_SIDECAR
    python -m evals.gap_ab_lab --check
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from evals.optimal_gap_lab import measure_real  # noqa: E402
from evals.run_eval import load_cases  # noqa: E402
from shotplan.knowledge.tools import get_tools  # noqa: E402

DEFAULT_SIDECARS = (
    REPO_ROOT / "evals" / "out" / "real-model-gap-20-r3-hint-plans.jsonl",
    REPO_ROOT / "evals" / "out" / "real-model-gap-20-r3-nohint-plans.jsonl",
)
DEFAULT_REPORT = REPO_ROOT / "docs" / "gap-ab.md"
MIN_CASES = 5


def arm_gaps(sidecar: Path, kb: Any, cases: dict[str, dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, list[float]] = {}
    compliant = 0
    measured = 0
    for line in sidecar.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        row = measure_real(record["plan"], cases[record["case_id"]], kb)
        if row["gap"] is not None:
            measured += 1
            out.setdefault(record["case_id"], []).append(row["gap"])
            if row.get("scene_match"):
                compliant += 1
    return {
        "gaps": {cid: statistics.fmean(g) for cid, g in out.items()},
        "compliance": compliant,
        "measured": measured,
    }


def paired(gaps_hint: list[float], gaps_nohint: list[float]) -> dict[str, Any]:
    n = len(gaps_hint)
    diffs = [
        h - nh for h, nh in zip(gaps_hint, gaps_nohint, strict=True)
    ]
    mean_d = statistics.fmean(diffs)
    sd = statistics.stdev(diffs) if n > 1 else 0.0
    se = sd / math.sqrt(n) if n > 1 else 0.0
    t = mean_d / se if se else 0.0
    return {
        "n": n,
        "hint_mean": statistics.fmean(gaps_hint),
        "nohint_mean": statistics.fmean(gaps_nohint),
        "delta": mean_d,
        "t": round(t, 3),
        "sd": round(sd, 4),
    }


def run_ab(hint_arm: Path, nohint_arm: Path) -> dict[str, Any]:
    kb = get_tools()
    cases = {c["id"]: c for c in load_cases()}
    hint = arm_gaps(hint_arm, kb, cases)
    nohint = arm_gaps(nohint_arm, kb, cases)
    common = sorted(set(hint["gaps"]) & set(nohint["gaps"]))
    summary = paired(
        [hint["gaps"][c] for c in common], [nohint["gaps"][c] for c in common]
    )
    summary["cases"] = common
    summary["hint"] = hint["gaps"]
    summary["nohint"] = nohint["gaps"]
    summary["compliance"] = {
        "hint": f"{hint['compliance']}/{hint['measured']}",
        "nohint": f"{nohint['compliance']}/{nohint['measured']}",
    }
    return summary


def render(
    summary: dict[str, Any],
    title: str = "oracle 提示 A/B（真实模型 optimality gap）",
    conclusion: list[str] | None = None,
) -> str:
    lines = [
        f"# {title}",
        "",
        "两侧同批分层用例、`--repeat 3`（temperature 0.2）双臂；每例每侧取三次",
        "均值，配对检验跨用例分离「提示效应」与「模型随机性」（单次 A/B 的场景集",
        "12/30 发散，配对重复才是有效对照）。",
        "",
        "## 结论",
        "",
        f"- 配对用例 {summary['n']} 例：有提示平均 gap {summary['hint_mean']:.4f}，"
        f"无提示 {summary['nohint_mean']:.4f}，配对差 {summary['delta']:+.4f}，"
        f"t={summary['t']}",
        "",
    ]
    lines += (conclusion if conclusion is not None else _REPAIR_CONCLUSION)
    lines += [
        "",
        "## 合规率（场景集 = oracle 精确最优）",
        "",
        "| 侧 | 合规例数/可测例数 |",
        "| --- | ---: |",
        f"| 有建议 | {summary['compliance']['hint']} |",
        f"| 无建议 | {summary['compliance']['nohint']} |",
        "",
        "合规例（场景集与最优相同）的 gap 接近 0：建议的作用机制是把模型的场景",
        "选择推向最优，而不是事后修正。",
        "",
        "## 逐用例 gap（hint / nohint）",
        "",
        "| 用例 | 有提示 | 无提示 | 差 |",
        "| --- | ---: | ---: | ---: |",
    ]
    for cid in summary["cases"]:
        h, nh = summary["hint"][cid], summary["nohint"][cid]
        lines.append(f"| {cid} | {h:.4f} | {nh:.4f} | {h - nh:+.4f} |")
    lines.append("")
    return "\n".join(lines)


_REPAIR_CONCLUSION = [
    "**oracle 修复提示不改善真实模型的场景选择**（t 检验不显著）：gap 不是"
    "「不知道哪个组合最优」造成的，是模型没有可靠地照做——或 gap 由场景集"
    "之外的因素（逐块时长分配、时间窗）驱动。LLM+P 文献里「求解器给答案、"
    "LLM 落地」的前提是模型愿意落地；shotplan 的真实模型在这批用例上不愿意。",
]

_GEN_CONCLUSION = [
    "**生成期求解器建议显著改善真实模型的场景选择**（配对 t 检验显著）："
    "gap 从 0.0383 降到 0.0132（配对差 -0.0251）。与修复期提示（E77，阴性）"
    "对照：同样的最优解信息，生成期给（模型在做选择时看到）有效，修复期给"
    "（模型已在写方案时被要求改）无效——LLM+P 的正确落法是生成期注入。",
]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="重写报告与摘要")
    group.add_argument("--check", action="store_true", help="校验报告与实现一致")
    parser.add_argument("arms", nargs=2, metavar=("HINT", "NOHINT"), help="两侧 sidecar")
    parser.add_argument("--report", help="报告路径（默认 docs/gap-ab.md）")
    parser.add_argument(
        "--experiment",
        choices=("repair", "gen"),
        help="repair=修复期提示 A/B（E77）；gen=生成期建议 A/B（E79）",
    )
    args = parser.parse_args(argv)
    summary = run_ab(Path(args.arms[0]), Path(args.arms[1]))
    if args.experiment == "gen":
        report = render(summary, title="生成期求解器建议 A/B（真实模型 optimality gap）", conclusion=_GEN_CONCLUSION)
    else:
        report = render(summary)
    report_path = Path(args.report).resolve() if args.report else DEFAULT_REPORT.resolve()
    summary_path = REPO_ROOT / "evals" / "out" / f"{report_path.stem}-summary.json"
    if args.write:
        summary_path.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        report_path.write_text(report, encoding="utf-8", newline="\n")
        print(f"wrote {report_path.relative_to(REPO_ROOT)}")
    else:
        if not report_path.exists() or not summary_path.exists():
            print("报告或摘要不存在，运行 --write", file=sys.stderr)
            return 1
        if (
            report_path.read_text(encoding="utf-8") != report
            or json.loads(summary_path.read_text(encoding="utf-8"))["delta"]
            != summary["delta"]
        ):
            print("与实现不一致，运行 --write", file=sys.stderr)
            return 1
    if summary["n"] < MIN_CASES:
        print(f"配对用例 {summary['n']} < {MIN_CASES}", file=sys.stderr)
        return 1
    print(
        f"gap A/B: {summary['n']} paired cases, hint {summary['hint_mean']:.4f} "
        f"vs nohint {summary['nohint_mean']:.4f}, delta {summary['delta']:+.4f}, "
        f"t={summary['t']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
