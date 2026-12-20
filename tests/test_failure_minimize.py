"""失败输入最小化的单测：收敛性、1-minimal、负对照、稳定性。"""

from __future__ import annotations

import pytest

from shotplan.failure_minimize import ddmin, is_one_minimal, minimize_brief


class TestDdmin:
    def test_single_culprit_is_found(self):
        """三个组件只有一个是失败原因时，必须收敛到它。"""
        comps = ["a", "b", "c"]

        def test(subset):
            return "b" in subset

        red = ddmin(comps, test)
        assert list(red.components) == ["b"]
        assert red.converged is True
        assert is_one_minimal(red.components, test)
        assert red.test_calls > 0

    def test_two_required_components_both_kept(self):
        """两个组件必须同时在场才失败时，不能只留一个。"""
        comps = ["a", "b", "c", "d"]

        def test(subset):
            return "a" in subset and "c" in subset

        red = ddmin(comps, test)
        assert set(red.components) == {"a", "c"}
        assert is_one_minimal(red.components, test)

    def test_no_failure_returns_not_converged(self):
        """传入的并不是失败输入时必须显式说明，不能伪造一个最小集。"""
        red = ddmin(["a", "b"], lambda subset: False)
        assert red.converged is False
        assert red.test_calls == 1

    def test_empty_input(self):
        red = ddmin([], lambda subset: False)
        assert red.components == ()
        assert red.converged is True

    def test_order_is_preserved(self):
        """相对顺序保持稳定，报告才可复现。"""
        comps = ["z", "y", "x", "w"]

        def test(subset):
            return "y" in subset and "w" in subset

        red = ddmin(comps, test)
        assert list(red.components) == ["y", "w"]

    def test_history_records_reduction(self):
        red = ddmin(["a", "b", "c", "d"], lambda subset: "a" in subset)
        assert red.history, "至少发生一次归约才留下历史"
        assert all(before > after for before, after in red.history)

    def test_one_minimal_detects_non_minimal_set(self):
        """去掉单个组件仍失败时必须能被判为非最小。"""
        comps = ["a", "b"]
        assert not is_one_minimal(comps, lambda subset: "a" in subset)
        assert is_one_minimal(["a"], lambda subset: "a" in subset)


class TestMinimizeBrief:
    BASE = {
        "city": "xian", "date": "2026-10-04", "hours": 6.0,
        "budget_cny": 1500, "party_size": 1, "styles": ["tang"],
        "preferences": [], "must_include": [], "avoid": [],
    }
    FAIL = {
        "city": "beijing", "date": "2026-02-30", "hours": -1,
        "budget_cny": 10**12, "party_size": -5, "styles": ["bad"],
        "preferences": ["x"], "must_include": ["nope"], "avoid": ["no"],
    }

    def test_shrinks_to_single_responsible_field(self):
        def fails(brief):
            return brief["date"] == "2026-02-30"

        red, minimal = minimize_brief(self.FAIL, self.BASE, fails)
        assert list(red.components) == ["date"]
        assert minimal["date"] == "2026-02-30"
        assert minimal["city"] == "xian", "未保留字段必须回到基线"
        assert fails(minimal)

    def test_requires_present_fields(self):
        with pytest.raises(KeyError):
            minimize_brief({"a": 1}, {"b": 2}, lambda brief: True, fields=["a"])
