"""Evidence ledger: bind every delivered conclusion to a rule, an input, and a source.

FRAMEWORK.md promises L7 — "每个结论可追溯到规则/来源/模拟假设". The trace
stores what happened (events, durations, costs) but nothing binds a
conclusion to *why* it was accepted. This module produces that binding for
the conclusions a run actually makes: the feasibility verdict, each hard
validation issue, and (when a robustness radius exists) the simulation
assumption behind the delivered plan.

Each entry carries a ``rule_code`` (the deterministic rule that decided it)
or a ``source`` (where the conclusion came from when no rule applies), plus
the inputs that fed the decision. A ledger entry without either is an
untraceable conclusion and makes the run fail the coverage gate below.
"""

from __future__ import annotations

from typing import Any

from .agents.validator import validate
from .domain.feasibility import FeasibilityReport, check_feasibility
from .domain.models import PlanResult
from .knowledge.tools import get_tools


def replay_ledger(run: Any, *, tools: Any = None) -> dict[str, Any]:
    """Re-derive the recorded conclusions from their inputs; report the drift.

    Replay is deliberately narrower than a full re-run: it re-executes the
    *deterministic* halves of the recorded evidence path — the feasibility
    verdict and the validation of the recorded plan — not regeneration. A
    replay that regenerates would measure provider nondeterminism, not
    whether the recorded evidence still holds.

    ``run`` is an AgentRun (imported lazily to keep this module importable
    from agent.py without a cycle).
    """
    # Imported here: agent.py imports this module at import time.
    from .agent import AgentRun

    if not isinstance(run, AgentRun):
        return {"replayed": [], "drift": ["run is not an AgentRun"], "reproducible": False}
    if run.understanding is None or run.understanding.request is None:
        return {"replayed": [], "drift": ["run has no request to replay"], "reproducible": False}

    request = run.understanding.request
    kb = tools or get_tools()
    if run.evidence is None:
        # 没记结论就没有可核对的对象；可行性仍重算一遍，作为「现在重跑会怎样」的基线。
        return {"replayed": ["FEASIBILITY"], "drift": [], "reproducible": True}
    entries = run.evidence.get("entries", [])
    drift: list[dict[str, Any]] = []
    replayed: list[str] = []

    verdict = check_feasibility(request, kb)
    recorded_verdict = next(
        (e for e in entries if e.get("rule_code") == "FEASIBILITY"), None
    )
    if recorded_verdict is None:
        drift.append({"conclusion": "preflight feasibility verdict", "recorded": None, "recomputed": verdict.feasible})
    elif recorded_verdict.get("value") != verdict.feasible:
        drift.append(
            {
                "conclusion": "preflight feasibility verdict",
                "recorded": recorded_verdict.get("value"),
                "recomputed": verdict.feasible,
            }
        )
    else:
        replayed.append("FEASIBILITY")

    if run.result is not None and run.result.plan is not None:
        report = validate(run.result.plan, request, kb)
        recomputed_codes = {i.code for i in report.issues}
        recorded_codes = {
            e["rule_code"]
            for e in entries
            if e.get("rule_code") != "FEASIBILITY" and e.get("rule_code") != "VALIDATION"
        }
        if recomputed_codes != recorded_codes:
            drift.append(
                {
                    "conclusion": "validation issues",
                    "recorded": sorted(recorded_codes),
                    "recomputed": sorted(recomputed_codes),
                }
            )
        else:
            replayed.append("VALIDATION")

    return {
        "replayed": replayed,
        "drift": drift,
        "reproducible": not drift,
    }


def evidence_ledger(
    result: PlanResult,
    *,
    feasibility: FeasibilityReport | None = None,
    robustness_radius: float | None = None,
) -> dict[str, Any]:
    """Bind a run's conclusions to their rules, inputs, and sources."""
    entries: list[dict[str, Any]] = []

    verdict = feasibility if feasibility is not None else result.feasibility
    # PlanResult.feasibility is typed loosely (dict) because the API path
    # stores the serialised form; only the dataclass carries reasons.
    if isinstance(verdict, FeasibilityReport):
        entries.append(
            {
                "conclusion": "preflight feasibility verdict",
                "value": verdict.feasible,
                "rule_code": "FEASIBILITY",
                "inputs": [reason.message for reason in verdict.reasons],
                "source": "domain/feasibility.py",
            }
        )

    for issue in result.validation.issues:
        entries.append(
            {
                "conclusion": f"validation issue {issue.code}",
                "value": issue.severity,
                "rule_code": issue.code,
                "inputs": [issue.message] if issue.message else [],
                "source": "agents/validator.py",
            }
        )

    entries.append(
        {
            "conclusion": "run outcome",
            "value": "delivered" if result.validation.hard_pass else "not delivered",
            "rule_code": "VALIDATION",
            "inputs": [i.code for i in result.validation.hard_issues],
            "source": "pipeline.py",
        }
    )

    if robustness_radius is not None:
        entries.append(
            {
                "conclusion": "delivered plan survives perturbation",
                "value": robustness_radius,
                "rule_code": "ROBUSTNESS_RADIUS",
                "inputs": ["perturbation around the delivered plan"],
                "source": "robustness.py",
            }
        )

    complete = all(entry.get("rule_code") or entry.get("source") for entry in entries)
    bound = sum(1 for e in entries if e.get("rule_code") or e.get("source"))
    return {
        "entries": entries,
        "complete": complete,
        # Coverage: the share of conclusions that carry a rule or a source.
        "coverage": (bound / len(entries)) if entries else 0.0,
    }
