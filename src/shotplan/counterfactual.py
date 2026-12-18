"""P4 的反事实场景树：十个可复现事件，两个领域，同一套判定与修复。

`robustness.py` 给的是界（最小致命扰动），`simulation.py` 给的是假设世界里的
统计交付率。这里补的是中间那一层：**一份方案在具体事件下的失效场景**，以及
修复器能不能在那个已经变了的世界里把它救回来。

场景不是「把同一条规则再跑一遍」：连续通道（延误/超时）会产生
`TIME_OVERLAP` 这类时间失败，离散通道（天气闭馆/房间不可用）会产生
`UNKNOWN_LOCATION` / `UNKNOWN_ROOM` 这类结构性失败。后者在半径里根本
没有「几分钟」的刻度，只有「有没有」。

每条场景带种子；目标选择只用 `random.Random(seed)`，所以同一份代码、同一份
知识库、同一个种子必然选出同一个目标。报告里的 `R` 是场景比例，不是真实
世界概率——它只用于比较，不用于外推。
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, cast

from .agents.validator import validate as travel_validate
from .core.packs import Perturbation, radius_by_search
from .domain.models import ValidationIssue, ValidationReport
from .faults import ClosedWorld, fault_tolerance, substitute_plan
from .ir.meeting import room_gap, same_room_successors, validate_meeting_ir
from .ir.meeting import to_ir as meeting_to_ir
from .ir.repair import repairs_for
from .ir.travel import to_ir as travel_to_ir
from .ir.travel import to_plan as ir_to_plan
from .knowledge.tools import KnowledgeTools, get_tools
from .packs import MeetingPack, TravelPack


@dataclass(frozen=True)
class ScenarioSpec:
    """一个标准扰动事件：动哪个领域、走哪个通道、怎么选目标、幅度与种子。"""

    id: str
    domain: str
    channel: str
    selector: str
    magnitude: int
    seed: int
    story: str


# 10 个场景覆盖 P4 要求的五类事件：转场延误、天气、排队、房间超时、设备故障。
# 排队与转场延误共用 overtime/overrun 通道；天气闭馆走离散的 weather 通道，
# 设备故障走离散的 room_down 通道——离散失败不是「更长的延误」。
SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec("TR-01", "travel", "overtime", "weakest", 1, 1, "最弱环节延误 1 分钟"),
    ScenarioSpec("TR-02", "travel", "overtime", "label:转场", 10, 2, "转场排队 10 分钟"),
    ScenarioSpec("TR-03", "travel", "overtime", "seeded", 20, 17, "随机拍摄块延误 20 分钟"),
    ScenarioSpec("TR-04", "travel", "weather", "outdoor", 0, 3, "外景地因天气关闭"),
    ScenarioSpec("TR-05", "travel", "weather", "makeup", 0, 4, "妆造棚因天气关闭"),
    ScenarioSpec("TR-06", "travel", "overtime", "last", 15, 5, "收尾拍摄延误 15 分钟"),
    ScenarioSpec("MT-01", "meeting", "overrun", "weakest", 1, 6, "最弱会议超时 1 分钟"),
    ScenarioSpec("MT-02", "meeting", "overrun", "seeded", 30, 23, "随机会议超时 30 分钟"),
    ScenarioSpec("MT-03", "meeting", "overrun", "last", 45, 7, "末场会议超时 45 分钟"),
    ScenarioSpec("MT-04", "meeting", "room_down", "weakest", 0, 8, "房间因设备故障不可用"),
)


def _unreachable() -> ValidationReport:
    return ValidationReport(
        issues=[ValidationIssue("UNREACHABLE", "hard", "扰动无法施加到这个目标")],
        hard_pass=False,
    )


def _codes(report: ValidationReport) -> list[str]:
    return sorted({issue.code for issue in report.hard_issues})


class _TravelRunner:
    domain = "travel"

    def __init__(self) -> None:
        self.pack = TravelPack()
        self.state = self.pack.demo()
        self.plan, self.request = self.state
        self.tools = get_tools()

    def targets(self, channel: str) -> list[str]:
        if channel == "weather":
            return [
                slot.location_id
                for slot in self.plan.slots
                if slot.location_id not in ("", "-", "none")
            ]
        return self.pack.targets(self.state, channel)

    def label(self, channel: str, target: str) -> str:
        if channel == "weather":
            return f"地点 {target} 今天关闭"
        return self.pack.label(self.state, target)

    def select(self, spec: ScenarioSpec, weakest: str) -> str:
        targets = self.targets(spec.channel)
        if not targets:
            return ""
        if spec.channel == "weather":
            preferred = "makeup" if spec.selector == "makeup" else "shoot"
            chosen = [
                slot.location_id
                for slot in self.plan.slots
                if slot.activity == preferred and slot.location_id in targets
            ]
            return chosen[0] if chosen else targets[0]
        if spec.selector == "weakest":
            return weakest or targets[0]
        if spec.selector == "first":
            return targets[0]
        if spec.selector == "last":
            return targets[-1]
        if spec.selector == "seeded":
            return random.Random(spec.seed).choice(targets)
        if spec.selector.startswith("label:"):
            needle = spec.selector.split(":", 1)[1]
            for target in targets:
                if needle in self.label(spec.channel, target):
                    return target
        return targets[0]

    def baseline(self) -> ValidationReport:
        return travel_validate(self.plan, self.request, self.tools)

    def apply(self, spec: ScenarioSpec, target: str) -> tuple[ValidationReport, str]:
        plan, request = self.state
        if spec.channel == "weather":
            # 天气不是「时间紧一点」，而是知识库里少了一个地点。用 ClosedWorld
            # 让真校验器看见这件事，不另写一条天气规则。
            # ClosedWorld 严格实现了 KnowledgeTools 的读取面：覆写的部分之外
            # 都转发给真工具，所以这里的 cast 描述的是实际行为，不是绕检查。
            closed = cast(KnowledgeTools, ClosedWorld(self.tools, target))
            after = travel_validate(plan, request, closed)
            if after.hard_pass:
                return after, ""
            points = fault_tolerance(plan, request, self.tools).points
            point = next((p for p in points if p.location_id == target), None)
            if point is not None and point.substitute:
                fixed = substitute_plan(plan, request, point, self.tools)
                if fixed is not None and travel_validate(fixed, request, self.tools).hard_pass:
                    return after, "替换到已复核的备用地点"
            return after, ""

        moved = self.pack.perturb(self.state, Perturbation("overtime", target, spec.magnitude))
        if moved is None:
            return _unreachable(), ""
        delayed_plan, delayed_request = moved
        after = travel_validate(delayed_plan, delayed_request, self.tools)
        if after.hard_pass:
            return after, ""
        try:
            delayed_ir = travel_to_ir(delayed_plan, delayed_request)
            index = int(target)
        except (TypeError, ValueError):
            return after, ""
        for candidate in repairs_for(delayed_ir, index, spec.magnitude):
            try:
                fixed = ir_to_plan(candidate.ir)
            except (TypeError, ValueError):
                continue
            if travel_validate(fixed, delayed_request, self.tools).hard_pass:
                return after, candidate.name
        return after, ""


class _MeetingRunner:
    domain = "meeting"

    def __init__(self) -> None:
        self.pack = MeetingPack()
        self.state = self.pack.demo()

    @staticmethod
    def _split(state: Any) -> tuple[list[Any], Any]:
        from .domain_packs.meetingroom import ROOMS

        if isinstance(state, tuple):
            return list(state[0]), state[1]
        return list(state), ROOMS

    def targets(self, channel: str) -> list[str]:
        return self.pack.targets(self.state, channel)

    def label(self, channel: str, target: str) -> str:
        return self.pack.label(self.state, target)

    def select(self, spec: ScenarioSpec, weakest: str) -> str:
        targets = self.targets(spec.channel)
        if not targets:
            return ""
        if spec.selector == "weakest":
            return weakest or targets[0]
        if spec.selector == "first":
            return targets[0]
        if spec.selector == "last":
            return targets[-1]
        if spec.selector == "seeded":
            return random.Random(spec.seed).choice(targets)
        return targets[0]

    def baseline(self) -> ValidationReport:
        return self.pack.validate(self.state)

    def apply(self, spec: ScenarioSpec, target: str) -> tuple[ValidationReport, str]:
        moved = self.pack.perturb(self.state, Perturbation(spec.channel, target, spec.magnitude))
        if moved is None:
            return _unreachable(), ""
        after = self.pack.validate(moved)
        if after.hard_pass or spec.channel != "overrun":
            # 房间不可用没有「顺延几分钟」的修复：那是一间房从世界里消失了。
            return after, ""
        bookings, rooms = self._split(moved)
        delayed_ir = meeting_to_ir(bookings, rooms=rooms)
        for candidate in repairs_for(
            delayed_ir,
            int(target),
            spec.magnitude,
            successors=same_room_successors,
            gap=room_gap,
        ):
            if validate_meeting_ir(candidate.ir).hard_pass:
                return after, candidate.name
        return after, ""


@dataclass(frozen=True)
class ScenarioOutcome:
    spec: ScenarioSpec
    target: str
    label: str
    base_pass: bool
    after_pass: bool
    rule_codes: tuple[str, ...] = field(default_factory=tuple)
    repair: str = ""
    note: str = ""

    @property
    def repaired(self) -> bool:
        return bool(self.repair)

    @property
    def delivered(self) -> bool:
        return self.after_pass or self.repaired

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.spec.id,
            "domain": self.spec.domain,
            "channel": self.spec.channel,
            "story": self.spec.story,
            "selector": self.spec.selector,
            "magnitude": self.spec.magnitude,
            "seed": self.spec.seed,
            "target": self.target,
            "label": self.label,
            "base_pass": self.base_pass,
            "after_pass": self.after_pass,
            "rule_codes": list(self.rule_codes),
            "repair": self.repair,
            "delivered": self.delivered,
            "note": self.note,
        }


def run_all() -> list[ScenarioOutcome]:
    """按 SCENARIOS 顺序跑完十个场景；同一输入给出同一输出。"""
    runners: dict[str, Any] = {"travel": _TravelRunner(), "meeting": _MeetingRunner()}
    weakest: dict[tuple[str, str], str] = {}
    for (domain, channel) in {(spec.domain, spec.channel) for spec in SCENARIOS}:
        runner = runners[domain]
        if channel in runner.pack.channels:
            spot = radius_by_search(runner.pack, runner.state, channel, horizon=120).weakest
            weakest[(domain, channel)] = spot.target if spot else ""

    outcomes: list[ScenarioOutcome] = []
    for spec in SCENARIOS:
        runner = runners[spec.domain]
        target = runner.select(spec, weakest.get((spec.domain, spec.channel), ""))
        after, repair = runner.apply(spec, target)
        outcomes.append(
            ScenarioOutcome(
                spec=spec,
                target=target,
                label=runner.label(spec.channel, target),
                base_pass=runner.baseline().hard_pass,
                after_pass=after.hard_pass,
                rule_codes=tuple(_codes(after)),
                repair=repair,
                note="离散通道：失败是「有没有」，不是「几分钟」"
                if spec.channel in ("weather", "room_down")
                else "",
            )
        )
    return outcomes


def summarize(outcomes: list[ScenarioOutcome]) -> dict[str, Any]:
    """R 的两个口径：原样扛住的比例，与允许一次修复后的比例。"""
    total = len(outcomes)
    base = sum(1 for item in outcomes if item.after_pass)
    repaired = sum(1 for item in outcomes if item.delivered)
    fragile = sorted(
        (item for item in outcomes if not item.after_pass),
        key=lambda item: (spec_magnitude(item.spec), item.spec.id),
    )
    weakest = fragile[0] if fragile else None
    return {
        "scenarios": total,
        "survived": base,
        "delivered": repaired,
        "repairs": sum(1 for item in outcomes if item.repaired),
        "r_base": round(base / total, 4) if total else 0.0,
        "r_repaired": round(repaired / total, 4) if total else 0.0,
        "weakest": weakest.to_dict() if weakest else None,
        "outcomes": [item.to_dict() for item in outcomes],
    }


def spec_magnitude(spec: ScenarioSpec) -> int:
    """排序用的幅度；离散事件排在最前，因为「没了」比「晚了」更脆。"""
    return spec.magnitude if spec.channel not in ("weather", "room_down") else -1
