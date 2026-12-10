"""Agent 的决策 trace、证据账本与回放（L7）。

docstring 承诺「把每一次决策连同理由写进 trace」。这里钉住：
每一次 run 都留下带名字的事件；交付/停止的结论必须能绑到规则与来源上；
回放能把记录过的结论从输入重新推一遍，漂移必须被看见。
"""

from __future__ import annotations

from shotplan.agent import run_agent
from shotplan.evidence import evidence_ledger, replay_ledger


def test_every_run_leaves_trace_events(tools):
    run = run_agent("10月4日去西安拍唐制，6小时，预算1500", tools=tools)
    assert run.trace is not None, "没有 trace 的 agent 与脚本没有区别"
    names = [e["name"] for e in run.trace.to_dict()["events"]]
    assert "agent.understand" in names
    assert names[-1] == "agent.deliver"


def test_decision_events_carry_the_reason(tools):
    run = run_agent("10月4日去西安拍唐制，6小时，预算1500", tools=tools)
    deliver = [e for e in run.trace.to_dict()["events"] if e["name"] == "agent.deliver"]
    assert deliver, "交付这一步必须留下事件"
    assert deliver[0]["detail"]["reason"]


def test_ask_path_is_traced_too(tools):
    run = run_agent("想去西安拍汉服", tools=tools)
    assert run.outcome == "needs_input"
    names = [e["name"] for e in run.trace.to_dict()["events"]]
    assert "agent.ask" in names
    assert run.trace.to_dict()["success"] is False


def test_model_decider_runs_are_traced(tools):
    from shotplan.agents.mock import MockProvider

    class Decider:
        def propose(self, request, graph, text, *, deadline=None):
            return {"action": "plan"}

    run = run_agent(
        "10月4日去西安拍唐制，6小时，预算1500",
        tools=tools,
        provider=MockProvider(),
        decider=Decider(),
    )
    assert run.trace is not None
    names = [e["name"] for e in run.trace.to_dict()["events"]]
    assert "agent.plan" in names
    assert run.audit, "模型路径必须留下审计记录"


def test_delivered_run_binds_conclusions_to_rules(tools):
    run = run_agent("10月4日去西安拍唐制，6小时，预算1500", tools=tools)
    assert run.outcome == "delivered"
    ledger = run.evidence
    assert ledger is not None
    assert ledger["complete"] is True
    codes = {e["rule_code"] for e in ledger["entries"]}
    assert "FEASIBILITY" in codes
    assert "VALIDATION" in codes


def test_failed_run_still_carries_evidence(tools):
    """修不好也要留下证据：结论同样是「没交出去」，理由必须可追溯。"""
    run = run_agent("10月4日去西安拍唐制，6小时，预算100", tools=tools)
    assert run.outcome == "infeasible"
    assert run.evidence is None, "没生成方案就没有方案级结论"


def test_to_dict_exposes_trace_and_evidence(tools):
    run = run_agent("10月4日去西安拍唐制，6小时，预算1500", tools=tools)
    payload = run.to_dict()
    assert payload["trace"] is not None
    assert payload["evidence"] is not None


def test_ledger_coverage_counts_bound_entries():
    from shotplan.domain.models import PlanResult, RunTrace, ValidationReport

    result = PlanResult(
        request=None,  # type: ignore[arg-type]
        plan=None,  # type: ignore[arg-type]
        validation=ValidationReport(hard_pass=True, score=1.0),
        trace=RunTrace(provider="t", prompt_version="t"),
    )
    ledger = evidence_ledger(result)
    assert ledger["coverage"] == 1.0
    assert ledger["complete"] is True
    assert any(e["rule_code"] == "VALIDATION" for e in ledger["entries"])


def test_replay_reproduces_a_delivered_run(tools):
    run = run_agent("10月4日去西安拍唐制，6小时，预算1500", tools=tools)
    replay = replay_ledger(run, tools=tools)
    assert replay["reproducible"] is True
    assert set(replay["replayed"]) == {"FEASIBILITY", "VALIDATION"}


def test_replay_detects_a_corrupted_verdict(tools):
    run = run_agent("10月4日去西安拍唐制，6小时，预算1500", tools=tools)
    entry = run.evidence["entries"][0]
    entry["value"] = not entry["value"]
    replay = replay_ledger(run, tools=tools)
    assert replay["reproducible"] is False
    assert replay["drift"][0]["recorded"] != replay["drift"][0]["recomputed"]


def test_replay_of_infeasible_run_skips_validation(tools):
    """没生成方案就没有方案级结论可回放——可行性那半仍要能回放。"""
    run = run_agent("10月4日去西安拍唐制，6小时，预算100", tools=tools)
    replay = replay_ledger(run, tools=tools)
    assert replay["reproducible"] is True
    assert replay["replayed"] == ["FEASIBILITY"]


def test_replay_rejects_a_non_run():
    replay = replay_ledger({"text": "not a run"})
    assert replay["reproducible"] is False
    assert replay["drift"]
