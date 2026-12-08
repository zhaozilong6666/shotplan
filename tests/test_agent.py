"""Agent 与流水线的差别：它会**选择**先做什么，并且选择要能被检查。

这里钉的不是「排得好不好」，而是决策本身：

1. 关键信息是猜的 → 先问，不生成；
2. 需求不可行 → 先协商，不生成；
3. 信息齐全且可行 → 才去做；
4. 做完不通过 → 停下来，不交出去；
5. 追问之后继续走，而不是从头再猜一遍。
"""

from __future__ import annotations

import pytest

from shotplan.agent import ACTIONS, decide, run_agent
from shotplan.brief import understand
from shotplan.knowledge.tools import get_tools


def test_actions_are_a_small_closed_set():
    """动作集要小：每多一个动作就多一条要测的分支。"""
    assert ACTIONS == ("ask", "negotiate", "plan", "deliver", "stop")


def test_missing_duration_is_asked_not_guessed(tools):
    understanding = understand("想去西安拍汉服", tools=tools)
    action = decide(understanding, tools=tools)
    assert action.kind == "ask"
    assert "hours" in action.payload["missing"]


def test_missing_city_is_asked_not_defaulted(tools):
    """默认城市是 to-do，不是答案：猜错整份方案作废。"""
    understanding = understand("想拍汉服，6 小时", tools=tools)
    action = decide(understanding, tools=tools)
    assert action.kind == "ask"
    assert "city" in action.payload["missing"]


def test_complete_brief_goes_straight_to_planning(tools):
    understanding = understand("10月4日去西安拍唐制，6小时，预算1500", tools=tools)
    action = decide(understanding, tools=tools)
    assert action.kind == "plan"


def test_infeasible_brief_is_negotiated_not_generated(tools):
    run = run_agent("10月4日去西安拍汉服，6小时，预算100", tools=tools)
    assert run.outcome == "infeasible"
    assert run.result is None, "不可行时不该调用生成"
    assert [a.kind for a in run.actions] == ["negotiate"]
    assert run.actions[0].payload["options"], "协商必须给出可执行的替代方案"


def test_answer_closes_the_loop(tools):
    first = run_agent("想去西安拍汉服", tools=tools)
    assert first.outcome == "needs_input"
    second = run_agent("想去西安拍汉服", answers={"hours": 6}, tools=tools)
    assert second.outcome == "delivered"
    assert [a.kind for a in second.actions] == ["plan", "deliver"]


def test_answers_mark_fields_as_stated(tools):
    run = run_agent("想去西安拍汉服", answers={"hours": 6}, tools=tools)
    assert run.understanding is not None
    hours = [a for a in run.understanding.assumptions if a.field == "hours"]
    assert hours and hours[0].source == "stated"


def test_every_run_records_why(tools):
    """一个说不清自己为什么这么做的 agent，和脚本没区别。"""
    for text in ("想去西安拍汉服", "10月4日去西安拍唐制，6小时，预算1500", "6小时预算100"):
        run = run_agent(text, tools=tools)
        assert run.actions
        for action in run.actions:
            assert action.reason.strip(), (text, action.kind)


@pytest.mark.parametrize("text", ["", "   ", "随便", "asdfgh"])
def test_junk_input_never_crashes(text, tools):
    run = run_agent(text, tools=tools)
    assert run.outcome in ("needs_input", "infeasible", "delivered", "failed")
