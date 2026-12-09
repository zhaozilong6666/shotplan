"""The repair loop must be measurable, and must refuse worse drafts."""

from __future__ import annotations

from evals.repair_lab import (
    ArmResult,
    RegressingProvider,
    RepairableProvider,
    build_report,
    check_arms,
    run_arm,
)

from shotplan.domain.models import (
    PlanRequest,
    ValidationIssue,
    ValidationReport,
)
from shotplan.pipeline import is_monotonic_repair, run_plan


def _trace_decisions(result):
    return [
        e.detail["accepted"]
        for e in result.trace.events
        if e.name.startswith("repair_") and "accepted" in e.detail
    ]


def test_repairable_provider_actually_fixes_the_draft():
    result = run_plan(
        PlanRequest(), provider=RepairableProvider(), max_repairs=1
    )
    assert result.trace.repair_count == 1
    assert result.validation.hard_pass is True
    assert _trace_decisions(result) == [True]


def test_regressing_repair_is_refused_and_score_does_not_drop():
    provider = RegressingProvider()
    first = run_plan(PlanRequest(), provider=provider, max_repairs=0)
    repaired = run_plan(PlanRequest(), provider=provider, max_repairs=1)
    assert first.validation.hard_pass is False  # one hard issue, repair loop runs
    assert repaired.trace.repair_count == 1
    assert _trace_decisions(repaired) == [False]
    assert repaired.validation.score == first.validation.score
    assert repaired.validation.hard_pass is False


def test_naive_repair_never_improves():
    from shotplan.agents import MockProvider

    result = run_plan(PlanRequest(), provider=MockProvider("naive"), max_repairs=1)
    assert result.trace.repair_count == 1
    assert _trace_decisions(result) == [False]


def test_run_arm_produces_measurable_metrics():
    cases = [
        {"id": "X1", "request": {"hours": 6, "budget_cny": 1500}},
        {"id": "X2", "request": {"hours": 3, "budget_cny": 800}},
    ]
    arm = run_arm(cases, "repairable", 1)
    metrics = arm.metrics()
    assert metrics["cases"] == 2
    assert metrics["first_pass"] == 0
    assert metrics["after_pass"] == 2
    assert metrics["one_shot_repair_rate"] == 1.0
    assert metrics["accepted"] == 2
    assert metrics["rejected"] == 0
    assert "details" not in metrics


def test_report_is_renderable():
    cases = [{"id": "X1", "request": {"hours": 6}}]
    arms = [
        run_arm(cases, name, repairs)
        for name in ("naive", "repairable", "regressing")
        for repairs in (0, 1)
    ]
    text = build_report(arms, len(cases))
    assert "修复循环实验报告" in text
    assert "单调保护" in text
    assert "repairable/repairs=1" in text


def test_check_arms_passes_on_constructed_metrics():
    cases = [{"id": "X1", "request": {"hours": 6}}]
    arms = [
        run_arm(cases, name, repairs)
        for name in ("naive", "repairable", "regressing")
        for repairs in (0, 1)
    ]
    assert check_arms(arms) == []


def _report(codes, score):
    return ValidationReport(
        issues=[ValidationIssue(code=c, severity="hard", message="") for c in codes],
        score=score,
        hard_pass=not codes,
    )


def test_hard_violation_swap_is_not_a_monotonic_repair():
    """Fixing one hard rule by breaking another is not progress."""
    before = _report(["MISSING_REQUIRED_LOCATION"], 0.6)
    swapped = _report(["END_AFTER_DEADLINE"], 0.75)  # higher score, different code
    assert not is_monotonic_repair(before, swapped)


def test_strict_hard_issue_reduction_is_accepted():
    before = _report(["BUDGET_EXCEEDED", "LIGHT_MISUSE"], 0.5)
    improved = _report(["BUDGET_EXCEEDED"], 0.45)  # fewer codes wins even at lower score
    assert is_monotonic_repair(before, improved)


def test_check_arms_flags_a_broken_guard():
    broken = [
        ArmResult(
            arm="repairable/repairs=1", provider="repairable", max_repairs=1,
            cases=1, repairable_cases=1, repaired_successfully=0,
        ),
        ArmResult(
            arm="regressing/repairs=1", provider="regressing", max_repairs=1,
            cases=1, accepted=1,
        ),
        ArmResult(
            arm="naive/repairs=1", provider="naive", max_repairs=1,
            cases=1, accepted=1,
        ),
    ]
    problems = check_arms(broken)
    assert len(problems) == 3
    assert any("monotonic guard" in problem for problem in problems)
