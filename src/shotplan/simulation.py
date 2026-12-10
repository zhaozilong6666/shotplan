"""把「最坏能扛多久」换成「大概率能不能交付」。

前面的模块给的都是**界**：δ* 是最小的致命扰动，可修复余量是最远能救回来的距离。
界回答最坏情况，但它不回答客户真正会问的那个问题——**这一版方案，明天出问题的概率
有多大**。

这一层用蒙特卡洛回答它，并且刻意做成「假设显式」：延误的概率、幅度、闭馆的概率都
写成常量，改动它们就换了世界。所以这里报的数只能用来**相对比较**（A 方案 vs B 方案），
不能当成关于真实世界的估计——那需要真实的延误分布，而本项目没有。

和界的关系是互补的，不是替代：
- 界是构造性的（存在一个扰动让它失败），模拟是统计性的（在假设的世界里多久失败一次）；
- 模拟里的修复**复用的就是 `recovery` 的那三个算子**，所以它同时也是修复逻辑的集成测试。

不确定性只用一处：`random.Random(seed)`。同一 seed、同一方案、同一假设，结果逐位一致。
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

from .agents.validator import validate
from .domain.models import Plan, PlanRequest
from .faults import fault_tolerance, substitute_plan
from .knowledge.tools import KnowledgeTools
from .recovery import _repairs
from .robustness import CHANNEL_OVERTIME, perturb


@dataclass(frozen=True)
class Assumptions:
    """一组关于「世界有多糟」的假设。不是测量，改一个数世界就换了。"""

    delay_probability: float = 0.55
    delay_minutes: tuple[int, int] = (5, 30)
    closure_probability: float = 0.10
    name: str = "默认"


# 四种世界，用来检验结论对假设是否稳健：如果「留白优于砍拍摄」只在某组假设下成立，
# 那它就是这组假设的产物，而不是这个系统的性质。
DEFAULT_WORLD = Assumptions()
MILD = Assumptions(0.30, (1, 10), 0.05, "温和（延误少且短）")
SEVERE = Assumptions(0.70, (10, 45), 0.20, "严苛（延误多且长）")
FICKLE = Assumptions(0.55, (5, 30), 0.35, "场地不稳（闭馆 35%）")
WORLDS = (DEFAULT_WORLD, MILD, SEVERE, FICKLE)
WORLD_BY_NAME = {"default": DEFAULT_WORLD, "mild": MILD, "severe": SEVERE, "fickle": FICKLE}

# 一次模拟最多试几次修复。修复算子本身是确定性的，这个上限只防死循环。
MAX_REPAIR_ATTEMPTS = 4


@dataclass(frozen=True)
class Trial:
    seed: int
    kind: str  # none | delay | closure | delay+closure
    minutes: int = 0
    block: int = -1
    venue: str = ""
    outcome: str = ""  # delivered | repaired | degraded | failed
    note: str = ""


@dataclass
class SimulationReport:
    plan_id: str = ""
    trials: int = 0
    delivered: int = 0
    repaired: int = 0
    degraded: int = 0
    failed: int = 0
    notes: list[str] = field(default_factory=list)
    samples: list[Trial] = field(default_factory=list)
    assumptions: Assumptions = DEFAULT_WORLD

    @property
    def p_delivered(self) -> float:
        """完好交付（含当场修复，不算丢内容）的比例。"""
        if not self.trials:
            return 0.0
        return round((self.delivered + self.repaired) / self.trials, 4)

    @property
    def p_any(self) -> float:
        """还能拿得出手（完好 + 降级）的比例。"""
        if not self.trials:
            return 0.0
        return round((self.delivered + self.repaired + self.degraded) / self.trials, 4)

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "trials": self.trials,
            "delivered": self.delivered,
            "repaired": self.repaired,
            "degraded": self.degraded,
            "failed": self.failed,
            "p_delivered": self.p_delivered,
            "p_any": self.p_any,
            "notes": list(self.notes),
            "assumptions": {
                "delay_probability": self.assumptions.delay_probability,
                "delay_minutes": list(self.assumptions.delay_minutes),
                "closure_probability": self.assumptions.closure_probability,
                "name": self.assumptions.name,
            },
        }


def _classify(plan: Plan, request: PlanRequest, tools: KnowledgeTools | None) -> tuple[str, str]:
    """一次尝试的结果：完好 / 修复 / 降级 / 失败。"""
    report = validate(plan, request, tools)
    if report.hard_pass:
        return "delivered", ""
    return "failed", ",".join(sorted({i.code for i in report.hard_issues}))[:80]


def simulate(
    plan: Plan,
    request: PlanRequest,
    tools: KnowledgeTools | None = None,
    *,
    trials: int = 200,
    seed: int = 7,
    assumptions: Assumptions = DEFAULT_WORLD,
) -> SimulationReport:
    """在声明的世界里跑 ``trials`` 次，统计交付结果。"""
    base = validate(plan, request, tools)
    report = SimulationReport(plan_id=plan.plan_id, assumptions=assumptions)
    if not base.hard_pass:
        report.notes.append("基线方案本身未通过硬约束：先修好再模拟")
        return report
    if not plan.slots:
        report.notes.append("空方案：没有可扰动的环节")
        return report

    shoot_indices = [i for i, slot in enumerate(plan.slots) if slot.activity == "shoot"]
    venues = sorted({slot.location_id for slot in plan.slots if slot.location_id not in ("", "-", "none")})
    substitutions = {p.location_id: p for p in fault_tolerance(plan, request, tools).points if p.substitute}

    for trial_index in range(trials):
        trial_seed = seed * 100003 + trial_index
        trial_rng = random.Random(trial_seed)
        delayed = plan
        kinds: list[str] = []
        minutes = 0
        block = -1
        venue = ""

        if trial_rng.random() < assumptions.delay_probability and shoot_indices:
            block = trial_rng.choice(shoot_indices)
            # Assumptions is caller-supplied; a reversed (hi, lo) pair must not
            # crash randint -- normalise instead of raising on a public field.
            lo, hi = assumptions.delay_minutes
            if lo > hi:
                lo, hi = hi, lo
            minutes = trial_rng.randint(lo, hi)
            delayed = perturb(delayed, CHANNEL_OVERTIME, minutes, block)
            kinds.append("delay")

        if trial_rng.random() < assumptions.closure_probability and venues:
            venue = trial_rng.choice(venues)
            point = substitutions.get(venue)
            swapped = substitute_plan(plan, request, point, tools) if point else None
            if swapped is not None:
                # 闭馆不是「方案坏了」，是「换一家」。换得成就换，换不成就算失败。
                delayed = perturb(swapped, CHANNEL_OVERTIME, minutes, block) if minutes and block >= 0 else swapped
                kinds.append("closure")
            else:
                report.samples.append(
                    Trial(trial_seed, "closure", venue=venue, outcome="failed", note="无替代")
                )
                report.failed += 1
                continue

        kind = "+".join(kinds) or "none"
        outcome, note = _classify(delayed, request, tools)
        if outcome == "delivered":
            report.delivered += 1
            report.samples.append(Trial(trial_seed, kind, minutes, block, venue, outcome, note))
            continue

        # 坏了就修：复用 recovery 的算子，不另写一套判定。
        attempts = 0
        for label, candidate in _repairs(delayed, request, block if block >= 0 else 0, minutes):
            attempts += 1
            if attempts > MAX_REPAIR_ATTEMPTS:
                break
            if validate(candidate, request, tools).hard_pass:
                lost = len(plan.slots) - len(candidate.slots)
                outcome = "degraded" if lost > 0 else "repaired"
                if outcome == "degraded":
                    report.degraded += 1
                else:
                    report.repaired += 1
                report.samples.append(
                    Trial(trial_seed, kind, minutes, block, venue, outcome, f"{label}，丢 {lost} 块")
                )
                break
        else:
            report.failed += 1
            report.samples.append(
                Trial(trial_seed, kind, minutes, block, venue, "failed", note or "修复失败")
            )

    report.trials = trials
    if report.degraded:
        report.notes.append("降级交付意味着丢了内容（通常是少去一个地点），不是完好交付")
    if report.failed:
        report.notes.append("失败里有一部分是「闭馆且无替代」，那是 `faults` 已经标记过的单点")
    report.notes.append("概率是假设，不是测量：这里只允许比较两个方案，不允许外推到真实世界")
    return report


def format_simulation(report: SimulationReport) -> str:
    """人话版：在这个假设世界里，这份方案多久交付一次。"""
    if not report.trials:
        return "\n".join(f"  注意：{note}" for note in report.notes) or "  （没有可模拟的轮次）"
    lines = ["", "交付概率（假设世界，只用于比较，不是真实估计）", "-" * 88]
    lines.append(f"  轮次 {report.trials}  ｜  完好交付 {report.p_delivered:.1%}  ｜  还能用 {report.p_any:.1%}")
    lines.append(
        f"  分布：完好 {report.delivered} ｜ 当场修复 {report.repaired} ｜ "
        f"降级 {report.degraded} ｜ 失败 {report.failed}"
    )
    lines.append("-" * 88)
    for note in report.notes:
        lines.append(f"  注意：{note}")
    return "\n".join(lines)
