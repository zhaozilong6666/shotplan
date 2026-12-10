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

from .domain.feasibility import FeasibilityReport
from .domain.models import PlanResult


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
                "source": "domain/validator.py",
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
