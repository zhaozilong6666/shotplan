"""Travel-specific conflicts the generic field checker cannot see.

Example: a budget of 200 CNY is a valid integer, but no executable Xi'an plan
can be built for it. The graph is materialised into a PlanRequest and handed to
the existing feasibility engine; this keeps one definition of "impossible".
"""

from __future__ import annotations

from ..domain.feasibility import check_feasibility
from ..domain.models import PlanRequest
from ..knowledge.tools import KnowledgeTools, get_tools
from .conflicts import Conflict, find_conflicts
from .constraints import ConstraintGraph
from .render import request_from_graph

FIELD_BY_CODE = {
    "UNSUPPORTED_CITY": ("city",),
    "BUDGET_BELOW_MINIMUM": ("budget_cny",),
    "TIME_BELOW_MINIMUM": ("hours",),
    "TIME_BELOW_DEADLINE": ("preferences",),
    "STYLE_UNAVAILABLE": ("styles",),
    "LOCATION_UNAVAILABLE": ("must_include",),
    "MUST_INCLUDE_UNAVAILABLE": ("must_include",),
}


def find_travel_conflicts(
    graph: ConstraintGraph,
    tools: KnowledgeTools | None = None,
    base: PlanRequest | None = None,
) -> list[Conflict]:
    """Generic conflicts plus feasibility conflicts, deduplicated by code."""
    kb = tools or get_tools()
    conflicts = list(find_conflicts(graph))
    request = request_from_graph(graph, base or PlanRequest())
    report = check_feasibility(request, kb)
    seen = {item.code for item in conflicts}
    for reason in report.reasons:
        code = f"FEASIBILITY_{reason.code}"
        if code in seen:
            continue
        seen.add(code)
        conflicts.append(
            Conflict(
                code,
                reason.message,
                FIELD_BY_CODE.get(reason.code, ("request",)),
            )
        )
    return conflicts
