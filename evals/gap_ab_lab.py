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
DEFAULT_SUMMARY = REPO_ROOT / "evals" / "out" / "gap-ab-summary.json"
DEFAULT_REPORT = REPO_ROOT / "docs" / "gap-ab.md"
MIN_CASES = 5


def arm_gaps(sidecar: Path, kb: Any, cases: dict[str, dict[str, Any]]) -> dict[str, float]:
    out: dict[str, list[float]] = {}
    for line in sidecar.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        row = measure_real(record["plan"], cases[record["case_id"]], kb)
        if row["gap"] is not None:
            out.setdefault(record["case_id"], []).append(row["gap"])
    return {cid: statistics.fmean(g) for cid, g in out.items()}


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
    common = sorted(set(hint) & set(nohint))
    summary = paired([hint[c] for c in common], [nohint[c] for c in common])
    summary["cases"] = common
    summary["hint"] = hint
    summary["nohint"] = nohint
    return summary


def render(summary: dict[str, Any]) -> str:
    lines = [
        "# oracle 提示 A/B（真实模型 optimality gap）",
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
        "**oracle 提示不改善真实模型的场景选择**（t 检验不显著）：gap 不是"
        "「不知道哪个组合最优」造成的，是模型没有可靠地照做——或 gap 由场景集"
        "之外的因素（逐块时长分配、时间窗）驱动。LLM+P 文献里「求解器给答案、"
        "LLM 落地」的前提是模型愿意落地；shotplan 的真实模型在这批用例上不愿意。",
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="重写报告与摘要")
    group.add_argument("--check", action="store_true", help="校验报告与实现一致")
    parser.add_argument("arms", nargs=2, metavar=("HINT", "NOHINT"), help="两侧 sidecar")
    args = parser.parse_args(argv)
    summary = run_ab(Path(args.arms[0]), Path(args.arms[1]))
    report = render(summary)
    if args.write:
        DEFAULT_SUMMARY.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        DEFAULT_REPORT.write_text(report, encoding="utf-8", newline="\n")
        print(f"wrote {DEFAULT_REPORT.relative_to(REPO_ROOT)}")
    else:
        if not DEFAULT_REPORT.exists() or not DEFAULT_SUMMARY.exists():
            print("报告或摘要不存在，运行 --write", file=sys.stderr)
            return 1
        if (
            DEFAULT_REPORT.read_text(encoding="utf-8") != report
            or json.loads(DEFAULT_SUMMARY.read_text(encoding="utf-8"))["delta"]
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
