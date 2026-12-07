"""领域无关的内核：只认「状态 + 校验 + 扰动」三件事。

前面十几个模块都在旅拍上工作。它们证明了一件事——**判定、修复、鲁棒性可以脱离模型**——
但没有证明另一件事：**这套东西换一个领域还成不成立**。

`domain_portability` 当时靠数领域词得出「15/16 条逻辑可迁移」，那是口径，不是实现。
这里把它做成可执行的东西：内核只依赖三个原语，

    validate(state) -> ValidationReport      # 领域自己定义什么叫「可执行」
    targets(state, channel) -> list[target]  # 哪些东西可以被扰动
    perturb(state, p) -> state | None        # 扰动之后的世界

**内核不知道「妆造」「房间」「班次」是什么**，也不需要知道。它只做一件事：
找到最小的、能让 validate 失败的那个扰动，并把这个扰动作为见证留下来。

这带来一个很强的检查：旅拍那边有一份**解析解**（`robustness.py` 反解规则算出的 δ*）。
如果通用内核——只靠 search + validate、完全不知道规则——能算出同一个数，
那「通用」就不是一句声明，而是两条独立路径的交叉验证。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from ..domain.models import ValidationReport

# 搜索的默认上限：超过这个量级，「还能不能执行」已经不是客户关心的问题了。
DEFAULT_HORIZON = 120


@dataclass(frozen=True)
class Perturbation:
    """一次扰动：动谁、动多少、属于哪个通道。"""

    channel: str
    target: str
    magnitude: float

    def scaled(self, magnitude: float) -> Perturbation:
        return Perturbation(self.channel, self.target, magnitude)

    def to_dict(self) -> dict[str, Any]:
        return {"channel": self.channel, "target": self.target, "magnitude": self.magnitude}


@runtime_checkable
class DomainPack(Protocol):
    """一个领域要实现的东西。越少越好——每多一个原语，移植成本就多一分。"""

    name: str
    channels: tuple[str, ...]
    unit: str
    # 离散通道（例如「这间房今天不能用」）没有「多少」可言，只有「有没有」。
    # 内核必须分得清这两种脆，否则会给闭馆算出一个假的"半径"。
    discrete_channels: tuple[str, ...]

    def demo(self) -> Any:
        """一份可分析的默认状态（用来跑演示与门禁）。"""

    def validate(self, state: Any) -> ValidationReport:
        """领域自己的「可执行」定义。"""

    def targets(self, state: Any, channel: str) -> list[str]:
        """这个通道下可以被扰动的东西。"""

    def label(self, state: Any, target: str) -> str:
        """人能看懂的一行说明（用于报告，不参与判定）。"""

    def perturb(self, state: Any, perturbation: Perturbation) -> Any | None:
        """施加扰动；做不到返回 None（例如目标不存在）。"""


@dataclass(frozen=True)
class WeakSpot:
    """一个通道上的一份「最小致命扰动」。"""

    channel: str
    target: str
    label: str
    limit: float
    rule_code: str = ""
    verified: bool = False
    discrete: bool = False

    @property
    def breaks_at(self) -> float:
        return self.limit + 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "channel": self.channel,
            "target": self.target,
            "label": self.label,
            "limit": round(self.limit, 2),
            "breaks_at": round(self.breaks_at, 2),
            "rule_code": self.rule_code,
            "verified": self.verified,
            "discrete": self.discrete,
        }


@dataclass
class RadiusReport:
    domain: str = ""
    unit: str = ""
    radius: float = 0.0
    spots: list[WeakSpot] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    discrete: bool = False

    @property
    def weakest(self) -> WeakSpot | None:
        return min(self.spots, key=lambda s: s.limit, default=None)

    @property
    def verified(self) -> bool:
        return bool(self.spots) and all(s.verified for s in self.spots)

    def to_dict(self) -> dict[str, Any]:
        return {
            "domain": self.domain,
            "unit": self.unit,
            "radius": round(self.radius, 2),
            "weakest": self.weakest.to_dict() if self.weakest else None,
            "verified": self.verified,
            "discrete": self.discrete,
            "spots": [s.to_dict() for s in self.spots],
            "notes": list(self.notes),
        }


def _fails(pack: DomainPack, state: Any, perturbation: Perturbation) -> tuple[bool, str]:
    moved = pack.perturb(state, perturbation)
    if moved is None:
        return True, "UNREACHABLE"
    report = pack.validate(moved)
    codes = sorted({issue.code for issue in report.hard_issues})
    return (not report.hard_pass), (codes[0] if codes else "")


def radius_by_search(
    pack: DomainPack,
    state: Any,
    channel: str,
    *,
    horizon: int = DEFAULT_HORIZON,
) -> RadiusReport:
    """只靠 validate + perturb 找半径。内核不知道任何规则名。

    对每个目标做增量搜索（不是二分：扰动的失败集合在真实领域里不保证单调，
    二分会在第一个非单调处给出错误的上界）。上限由 ``horizon`` 封顶并如实标注。
    """
    base = pack.validate(state)
    report = RadiusReport(domain=pack.name, unit=pack.unit)
    if not base.hard_pass:
        report.notes.append("基线本身未通过校验：先修好再谈鲁棒性")
        return report

    discrete = channel in getattr(pack, "discrete_channels", ())
    report.discrete = discrete
    for target in pack.targets(state, channel):
        if discrete:
            failed, observed = _fails(pack, state, Perturbation(channel, target, 1))
            report.spots.append(
                WeakSpot(
                    channel=channel,
                    target=target,
                    label=pack.label(state, target),
                    limit=0.0 if failed else float(horizon),
                    rule_code=observed if failed else "HORIZON",
                    verified=failed,
                    discrete=True,
                )
            )
            continue
        limit = 0.0
        code = ""
        hit_horizon = True
        for magnitude in range(1, horizon + 1):
            failed, observed = _fails(pack, state, Perturbation(channel, target, magnitude))
            if failed:
                limit = magnitude - 1.0
                code = observed
                hit_horizon = False
                break
        verified = not hit_horizon
        report.spots.append(
            WeakSpot(
                channel=channel,
                target=target,
                label=pack.label(state, target),
                limit=limit,
                rule_code=code or ("HORIZON" if hit_horizon else ""),
                verified=verified,
            )
        )

    finite = [s.limit for s in report.spots if s.verified]
    report.radius = min(finite) if finite else float(horizon)
    if not report.spots:
        report.notes.append(f"通道 {channel} 没有可扰动的目标")
    if any(s.rule_code == "HORIZON" for s in report.spots):
        report.notes.append(f"有目标在 {horizon} 分以内没有失败——记为上界，不当成无穷")
    return report


def across_channels(
    pack: DomainPack,
    state: Any,
    *,
    horizon: int = DEFAULT_HORIZON,
) -> dict[str, RadiusReport]:
    """把这个领域声明的每个通道都跑一遍。"""
    return {channel: radius_by_search(pack, state, channel, horizon=horizon) for channel in pack.channels}


def format_domain(reports: dict[str, RadiusReport]) -> str:
    """一个领域的可读报告。两个领域用同一段代码，输出结构完全一样。"""
    if not reports:
        return "（没有通道）"
    domain = next(iter(reports.values())).domain
    unit = next(iter(reports.values())).unit
    lines = ["", f"领域 {domain}：只靠 search + validate 算出来的半径（单位 {unit}）", "-" * 88]
    for channel, report in reports.items():
        weakest = report.weakest
        if weakest is None:
            lines.append(f"  [{channel}] 没有可分析的目标")
            continue
        if weakest.discrete:
            lines.append(
                f"  ✗ [{channel}] 离散通道（不是「多久」而是「有没有」）"
                f"｜ 最弱：{weakest.label} → {weakest.rule_code or '—'}"
            )
            continue
        flag = "✗" if report.radius <= 0 else " "
        lines.append(
            f"  {flag} [{channel}] 半径 {report.radius:g} {unit}  "
            f"｜ 最弱：{weakest.label} +{weakest.breaks_at:g} → {weakest.rule_code or '—'}"
        )
    verified = sum(1 for r in reports.values() for s in r.spots if s.verified)
    total = sum(len(r.spots) for r in reports.values())
    lines.append("-" * 88)
    lines.append(f"  见证：{verified}/{total} 个目标在失败前一刻被捕捉到")
    return "\n".join(lines)
