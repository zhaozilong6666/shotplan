"""shrink_lab 门禁本身的变异验证：归约退化时门禁必须报红。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import evals.shrink_lab as lab  # noqa: E402


def test_gate_detects_a_degenerate_reducer(monkeypatch: pytest.MonkeyPatch):
    """把 minimize_brief 换成「原样返回」，6 项检查里的收敛类必须失败。"""
    from shotplan.failure_minimize import Reduction
    from shotplan.failure_minimize import minimize_brief as real_minimize

    def degenerate(failing, baseline, fails, fields=None):
        keys = list(fields) if fields is not None else list(failing)
        red = Reduction(components=tuple(keys), test_calls=1, converged=True, history=[])
        return red, dict(failing)

    monkeypatch.setattr(lab, "minimize_brief", degenerate)
    result = lab.run_lab()
    assert result["all_pass"] is False
    # 单字段归约和 1-minimal 都会因「保留全部字段」而失败
    assert result["checks"]["single_culprit"] is False
    assert result["checks"]["one_minimal"] is False
    # 负对照不依赖归约，仍应通过
    assert result["checks"]["negative_not_converged"] is True

    # 还原避免影响同进程其他测试
    monkeypatch.setattr(lab, "minimize_brief", real_minimize)


def test_gate_is_green_on_real_reducer():
    result = lab.run_lab()
    assert result["all_pass"] is True
    assert result["responsible"] == ["date"]
