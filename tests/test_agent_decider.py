"""模型提案 + 守卫：提案可以错，最终动作不能错。

这些测试只喂假的 proposer，不联网：守卫是纯函数，必须在没有模型时也能验。
"""

from shotplan.agent import decide_with_model, decision_payload
from shotplan.brief import understand


class FakeProposer:
    def __init__(self, action, reason="because"):
        self.action = action
        self.reason = reason
        self.calls = 0
        self.payload = None

    def decide_action(self, payload, *, deadline=None):
        self.calls += 1
        self.payload = payload
        if isinstance(self.action, Exception):
            raise self.action
        return {"action": self.action, "reason": self.reason}


def _understanding(text, answers=None):
    from shotplan.agent import _apply_answers

    u = understand(text)
    return _apply_answers(u, answers or {})


def test_plan_proposal_is_overridden_when_a_critical_field_is_guessed():
    """「想拍汉服」没说城市和时长：模型想直接做，守卫必须改成问。"""
    u = _understanding("想拍汉服")
    action, audit = decide_with_model(u, "想拍汉服", FakeProposer("plan"))
    assert action.kind == "ask"
    assert "缺关键字段" in audit["override"]
    assert audit["model_action"] == "plan"


def test_plan_proposal_is_overridden_when_the_brief_is_infeasible():
    text = "10月4日去西安拍汉服，6小时，预算100"
    u = _understanding(text)
    action, audit = decide_with_model(u, text, FakeProposer("plan"))
    assert action.kind == "negotiate"
    assert "不可行" in audit["override"]


def test_negotiate_proposal_is_overridden_when_the_brief_is_feasible():
    text = "10月4日去西安拍汉服，6小时，预算1500"
    u = _understanding(text)
    action, audit = decide_with_model(u, text, FakeProposer("negotiate"))
    assert action.kind == "plan"
    assert "可行性检查通过" in audit["override"]


def test_ask_proposal_is_overridden_when_nothing_is_missing():
    text = "10月4日去西安拍汉服，6小时，预算1500"
    u = _understanding(text)
    action, audit = decide_with_model(u, text, FakeProposer("ask"))
    assert action.kind == "plan"
    assert "没有缺关键字段" in audit["override"]


def test_unknown_action_falls_back_to_the_rule_decider():
    text = "10月4日去西安拍汉服，6小时，预算1500"
    u = _understanding(text)
    action, audit = decide_with_model(u, text, FakeProposer("随便做点什么"))
    assert action.kind == "plan"
    assert "unknown action" in audit["override"]


def test_a_provider_failure_is_not_a_decision():
    text = "10月4日去西安拍汉服，6小时，预算1500"
    u = _understanding(text)
    action, audit = decide_with_model(u, text, FakeProposer(RuntimeError("502")))
    assert action.kind == "plan"  # 规则决策器的答案
    assert audit["model_action"] is None
    assert "provider failed" in audit["override"]


def test_the_payload_hides_the_feasibility_limits():
    """给模型看边界等于让它做算术，而算术是代码的活。"""
    u = _understanding("10月4日去西安拍汉服，6小时，预算100")
    payload = decision_payload(u, "10月4日去西安拍汉服，6小时，预算100")
    text = str(payload)
    for forbidden in ("min_budget", "min_feasible_hours", "350", "1.5"):
        assert forbidden not in text
    assert payload["sources"]["budget_cny"] == "stated"


def test_a_model_ask_carries_what_is_missing():
    """模型选 ask 时，payload 必须能直接喂给追问生成器。"""
    u = _understanding("想拍汉服")
    action, _ = decide_with_model(u, "想拍汉服", FakeProposer("ask"))
    assert action.kind == "ask"
    assert action.payload["missing"]


def test_the_stop_case_points_at_real_failures():
    """A15 的理由引用了真实模型的 C28/C62。这个断言让引用不能悄悄过期。

    真实模型那批 80 例里，这两条都是「生成成功、修 1 次仍不合格」——
    也就是生产里必须走到 stop 的情形。若有人重跑并覆盖存档导致事实变了，
    这里会失败，逼着一起改文档，而不是让一句话默默变成传说。
    """
    import json
    from pathlib import Path

    archive = Path(__file__).resolve().parents[1] / "evals" / "real-model-replication.json"
    data = json.loads(archive.read_text(encoding="utf-8"))
    rows = {row["id"]: row for row in data["per_case"]}
    for case_id in ("C28", "C62"):
        assert case_id in rows, f"{case_id} 不在这批存档里，A15 的引用需要更新"
        assert rows[case_id]["hard_pass"] is False
        assert rows[case_id]["status"] == "ok"
        assert rows[case_id]["repairs"] >= 1
