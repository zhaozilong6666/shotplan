"""变异验证：证明 dialogue_metamorphic_lab 不是空转门禁。

三组测试：
1. 基线无违反——报告自洽、24 case 全 held 且 generatable；
2. 变异 followup 让幂等复制变成累加——幂等族必须报红；
3. 变异让城市改述失效——同义改述族必须报红。

变异用 monkeypatch 在测试进程内替换 apply_followup，不碰源文件。
"""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from evals import dialogue_metamorphic_lab as lab  # noqa: E402

from shotplan.domain.models import PlanRequest  # noqa: E402
from shotplan.followup import apply_followup as real_apply_followup  # noqa: E402


def test_baseline_has_no_violations() -> None:
    result = lab.run_lab()
    assert result["total"] >= lab.MIN_CHECKED
    assert result["violations"] == []
    assert all(c.held and c.generatable for c in result["cases"])


def test_report_matches_current_rules() -> None:
    report = lab.render(lab.run_lab())
    assert lab.DEFAULT_REPORT.read_text(encoding="utf-8") == report


def test_idempotence_violation_is_detected(monkeypatch: pytest.MonkeyPatch) -> None:
    """把「预算定八百」变异成每次都 +100：重复一次就漂移，幂等族必须报红。"""
    real = real_apply_followup

    def broken(previous: PlanRequest, text: str, **kwargs: object) -> object:
        if "八百" in text:
            # 变异：每次调用都把预算 +100（重复一次就累加），制造幂等漂移。
            bumped = replace(previous, budget_cny=previous.budget_cny + 100)
            return real(bumped, "今天天气不错", **kwargs)
        return real(previous, text, **kwargs)

    monkeypatch.setattr(lab, "apply_followup", broken)
    result = lab.run_lab()
    idem = [c for c in result["violations"] if c.family == "idempotent"]
    assert idem, "幂等Family 应至少有一个违反"
    assert any(c.mr_id == "D-04" for c in idem), "D-04 绝对预算重复必须报红"


def test_paraphrase_violation_is_detected(monkeypatch: pytest.MonkeyPatch) -> None:
    """让「改成苏州」「去苏州吧」不再被识别：同义改述族必须漂移。"""
    real = real_apply_followup

    def broken(previous: PlanRequest, text: str, **kwargs: object) -> object:
        if "改成苏州" in text or "去苏州吧" in text:
            return real(previous, "这是无关的一句话", **kwargs)
        return real(previous, text, **kwargs)

    monkeypatch.setattr(lab, "apply_followup", broken)
    result = lab.run_lab()
    para = [c for c in result["violations"] if c.family == "paraphrase"]
    assert para, "同义改述族应至少有一个违反"
    assert any(c.mr_id in ("D-10", "D-11") for c in para)
