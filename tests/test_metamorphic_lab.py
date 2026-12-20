"""变质测试门禁本身的有效性：MR 必须在被测语义被破坏时报红。

如果 MR 永远通过，门禁就是空转。本文件故意在内存里破坏两个已知语义，
确认对应的 MR 会失败——这是「测试门禁」的门禁。
"""

from __future__ import annotations

from dataclasses import replace

import evals.metamorphic_lab as lab

from shotplan.domain import models
from shotplan.domain.models import PlanRequest


def _violated_ids(result: dict) -> set[str]:
    return {problem.mr_id for problem in result["problems"]}


def test_baseline_has_no_violations() -> None:
    result = lab.run_lab()
    assert result["total"] >= 100
    assert result["problems"] == []


def test_ignoring_avoid_breaks_the_cost_floor_mr() -> None:
    """模拟 ADR 0024 的旧 bug（忽略 avoid），MR-11 必须报红。"""
    original = lab.check_feasibility

    def ignore_avoid(req: PlanRequest, tools: object) -> object:
        return original(replace(req, avoid=[]), tools)

    lab.check_feasibility = ignore_avoid
    try:
        violated = _violated_ids(lab.run_lab())
    finally:
        lab.check_feasibility = original
    assert "MR-11" in violated


def test_dropping_case_normalization_breaks_invariance_mrs() -> None:
    """破坏 city 的小写归一化，MR-01/MR-14 必须报红。"""
    original = models.PlanRequest.normalized

    def no_lower(self: PlanRequest) -> PlanRequest:
        return replace(original(self), city=self.city)

    models.PlanRequest.normalized = no_lower
    try:
        violated = _violated_ids(lab.run_lab())
    finally:
        models.PlanRequest.normalized = original
    assert "MR-01" in violated
    assert "MR-14" in violated


def test_mrs_cover_all_three_families() -> None:
    families = {family for _id, family, _desc, _fn in lab.MRS}
    assert families == {"invariance", "monotonicity", "end-to-end"}
