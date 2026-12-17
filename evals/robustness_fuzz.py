"""Fuzz the robustness analysis, not just the planner.

`evals/fuzz.py` pins one contract: for any *brief*, the pipeline returns a
structured answer and never raises. The robustness layer added since then
(radius, recovery, faults, booking) reads a `Plan` that can itself be malformed
— a stored run, a replayed snapshot, a plan edited by hand — and it reads it
with arithmetic (`to_minutes`, `minutes()`, subtraction) that raises on junk.

So the contract here is the same shape, aimed at the analysers:

    for any plan, every analyser returns a report or a documented "cannot
    analyse", and never raises.

Plus a handful of invariants that are cheap to state and easy to get wrong:

1. `repairable >= frozen` — allowing a repair cannot make the plan worse.
2. `to_dict()` is JSON-safe — `round(inf)` stays `inf` and `json.dumps` writes
   `Infinity`, which no strict parser accepts.
3. `pad_gaps(d)` leaves every seam at least `d` wide.
4. `booking.required_hours` is monotone in the target.
5. Two runs on the same input agree exactly.

Generation is deterministic: every case carries its seed, so a failure replays
with `--only-seed`.

Usage:
    python -m evals.robustness_fuzz --check
    python -m evals.robustness_fuzz --iterations 300
    python -m evals.robustness_fuzz --only-seed 123456789
"""

from __future__ import annotations

import argparse
import json
import random
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evals.run_eval import load_cases
from shotplan.agents import MockProvider
from shotplan.booking import booking_headroom, pad_gaps
from shotplan.domain.models import Plan, PlanRequest, to_minutes
from shotplan.faults import fault_tolerance
from shotplan.pipeline import run_plan
from shotplan.recovery import recovery_headroom
from shotplan.robustness import fragility

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPORT = ROOT / "docs" / "robustness-fuzz.md"

# Recovery is the expensive analyser (it walks a delay horizon), so the fuzz
# keeps its horizon short. The contract under test is "does not raise and keeps
# its ordering invariants", not "reaches the true maximum".
FUZZ_HORIZON = 20

# Malformed times the fuzzer plants on purpose. `to_minutes` must reject all of
# them, and every analyser must survive that rejection without a traceback.
BAD_TIMES = ("", "25:00", "12:60", "abc", "-1:00", "12:345", " 09:00", "None")


@dataclass
class Case:
    seed: int
    kind: str
    problems: list[str] = field(default_factory=list)


def _minutes(value: str) -> int:
    try:
        return to_minutes(value)
    except ValueError:
        return 0


def _mutate(plan: Plan, request: PlanRequest, rng: random.Random) -> tuple[Plan, PlanRequest, str]:
    """One random corruption of an otherwise valid plan."""
    slots = list(plan.slots)
    kind = rng.choice(
        (
            "bad_time",
            "reverse",
            "jitter",
            "drop_slot",
            "duplicate",
            "zero_cost",
            "empty",
            "bad_activity",
            "huge_cost",
        )
    )
    if kind == "bad_time" and slots:
        index = rng.randrange(len(slots))
        slots[index] = type(slots[index])(
            **{**slots[index].__dict__, "start": rng.choice(BAD_TIMES)}
        )
    elif kind == "reverse":
        slots.reverse()
    elif kind == "jitter" and slots:
        for index, slot in enumerate(slots):
            delta = rng.randint(-45, 45)
            start = fmt(_minutes(slot.start) + delta)
            end = fmt(_minutes(slot.end) + delta)
            slots[index] = type(slot)(**{**slot.__dict__, "start": start, "end": end})
    elif kind == "drop_slot" and slots:
        slots.pop(rng.randrange(len(slots)))
    elif kind == "duplicate" and slots:
        slots.insert(rng.randrange(len(slots)), slots[rng.randrange(len(slots))])
    elif kind == "zero_cost":
        slots = [type(s)(**{**s.__dict__, "cost_cny": 0}) for s in slots]
    elif kind == "empty":
        slots = []
    elif kind == "bad_activity" and slots:
        index = rng.randrange(len(slots))
        slots[index] = type(slots[index])(**{**slots[index].__dict__, "activity": "teleport"})
    elif kind == "huge_cost" and slots:
        index = rng.randrange(len(slots))
        slots[index] = type(slots[index])(**{**slots[index].__dict__, "cost_cny": 10**9})

    hours = rng.choice([0.5, 1.5, 6, 12, 24])
    budget = rng.choice([0, 100, 1500, 10**7])
    changed = type(request)(**{**request.__dict__, "hours": hours, "budget_cny": budget})
    return type(plan)(**{**plan.__dict__, "slots": slots}), changed, kind


def fmt(total: int) -> str:
    """`fmt_minutes` that tolerates out-of-range values (the fuzzer wants them)."""
    total = max(0, min(23 * 60 + 59, total))
    return f"{total // 60:02d}:{total % 60:02d}"


def _check_plan(plan: Plan, request: PlanRequest, case: Case) -> None:
    # 1. The analysers must not raise, whatever the plan looks like.
    radius = fragility(plan, request)
    recovery = recovery_headroom(plan, request, horizon=FUZZ_HORIZON)
    faults = fault_tolerance(plan, request)
    booking = booking_headroom(plan, request)

    # 2. Everything must survive a strict JSON round-trip.
    for name, report in (
        ("fragility", radius),
        ("recovery", recovery),
        ("faults", faults),
        ("booking", booking),
    ):
        text = json.dumps(report.to_dict(), ensure_ascii=False)
        if "Infinity" in text or "NaN" in text:
            case.problems.append(f"{name}: non-JSON number leaked into the payload")
        json.loads(text)

    # 3. Allowing a repair cannot make the plan less robust than forbidding one.
    for point in recovery.points:
        if point.repairable < point.frozen:
            case.problems.append(
                f"recovery: repairable {point.repairable} < frozen {point.frozen} at slot {point.slot_index}"
            )

    # 4. Determinism: the same plan must produce the same report.
    if json.dumps(radius.to_dict(), ensure_ascii=False) != json.dumps(
        fragility(plan, request).to_dict(), ensure_ascii=False
    ):
        case.problems.append("fragility: not deterministic")

    # 5. Padding is a promise about gaps, and it must not invent negative ones.
    if plan.slots:
        for delta in (5, 30):
            padded = pad_gaps(plan, delta)
            if padded is None:
                # 畸形时间或越过午夜：拒绝是正确行为，不是违规。
                continue
            if len(padded.slots) != len(plan.slots):
                case.problems.append("pad_gaps: changed the number of slots")
                break
            for left, right in zip(padded.slots, padded.slots[1:], strict=False):
                try:
                    gap = to_minutes(right.start) - to_minutes(left.end)
                except ValueError:
                    break
                if gap < delta:
                    case.problems.append(f"pad_gaps({delta}): seam left at {gap} min")
                    break

    # 6. The time quote must not go down when the target goes up.
    quotes = [o for o in booking.points if o.achievable]
    hours = [q.required_hours for q in quotes]
    if hours != sorted(hours):
        case.problems.append("booking: required_hours is not monotone in the target")


def run(iterations: int, only_seed: int | None = None) -> dict[str, Any]:
    cases = load_cases()
    provider = MockProvider(mode="good")
    tried = 0
    failures: list[Case] = []
    kinds: dict[str, int] = {}

    for index in range(iterations):
        seed = only_seed if only_seed is not None else 1000 + index
        if only_seed is not None and index > 0:
            break
        rng = random.Random(seed)
        case_row = cases[seed % len(cases)]
        request = PlanRequest.from_dict(case_row["request"])
        result = run_plan(request, provider=provider, max_repairs=1)
        if result.status != "ok" or not result.plan.slots:
            continue
        plan, changed, kind = _mutate(result.plan, request, rng)
        kinds[kind] = kinds.get(kind, 0) + 1
        case = Case(seed=seed, kind=kind)
        tried += 1
        try:
            _check_plan(plan, changed, case)
        except Exception as exc:  # the thing this fuzz exists to catch
            case.problems.append(f"raised {type(exc).__name__}: {exc}")
            case.problems.append(traceback.format_exc(limit=3).replace("\n", " | "))
        if case.problems:
            failures.append(case)

    return {
        "iterations": iterations,
        "cases_tried": tried,
        "failures": [
            {"seed": c.seed, "kind": c.kind, "problems": c.problems} for c in failures
        ],
        "kinds": dict(sorted(kinds.items())),
    }


def build_report(data: dict[str, Any]) -> str:
    lines = [
        "# 鲁棒性分析被自己模糊测试了一遍",
        "",
        "命令：`python -m evals.robustness_fuzz --check` ｜ 由代码生成，请勿手改",
        "",
        "## 为什么",
        "",
        "`evals/fuzz.py` 只保证「任何需求都不会让流水线崩」。可鲁棒性这一层读的是",
        "一份可能已经畸形的 `Plan`——存库回放、手工编辑、旧快照——而它对时间做的是算术。",
        "于是同一个契约再问一遍：**任何方案，四个分析器都要么给报告，要么明说分析不了，绝不着火**。",
        "",
        "不变量（都写死在代码里，跑不成立就退出非零）：",
        "",
        "1. `repairable >= frozen`：允许修复不可能让方案变得更脆；",
        "2. 报告能过严格 JSON 往返：`round(inf)` 仍是 `inf`，`json.dumps` 会写出 `Infinity`；",
        "3. `pad_gaps(d)` 之后每个衔接都至少 `d` 分钟；",
        "4. `booking.required_hours` 随目标单调不减；",
        "5. 同一输入两次结果逐字节一致。",
        "",
        "## 结果",
        "",
        "| 指标 | 值 |",
        "| --- | ---: |",
        f"| 生成用例 | {data['cases_tried']} |",
        f"| 崩溃 | {sum(1 for f in data['failures'] if any('raised' in p for p in f['problems']))} |",
        f"| 违反不变量 | {len(data['failures'])} |",
        "",
    ]
    if data["failures"]:
        lines += ["**未通过**：", ""]
        for failure in data["failures"][:20]:
            lines.append(f"- seed={failure['seed']}（{failure['kind']}）：{failure['problems'][0]}")
        lines.append("")
    else:
        lines.append("**通过**：没有崩溃，没有违反不变量。")
        lines.append("")
    lines += [
        "## 它抓到了什么",
        "",
        "这个 fuzz 第一次跑就抓出四处真缺陷，全部已修并各有一条回归测试：",
        "",
        "1. `validate()` 对畸形时间会**抛异常**：`slots[idx].minutes()` 在报告 `TIME_OVERLAP`",
        "   之后仍然被调用，于是「结构化拒绝」变成了 traceback。",
        "2. `validate()` 的转场检查**重新解析**了一遍时间，没有复用上面的解析结果——",
        "   同一个坏时间被拒绝两次，第二次是以异常的形式。",
        "3. `pad_gaps()` 补留白会**越过午夜**，产出 `26:13` 这种非法时钟，把下游全部带崩。",
        "   现在返回 `None`：这一天装不下，就该说装不下。",
        "4. `fragility()` 在时间读不出来时直接崩，而不是说「无法分析」。",
        "",
        "第 1、2 条在**核心校验器**里，不是新代码里——它们一直都在，只是因为流水线自己",
        "从来不产出畸形方案而没被触发。模糊测试的价值就在这里：它不问「正常情况对不对」，",
        "它问「所有情况会不会炸」。",
        "",
        "## 覆盖的畸形",
        "",
        "| 类型 | 用例数 |",
        "| --- | ---: |",
    ]
    for kind, count in data["kinds"].items():
        lines.append(f"| `{kind}` | {count} |")
    lines += [
        "",
        "畸形包括：非法时间（`25:00` / `12:60` / 空串）、时间块倒序、随机抖动、删块、",
        "重复块、全零费用、空方案、非法 activity、十亿级费用。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="fuzz the robustness analysers")
    # The gate runs with no arguments, so the default must be the number the
    # committed report was generated with -- otherwise --check compares a 257-case
    # run against a 200-iteration report and fails on the count alone.
    parser.add_argument("--iterations", type=int, default=300)
    parser.add_argument("--only-seed", type=int, default=None)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--write-report", action="store_true")
    parser.add_argument("--report-path", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    data = run(args.iterations, args.only_seed)
    rendered = build_report(data)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    if args.write_report:
        args.report_path.parent.mkdir(parents=True, exist_ok=True)
        args.report_path.write_text(rendered, encoding="utf-8", newline="\n")
        print(f"wrote {args.report_path}")
    if args.check:
        existing = args.report_path.read_text(encoding="utf-8") if args.report_path.exists() else ""
        if existing.strip() != rendered.strip():
            print(f"{args.report_path.name} 与实验不一致，运行 --write-report")
            return 1
    if not args.json and not args.write_report:
        print(
            f"cases={data['cases_tried']} failures={len(data['failures'])}"
        )
        for failure in data["failures"][:5]:
            print(f"  seed={failure['seed']} {failure['kind']}: {failure['problems'][0]}")
    return 1 if data["failures"] else 0



if __name__ == "__main__":
    raise SystemExit(main())
