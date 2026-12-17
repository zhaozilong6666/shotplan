"""The first six travel rules on the neutral IR, for dual-run comparison.

P1 does not replace the existing validator yet. It runs these rules against the
same final plans and compares hard-issue codes. A mismatch is an adapter bug
until proven otherwise; the old validator remains the referee.

P3 adds ``verify``: one entry point that picks the rules by ``ir.domain``. The
travel rules stay exactly as they were -- the dispatcher is the only new thing,
so "same verifier" means one call site, not one merged rule set. The meeting
branch delegates to the room pack, which is why a rule change there cannot
silently diverge from what the IR path checks.
"""

from __future__ import annotations

from ..domain.constraints import BUDGET_TOLERANCE_CNY, MIN_TRANSFER_MINUTES
from ..domain.models import ValidationIssue, ValidationReport
from .model import PlanIR

DOMAINS = ("travel", "meeting")


def _hard(code: str, message: str) -> ValidationIssue:
    return ValidationIssue(code=code, severity="hard", message=message)


def _constraint_values(ir: PlanIR, field: str) -> list:
    return [constraint.value for constraint in ir.constraints if constraint.field == field]


def validate_ir(ir: PlanIR, known_refs: set[str] | None = None) -> ValidationReport:
    ir.validate()
    issues: list[ValidationIssue] = []
    actions = sorted(ir.actions, key=lambda action: action.interval.start_min)

    for left, right in zip(actions, actions[1:], strict=False):
        if right.interval.start_min < left.interval.end_min:
            issues.append(_hard(
                "TIME_OVERLAP",
                f"动作 {right.id} 与 {left.id} 时间重叠",
            ))

    makeup = [action for action in actions if action.kind == "makeup"]
    shoot = [action for action in actions if action.kind == "shoot"]
    if makeup and shoot and min(item.interval.start_min for item in makeup) > min(
        item.interval.start_min for item in shoot
    ):
        issues.append(_hard("MAKEUP_ORDER", "妆造被排在拍摄之后"))

    for left, right in zip(shoot, shoot[1:], strict=False):
        left_location = left.resource_ids[0] if left.resource_ids else ""
        right_location = right.resource_ids[0] if right.resource_ids else ""
        if left_location == right_location:
            continue
        gap = right.interval.start_min - left.interval.end_min
        if gap < MIN_TRANSFER_MINUTES:
            issues.append(_hard(
                "TRANSFER_BUFFER",
                f"从 {left_location} 到 {right_location} 只留了 {gap} 分钟转场",
            ))

    budgets = _constraint_values(ir, "budget_cny")
    if budgets:
        slot_cost = sum(max(0, action.cost_cny) for action in actions)
        declared = max(int(ir.metadata.get("total_cost_cny", 0)), slot_cost)
        ceiling = int(budgets[0]) + BUDGET_TOLERANCE_CNY
        if declared > ceiling:
            issues.append(_hard("BUDGET_EXCEEDED", f"总花费 {declared} 元超出预算 {budgets[0]} 元"))

    required = _constraint_values(ir, "must_include")
    if required:
        used = {
            resource_id
            for action in shoot
            for resource_id in action.resource_ids
        }
        missing = sorted(str(item) for item in required[0] if str(item) not in used)
        if missing:
            issues.append(_hard("MISSING_REQUIRED_LOCATION", f"必去地点没有出现在拍摄块中：{', '.join(missing)}"))

    if known_refs is not None:
        refs = {
            ref
            for action in actions
            for ref in action.source_refs
            if ref
        }
        unknown = sorted(refs - known_refs)
        if unknown:
            issues.append(_hard("UNKNOWN_SOURCE_REF", f"引用了知识库中不存在的来源：{', '.join(unknown)}"))

    hard = [issue for issue in issues if issue.severity == "hard"]
    return ValidationReport(issues=issues, score=1.0 if not hard else 0.0, hard_pass=not hard)


def verify(ir: PlanIR, known_refs: set[str] | None = None) -> ValidationReport:
    """The single verifier entry point: judge an IR by its own domain's rules.

    Everything downstream (the repair loop, the cross-domain lab, the CLI) calls
    this instead of naming a domain, so adding a third domain is a branch here
    and nothing else. An unknown domain raises rather than falling back to the
    travel rules -- a silent fallback would judge room bookings by transfer
    buffers and report a confident, meaningless verdict.
    """
    if ir.domain == "travel":
        return validate_ir(ir, known_refs)
    if ir.domain == "meeting":
        from .meeting import validate_meeting_ir

        return validate_meeting_ir(ir)
    raise ValueError(f"no verifier for domain {ir.domain!r}; known: {', '.join(DOMAINS)}")
