"""Agent：先决定「现在该做什么」，再去算。

现有流水线是一张**固定**的六段表（ADR 0013）：preflight → retrieve → generate →
parse → validate → repair。它算得对，但它不**决定**任何事——每一步的顺序是写死的。

一个 agent 与一条流水线的差别就在这里：面对同一句话，它可能选择

- **问**（缺的关键信息会让方案骨架不一样，比如没说几天、没说城市）；
- **先协商**（按这个预算/时长根本做不出可执行方案，生成只是浪费）；
- **直接做**（信息够了）；
- **交不出来时给替代方案**（做出来了但硬约束不通过，且修复用尽）。

这个模块把「选动作」抽出来，动作的实现全部复用已有能力（`brief.understand` /
`check_feasibility` / `negotiate` / `run_plan`）。它不重写流水线，只在它**上面**加一层决策，
并把每一次决策连同理由写进 trace——因为一个说不清自己为什么这么做的 agent，
和一个脚本没有区别。

默认决策器是规则的（确定性、可测）；`decide` 是一个纯函数，
换成模型只需要替换它，动作集与判定不变。
"""

from __future__ import annotations

import datetime as dt
import math
import time
from dataclasses import dataclass, field
from typing import Any

from .agents import PlanProvider
from .brief import Assumption, BriefUnderstanding, city_aliases, understand
from .domain.feasibility import check_feasibility
from .domain.models import PlanResult, RunTrace, as_float, as_str_list, as_text
from .evidence import evidence_ledger
from .knowledge.tools import KnowledgeTools, get_tools
from .negotiation import negotiate
from .pipeline import run_plan
from .tracing import TraceCollector

# 动作集。刻意很小：每多一个动作，就多一条要测的分支。
ACTIONS = ("ask", "negotiate", "plan", "deliver", "stop")

# 哪些字段「没说到」会让方案骨架变样。缺这些就猜，等于替客户做了决定。
CRITICAL_FIELDS = ("city", "hours")
# 这些字段可以安全推断：日期推到下个周末、预算取默认值，都不会改变方案的形状。
TOLERABLE_FIELDS = ("date", "budget_cny", "party_size", "styles")


@dataclass(frozen=True)
class Action:
    kind: str
    reason: str
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"action": self.kind, "reason": self.reason, "payload": self.payload}


@dataclass
class AgentRun:
    """一次 agent 运行：决策序列 + 最终结果。"""

    text: str = ""
    understanding: BriefUnderstanding | None = None
    actions: list[Action] = field(default_factory=list)
    result: PlanResult | None = None
    outcome: str = "incomplete"  # needs_input | infeasible | delivered | failed
    # 模型决策器的审计：提案了什么、被守卫改成了什么、为什么。
    audit: dict[str, Any] = field(default_factory=dict)
    questions: list[dict[str, str]] = field(default_factory=list)
    # 决策自己的 trace：说不清为什么这么做的 agent 和脚本没有区别，
    # 所以每一次选择都留下事件（pipeline 的 trace 是另一条，只覆盖生成之后）。
    trace: RunTrace | None = None
    # L7：把交付/停止的结论绑到规则与来源上，供证据回放核对。
    evidence: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "outcome": self.outcome,
            "actions": [a.to_dict() for a in self.actions],
            "questions": list(self.questions),
            "understanding": self.understanding.to_dict() if self.understanding else None,
            "audit": dict(self.audit),
            "result": self.result.to_dict() if self.result else None,
            "trace": self.trace.to_dict() if self.trace else None,
            "evidence": dict(self.evidence) if self.evidence else None,
        }


def _missing_critical(understanding: BriefUnderstanding) -> list[str]:
    """哪些关键字段是「猜的」而不是客户说的。

    `default` 与 `inferred` 都算猜；只有 `stated` 才算客户说的。
    """
    guessed = {a.field for a in understanding.assumptions if a.source != "stated"}
    return [name for name in CRITICAL_FIELDS if name in guessed]


def questions_for(missing: list[str], understanding: BriefUnderstanding) -> list[dict[str, str]]:
    """把「缺什么」翻成一句人话。问题必须能用一个短句回答。"""
    asked: list[dict[str, str]] = []
    for name in missing:
        if name == "city":
            asked.append({"field": "city", "ask": "去哪个城市拍？", "why": "城市决定地点与光线，猜错整份方案作废"})
        elif name == "hours":
            asked.append({"field": "hours", "ask": "大概几个小时？", "why": "时长决定能去几个地方，是排程的骨架"})
        else:  # pragma: no cover - 目前只有两个关键字段
            asked.append({"field": name, "ask": f"{name} 是多少？", "why": "没说到，但会影响可执行性"})
    if not asked and understanding.clarifications:
        # `brief.understand` 产出的释义用 question/why/suggestion 三个键，
        # 而这里的问题格式是 field/ask/why。两套键曾直接 extend 到一起，
        # 下游按 "ask" 取值就会 KeyError——统一在这里翻译。
        for item in understanding.clarifications:
            asked.append({
                "field": item.get("field", ""),
                "ask": item.get("ask") or item.get("question", ""),
                "why": item.get("why", ""),
            })
    return asked


def decide(
    understanding: BriefUnderstanding,
    *,
    tools: KnowledgeTools | None = None,
) -> Action:
    """规则的决策器：先看信息够不够，再看能不能做，最后才做。

    顺序是有理由的：先问再算，比先算再问便宜；先判可行再生成，比生成一份废方案便宜。
    这两条顺序正是 `docs/good` 里那套「判定在模型之外、且在生成之前」的落点。
    """
    kb = tools or get_tools()
    missing = _missing_critical(understanding)
    if missing:
        return Action(
            kind="ask",
            reason=f"关键信息是猜的：{', '.join(missing)}——猜错会让整份方案作废",
            payload={"missing": missing},
        )

    report = check_feasibility(understanding.request, kb)
    if not report.feasible:
        return Action(
            kind="negotiate",
            reason="按这个需求做不出可执行方案（生成只会浪费一次调用）",
            payload={"reasons": [item.code for item in report.reasons]},
        )
    return Action(kind="plan", reason="信息齐全且需求可行")


def decision_payload(understanding: BriefUnderstanding, text: str) -> dict[str, Any]:
    """What the model is allowed to see when it picks an action.

    It sees the parsed fields and which of them the user actually said, but not
    the feasibility limits — those are the parser's job to check, and handing
    them over would only measure arithmetic.
    """
    request = understanding.request
    return {
        "user_text": text,
        "fields": {
            "city": request.city,
            "date": request.date,
            "hours": request.hours,
            "budget_cny": request.budget_cny,
            "party_size": request.party_size,
            "styles": request.styles,
            "must_include": request.must_include,
            "avoid": request.avoid,
        },
        "sources": {a.field: a.source for a in understanding.assumptions},
        "critical_fields": list(CRITICAL_FIELDS),
    }


def decide_with_model(
    understanding: BriefUnderstanding,
    text: str,
    proposer: Any,
    *,
    tools: KnowledgeTools | None = None,
    deadline: float | None = None,
) -> tuple[Action, dict[str, Any]]:
    """Model proposes an action; the same guards the rule decider uses dispose of it.

    Returns the final action plus an audit record: what the model proposed, what
    the guards changed, and why. An override is not an error — it is the whole
    point of not letting the proposer execute.
    """
    kb = tools or get_tools()
    payload = decision_payload(understanding, text)
    try:
        proposed = proposer.decide_action(payload, deadline=deadline)
        raw = str(proposed.get("action") or "").strip()
        reason = str(proposed.get("reason") or "").strip()
    except Exception as exc:  # a provider failure must not become a decision
        rule = decide(understanding, tools=kb)
        return rule, {"model_action": None, "override": f"provider failed: {exc}"}

    audit: dict[str, Any] = {"model_action": raw, "model_reason": reason, "override": ""}
    if raw not in ACTIONS:
        audit["override"] = f"unknown action {raw!r}"
        return decide(understanding, tools=kb), audit

    missing = _missing_critical(understanding)
    report = check_feasibility(understanding.request, kb)

    # Guard 1: guessed critical fields must be asked about, whatever the model said.
    if missing and raw in ("plan", "deliver"):
        audit["override"] = f"缺关键字段 {', '.join(missing)}，改为 ask"
        return Action("ask", f"关键信息是猜的：{', '.join(missing)}", {"missing": missing}), audit
    # Guard 2: an infeasible brief must be negotiated, not planned.
    if not report.feasible and raw in ("plan", "deliver"):
        codes = [item.code for item in report.reasons]
        audit["override"] = f"不可行（{', '.join(codes)}），改为 negotiate"
        return Action("negotiate", "按这个需求做不出可执行方案", {"reasons": codes}), audit
    # Guard 3: don't ask when nothing is missing; don't negotiate when it is feasible.
    if raw == "ask" and not missing:
        audit["override"] = "没有缺关键字段，改为 plan"
        return Action("plan", "信息齐全，模型误判为需要追问"), audit
    if raw == "negotiate" and report.feasible:
        audit["override"] = "可行性检查通过，改为 plan"
        return Action("plan", "需求可行，模型误判为需要协商"), audit

    if raw == "ask":
        # ask 必须带上「缺什么」，否则下游无法生成追问，只能崩。
        return Action("ask", reason or "模型判断需要追问", {"missing": missing}), audit
    if raw == "negotiate":
        codes = [item.code for item in report.reasons]
        return Action("negotiate", reason or "模型判断不可行", {"reasons": codes}), audit
    return Action(raw, reason or "模型提案", {"model": True}), audit


# 哪些回答字段可以落进 PlanRequest。清单之外的键既进不了需求，也不该在假设里
# 冒充「客户说的」——旧实现会为任意键凭空补一条 stated 假设。
_ANSWER_FIELDS = (
    "city", "date", "hours", "budget_cny", "party_size",
    "styles", "preferences", "must_include", "avoid",
)


def _coerce_answer(name: str, raw: Any) -> tuple[bool, Any, str]:
    """把一条回答变成「需求里最终会持有的那个值」。

    返回 ``(usable, value, note)``。``usable=False`` 表示这个字段装不下这条回答
    （城市为空、时长是「六」这种读不成数的字），调用方应保留原来的猜测，而不是
    把 ``as_float`` 回退出来的默认值标成客户原话。``note`` 记录比较会藏起来的差异，
    目前只有 clamp：客户说 15 小时，单日上限只排得下 12。
    """
    if name == "city":
        text = as_text(raw).lower()
        return (True, text, "") if text else (False, None, "")
    if name == "date":
        text = as_text(raw)
        return (True, text, "") if text else (False, None, "")
    if name in ("hours", "budget_cny", "party_size"):
        number = as_float(raw, float("nan"))
        if not math.isfinite(number):
            return False, None, ""
        if name == "hours":
            value = max(1.0, min(number, 12.0))
            note = "" if value == number else f"客户说 {number:g} 小时，按可排的 {value:g} 小时计"
            return True, value, note
        integer = int(number)
        if name == "budget_cny":
            value = max(0, integer)
            note = "" if value == integer else f"客户说 {integer} 元，负数按 0 计"
            return True, value, note
        value = max(1, integer)
        note = "" if value == integer else f"客户说 {integer} 人，按 {value} 人计"
        return True, value, note
    items = as_str_list(raw)
    if not items:
        return False, None, ""
    if name in ("styles", "must_include", "avoid"):
        items = [item.lower() for item in items]
    return True, items, ""


def _resolve_city(value: str, tools: KnowledgeTools) -> str:
    """把「西安」「Xi'an」这类回答对回知识库里的城市 id；对不上就原样返回。"""
    if value in tools.city_ids():
        return value
    for city_id, names in city_aliases(tools).items():
        if value in {str(name).strip().lower() for name in names}:
            return city_id
    return value


def _apply_answers(
    understanding: BriefUnderstanding,
    answers: dict[str, Any],
    *,
    tools: KnowledgeTools | None = None,
) -> BriefUnderstanding:
    """把用户对追问的回答写回需求，并把这些字段从「猜的」改成「客户说的」。

    这是 agent 与表单的区别：追问之后它继续往下走，而不是把整段话重新解析一遍、
    再把客户刚说过的话再猜一次。

    写回的是**需求里真正生效的值**（已 clamp），假设清单与之保持一致：客户说 15
    小时而单日只排得下 12，trace 记 12 并在 note 里说明，不会留下一个「客户说 15」
    却按 12 排的自相矛盾。读不成数的回答不标 ``stated``——保留原来的猜测让 agent
    再问一次，否则一句「六」会被换成默认 6 小时并冒充客户原话。
    """
    if not answers:
        return understanding
    from dataclasses import replace as _replace

    applied: dict[str, Any] = {}
    notes: dict[str, str] = {}
    unusable: set[str] = set()
    for name, raw in answers.items():
        if name not in _ANSWER_FIELDS:
            continue
        usable, value, note = _coerce_answer(name, raw)
        if not usable:
            unusable.add(name)
            continue
        applied[name] = value
        if note:
            notes[name] = note
    if "city" in applied and tools is not None:
        applied["city"] = _resolve_city(applied["city"], tools)

    request = _replace(understanding.request, **applied).normalized() if applied else understanding.request
    assumptions: list[Assumption] = []
    seen: set[str] = set()
    for item in understanding.assumptions:
        seen.add(item.field)
        if item.field in applied:
            assumptions.append(Assumption(
                item.field, applied[item.field], "stated", 1.0,
                f"客户回答: {answers[item.field]}", notes.get(item.field, ""),
            ))
        elif item.field in unusable:
            hint = f"客户回答「{answers[item.field]}」读不出 {item.field}，仍按原来的猜测"
            assumptions.append(_replace(item, note=f"{item.note}；{hint}" if item.note else hint))
        else:
            assumptions.append(item)
    for name, value in applied.items():
        if name not in seen:
            assumptions.append(Assumption(
                name, value, "stated", 1.0, f"客户回答: {answers[name]}", notes.get(name, ""),
            ))
    return BriefUnderstanding(
        request=request, assumptions=assumptions,
        clarifications=[], raw_text=understanding.raw_text,
    )


def run_agent(
    text: str,
    *,
    answers: dict[str, Any] | None = None,
    provider: PlanProvider | None = None,
    tools: KnowledgeTools | None = None,
    today: dt.date | None = None,
    max_repairs: int = 1,
    decider: Any | None = None,
) -> AgentRun:
    """跑一次 agent：understand → 决策 → 行动 → 交付。

    ``answers`` 是「用户回答上一轮的追问」。给了就合并进需求再重新决策——
    agent 因此可以跨轮推进，而不是每次都从头猜。
    """
    kb = tools or get_tools()
    run = AgentRun(text=" ".join(str(text or "").split()))
    collector = TraceCollector(
        provider="agent",
        prompt_version="agent-rules-v1" if decider is None else "agent-model-v1",
    )
    collector.record("agent.understand", time.perf_counter())
    run.understanding = understand(run.text, today=today, tools=kb)
    if answers:
        run.understanding = _apply_answers(run.understanding, answers, tools=kb)

    def _finish(success: bool) -> AgentRun:
        run.trace = collector.finish(success=success)
        return run

    if decider is None:
        action = decide(run.understanding, tools=kb)
        audit: dict[str, Any] = {}
    else:
        action, audit = decide_with_model(
            run.understanding, run.text, decider, tools=kb
        )
        run.audit = audit
    run.actions.append(action)
    collector.record(
        f"agent.{action.kind}", time.perf_counter(),
        reason=action.reason, payload={k: v for k, v in action.payload.items() if k != "options"},
    )

    if action.kind == "ask":
        run.outcome = "needs_input"
        run.questions = questions_for(action.payload["missing"], run.understanding)
        return _finish(False)

    if action.kind == "negotiate":
        options = negotiate(run.understanding.request, tools=kb)
        run.actions[-1] = Action(
            kind="negotiate",
            reason=action.reason,
            payload={"reasons": action.payload["reasons"], "options": [o.to_dict() for o in options]},
        )
        collector.record(
            "agent.negotiate", time.perf_counter(),
            reason=run.actions[-1].reason, options=len(options),
        )
        run.outcome = "infeasible"
        return _finish(False)

    result = run_plan(
        run.understanding.request,
        provider=provider,
        tools=kb,
        max_repairs=max_repairs,
    )
    run.result = result
    if result.status == "infeasible":
        options = negotiate(run.understanding.request, tools=kb)
        run.actions.append(
            Action(
                kind="negotiate",
                reason="生成前的可行性判定在流水线里也拒绝了",
                payload={"options": [o.to_dict() for o in options]},
            )
        )
        collector.record(
            "agent.negotiate", time.perf_counter(),
            reason=run.actions[-1].reason, options=len(options),
        )
        run.outcome = "infeasible"
        return _finish(False)

    if result.validation.hard_pass:
        run.evidence = evidence_ledger(
            result, feasibility=check_feasibility(run.understanding.request, tools=kb)
        )
        run.actions.append(
            Action(
                kind="deliver",
                reason=f"硬约束全部通过，得分 {result.validation.score:.3f}",
                payload={"score": result.validation.score, "repairs": result.trace.repair_count},
            )
        )
        collector.record(
            "agent.deliver", time.perf_counter(),
            reason=run.actions[-1].reason, score=result.validation.score,
        )
        run.outcome = "delivered"
        return _finish(True)

    run.evidence = evidence_ledger(
        result, feasibility=check_feasibility(run.understanding.request, tools=kb)
    )
    run.actions.append(
        Action(
            kind="stop",
            reason="修复用尽仍不满足硬约束——交出去就是骗人",
            payload={"issues": [i.code for i in result.validation.hard_issues]},
        )
    )
    collector.record(
        "agent.stop", time.perf_counter(),
        reason=run.actions[-1].reason, issues=len(run.actions[-1].payload["issues"]),
    )
    run.outcome = "failed"
    return _finish(False)


def format_run(run: AgentRun) -> str:
    """人话版：它先决定了什么，然后做了什么。"""
    lines = ["", "agent 决策序列", "-" * 88]
    for index, action in enumerate(run.actions, 1):
        lines.append(f"  {index}. {action.kind:<9} {action.reason}")
        for key, value in action.payload.items():
            if key == "options":
                for option in value:
                    lines.append(f"       · {option.get('summary') or option.get('changes')}")
            elif key == "missing":
                continue
            else:
                lines.append(f"       {key}: {value}")
    lines.append("-" * 88)
    lines.append(f"  结果：{run.outcome}")
    for question in run.questions:
        lines.append(f"  需要你回答：{question['ask']}（{question['why']}）")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - CLI 薄壳
    import argparse

    parser = argparse.ArgumentParser(description="agent：先决定做什么")
    parser.add_argument("--text", required=True)
    parser.add_argument(
        "--answer", action="append", default=[],
        help="回答上一轮的追问，形如 hours=6 或 city=hangzhou；可重复",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    answers: dict[str, Any] = {}
    for item in args.answer:
        key, _, value = item.partition("=")
        answers[key.strip()] = float(value) if key.strip() == "hours" else (
            int(value) if key.strip() in ("budget_cny", "party_size") else value.strip()
        )
    run = run_agent(args.text, answers=answers)
    import json

    print(json.dumps(run.to_dict(), ensure_ascii=False, indent=2) if args.json else format_run(run))
    return 0 if run.outcome == "delivered" else 3


__all__ = ["ACTIONS", "Action", "AgentRun", "decide", "format_run", "run_agent"]
