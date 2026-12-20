"""轨迹变质门禁本身的有效性：轨迹被改变 / 基线抖动时必须能被看见。

门禁若永远通过就是空转。本文件在内存里注入两类故障，确认对应保护生效：

1. 变换侧多出一个阶段 → 该 MR 报违反；
2. 变换侧签名抖动 → 该 case 被 flaky 排除，不冒充「判过」。

另外验证轨迹签名只含阶段名，以及众数投票的可读性。
"""

from __future__ import annotations

from types import SimpleNamespace

import evals.trace_metamorphic_lab as lab

from shotplan.agents import MockProvider
from shotplan.domain.models import PlanRequest, TraceEvent

FOLLOW_ID = "a-different-request-id"


def test_baseline_has_no_violations_and_enough_checked() -> None:
    result = lab.run_lab()
    assert result["total"] >= 20
    assert result["checked"] >= lab.MIN_CHECKED
    assert result["excluded"] == 0
    assert result["violations"] == []


def test_extra_stage_on_follow_side_is_reported(monkeypatch) -> None:
    """变换侧多走一个 repair 阶段 → T-02 必须报轨迹违反。"""
    original = lab.run_plan

    def patched(request: PlanRequest, **kwargs: object) -> object:
        result = original(request, **kwargs)
        if request.request_id == FOLLOW_ID:
            events = result.trace.events
            events.append(TraceEvent(step=len(events) + 1, name="repair_1"))
        return result

    monkeypatch.setattr(lab, "run_plan", patched)
    violated = {case.tr_id for case in lab.run_lab()["violations"]}
    assert "T-02" in violated


def test_flaky_follow_side_is_excluded_not_counted(monkeypatch) -> None:
    """变换侧签名抖动 → T-02 被排除且不进违反计数（不假装判过）。"""
    original = lab.run_plan
    calls = {"n": 0}

    def patched(request: PlanRequest, **kwargs: object) -> object:
        result = original(request, **kwargs)
        if request.request_id == FOLLOW_ID:
            calls["n"] += 1
            if calls["n"] % 2 == 0:
                events = result.trace.events
                events.append(TraceEvent(step=len(events) + 1, name="repair_1"))
        return result

    monkeypatch.setattr(lab, "run_plan", patched)
    result = lab.run_lab()
    t02 = [case for case in result["cases"] if case.tr_id == "T-02"]
    assert t02 and all(case.excluded for case in t02)
    assert not any(case.tr_id == "T-02" for case in result["violations"])
    # 其余 case 仍足够，门禁没有因排除而空转
    assert result["checked"] >= lab.MIN_CHECKED


def test_trace_sig_ignores_timing_cost_and_ids() -> None:
    def fake(duration: float, cost: float) -> object:
        return SimpleNamespace(
            trace=SimpleNamespace(
                events=[TraceEvent(step=1, name="preflight", duration_ms=duration, cost_cny=cost)]
            )
        )

    assert lab.trace_sig(fake(1.0, 0.1)) == lab.trace_sig(fake(999.0, 9.9))


def test_vote_reports_mode_and_stability() -> None:
    request = PlanRequest(city="xian", hours=6.0, budget_cny=1500, styles=["tang"], request_id="fixed")
    signature, stable, votes = lab.vote(request, MockProvider(mode="good"), runs=3)
    assert stable
    assert signature == ("preflight", "retrieve", "generate", "parse", "validate")
    assert "3×" in votes
