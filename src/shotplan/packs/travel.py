"""旅拍领域包：把现有的 Plan / 校验器 / 扰动接进通用内核。

这里不做任何新逻辑，只是把已有的东西包成内核要的三个原语。这样才有意义——
如果通用内核在旅拍上算出的半径和手写解析解不一致，那是**两条路径打架**，
不是「领域不兼容」。
"""

from __future__ import annotations

from typing import Any

from ..agents import MockProvider
from ..agents.validator import validate as travel_validate
from ..core.packs import Perturbation
from ..domain.models import Plan, PlanRequest
from ..knowledge.tools import get_tools
from ..pipeline import run_plan
from ..robustness import CHANNEL_OVERTIME, perturb

_DEMO: dict[str, Any] = {}


def _demo_state() -> tuple[Plan, PlanRequest]:
    if not _DEMO:
        request = PlanRequest(city="xian", date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"])
        result = run_plan(request, provider=MockProvider(mode="good"))
        _DEMO["plan"] = result.plan
        _DEMO["request"] = result.request
    return _DEMO["plan"], _DEMO["request"]


class TravelPack:
    """旅拍：扰动是「某一块拖了多久」，通道只有一个（延误）。"""

    name = "travel"
    channels = (CHANNEL_OVERTIME,)
    unit = "分"
    discrete_channels: tuple[str, ...] = ()

    def demo(self) -> Any:
        return _demo_state()

    def validate(self, state: Any) -> Any:
        plan, request = state
        return travel_validate(plan, request, get_tools())

    def targets(self, state: Any, channel: str) -> list[str]:
        plan, _ = state
        return [str(index) for index in range(len(plan.slots))]

    def label(self, state: Any, target: str) -> str:
        plan, _ = state
        try:
            slot = plan.slots[int(target)]
        except (TypeError, ValueError, IndexError):
            return f"未知目标 {target}"
        return f"{slot.start}-{slot.end} {slot.label or slot.activity}"

    def perturb(self, state: Any, perturbation: Perturbation) -> Any | None:
        plan, request = state
        try:
            index = int(perturbation.target)
        except (TypeError, ValueError):
            return None
        if not (0 <= index < len(plan.slots)):
            return None
        try:
            moved = perturb(plan, perturbation.channel, perturbation.magnitude, index)
        except (ValueError, KeyError):
            return None
        return moved, request
