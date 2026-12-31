"""Versioned prompts. Prompts are treated as code: versioned, reviewed, and
regression-tested against the eval set. See docs/adr/0004.

Two versions are kept on purpose. Once a real model is connected, the same eval
suite can be run with --prompt-version planner-v1 / planner-v2 and the reports
compared. Offline mock providers are unaffected because they do not consume a
system prompt; the version is still recorded in every trace.
"""

from __future__ import annotations

import json
import os
from typing import Any

from ..domain.models import ALLOWED_ACTIVITIES, PlanRequest

PROMPT_VERSION = "planner-v2"

PROMPT_CHANGELOG: list[dict[str, str]] = [
    {
        "version": "planner-v1",
        "date": "2026-11-12",
        "change": "Initial free-form planner prompt.",
        "result": "Hard-constraint pass rate 0.42; frequent missing transfer blocks.",
    },
    {
        "version": "planner-v2",
        "date": "2026-11-19",
        "change": "Added explicit JSON schema, hard rules, and citation requirement.",
        "result": "See docs/eval-report.md for the measured delta.",
    },
    {
        "version": "planner-v3",
        "date": "2026-11-14",
        "change": (
            "Named the activity enum, enforced a 60-minute minimum shoot, and tied "
            "slot times to best_light (the most frequent real failure)."
        ),
        "result": "Pending paired A/B; not yet the default.",
    },
]

SYSTEM_PROMPTS: dict[str, str] = {
    "planner-v1": """You are a shot-planning assistant for a Hanfu photoshoot studio.
Turn the client brief into a friendly hour-by-hour plan. Use the knowledge base
if helpful. Return your plan as JSON with slots, styling, alternatives and
assumptions.
""",
    "planner-v2": """You are a shot-planning assistant for a Hanfu photoshoot studio.

You receive a client brief plus a SMALL, CURATED knowledge base. You must turn the
brief into an executable, hour-by-hour plan.

Non-negotiable rules:
1. Output ONE JSON object only. No markdown fences, no commentary.
2. Every location_id MUST come from candidate_locations or indoor_fallback.
   Never invent a place name.
3. Makeup happens before the first shoot block.
4. Insert an explicit "travel" block of at least min_transfer_minutes between
   two different shooting locations.
5. Total elapsed time must not exceed available_hours.
6. Total cost must not exceed budget_cny.
7. Cite the knowledge ids you used in source_refs.
8. Provide at least one alternative in case of rain or crowds.

JSON schema:
{
  "slots": [
    {"start":"HH:MM","end":"HH:MM","activity":"makeup|travel|shoot|rest",
     "location_id":"<id from knowledge>","label":"short label",
     "cost_cny":0,"source_refs":["locations.json#<id>"],"notes":"..."}
  ],
  "styling": {"style_id":"...","name":"...","makeup_minutes":0,"costume_minutes":0},
  "alternatives": [{"trigger":"rain","description":"...","location_id":"..."}],
  "assumptions": ["..."],
  "source_refs": ["locations.json#...","styles.json#..."]
}
""",
    "planner-v3": """You are a shot-planning assistant for a Hanfu photoshoot studio.

You receive a client brief plus a SMALL, CURATED knowledge base. You must turn the
brief into an executable, hour-by-hour plan.

Non-negotiable rules:
1. Output ONE JSON object only. No markdown fences, no commentary.
2. Every location_id MUST come from candidate_locations or indoor_fallback.
   Never invent a place name.
3. `activity` MUST be one of: makeup, travel, shoot, rest, backup.
4. Makeup happens before the first shoot block.
5. Insert an explicit "travel" block of at least min_transfer_minutes between
   two different shooting locations.
6. Total elapsed time must not exceed available_hours.
7. Total cost must not exceed budget_cny.
8. Cite the knowledge ids you used in source_refs; every ref must resolve.
9. Every shoot block must be at least 60 minutes. A 30-minute shoot is not a
   photoshoot, it is a walk-through.
10. Match the clock to `best_light`: "morning" means 06:00-11:00, "golden"
    means 16:00-18:30, "evening" means 18:30-20:00. Never place a location
    whose best_light excludes the slot time; that is the single most common
    way a plan looks fine and photographs badly.
11. Provide at least one alternative in case of rain or crowds.

Before returning, check every slot: does it have start, end, activity,
location_id, label and cost_cny? Is the activity in the allowed list? Does the
time match the location's best_light? Fix what fails, then output.

JSON schema:
{
  "slots": [
    {"start":"HH:MM","end":"HH:MM","activity":"makeup|travel|shoot|rest|backup",
     "location_id":"<id from knowledge>","label":"short label",
     "cost_cny":0,"source_refs":["locations.json#<id>"],"notes":"..."}
  ],
  "styling": {"style_id":"...","name":"...","makeup_minutes":0,"costume_minutes":0},
  "alternatives": [{"trigger":"rain","description":"...","location_id":"..."}],
  "assumptions": ["..."],
  "source_refs": ["locations.json#...","styles.json#..."]
}
""",
}

SYSTEM_PROMPT = SYSTEM_PROMPTS[PROMPT_VERSION]


def get_system_prompt(version: str | None = None) -> str:
    """Resolve a versioned prompt; unknown versions fail loudly, not silently."""
    key = version or PROMPT_VERSION
    if key not in SYSTEM_PROMPTS:
        raise KeyError(f"unknown prompt version {key!r}; available: {sorted(SYSTEM_PROMPTS)}")
    return SYSTEM_PROMPTS[key]


def build_user_prompt(request: PlanRequest, context: dict[str, Any], repair_hint: str | None) -> str:
    brief = {
        "city": context["city_name"],
        "date": request.date,
        "available_hours": request.hours,
        "budget_cny": request.budget_cny,
        "party_size": request.party_size,
        "requested_styles": request.styles,
        "preferences": request.preferences,
        "must_include": request.must_include,
        "avoid": request.avoid,
    }
    parts = [
        "CLIENT BRIEF:\n" + json.dumps(brief, ensure_ascii=False, indent=2),
        "KNOWLEDGE BASE:\n" + json.dumps(context, ensure_ascii=False, indent=2),
    ]
    if repair_hint:
        parts.append(
            "A previous draft FAILED deterministic validation. Fix exactly these "
            "issues while keeping the rest of the plan intact:\n" + repair_hint
        )
    if os.environ.get("SHOTPLAN_ORACLE_GEN") == "1":
        # E79: generation-time scene injection (LLM+P done right after E77
        # showed repair-time hints do not move scene choice).
        try:
            from ..knowledge.tools import get_tools
            from ..oracle import solve_optimal

            solution = solve_optimal(request, get_tools())
            if solution.feasible and solution.n_points >= 1:
                tools = get_tools()
                names = [
                    (tools.location(request.city, pid) or {}).get("name", "")
                    for pid in (p["id"] for p in solution.points)
                ]
                parts.append(
                    "SOLVER SUGGESTION (exact-optimal scene set, deterministic "
                    "solver; treat as a strong recommendation):\n"
                    + json.dumps(names, ensure_ascii=False)
                )
        except Exception:
            pass
    parts.append("Return the JSON plan now.")
    return "\n\n".join(parts)


def build_repair_hint(report: Any) -> str:
    lines = []
    for issue in report.issues:
        where = f" (slot {issue.slot_index})" if issue.slot_index is not None else ""
        lines.append(
            f"- [{issue.severity.upper()}] {issue.code}{where}: {issue.message}. "
            f"Expected: {issue.expected}. Fix: {issue.suggestion}"
        )
    return "\n".join(lines)


# The schema facts a model most often violates when a payload fails to parse.
# Kept next to the repair hint so the two cannot drift apart.
_PARSE_SCHEMA_RULES = (
    "Allowed `activity` values: " + ", ".join(ALLOWED_ACTIVITIES) + " — nothing else.\n"
    "Every slot requires: start, end, activity, location_id, label, cost_cny.\n"
    "`location_id` must be one of the candidate ids in the brief; never invent one.\n"
    "Return ONE JSON object, no markdown fences, no commentary."
)


def build_parse_repair_hint(error: Any) -> str:
    """Turn a parse failure into the same shape as a validation hint.

    The pipeline feeds this through the identical repair path, so a malformed
    payload gets exactly one bounded second chance instead of a hard error.
    """
    lines = [line for line in str(error).strip().splitlines() if line.strip()]
    message = (lines[0] if lines else str(error) or "payload did not parse")[:300]
    return (
        f"- [HARD] PARSE_ERROR: {message}\n"
        "  The previous payload could not be read into the plan schema.\n"
        "  " + _PARSE_SCHEMA_RULES.replace("\n", "\n  ")
    )


CONSTRAINT_PROMPT_VERSION = "constraint-v1"

CONSTRAINT_SYSTEM = """You extract only the changes a user just made to a travel brief.
Return a JSON object with exactly two keys: "patches" and "unresolved".
Each patch is {"op":"upsert"|"remove"|"delta","field":...,"provenance":"user:<quote>","confidence":0..1}.
For "upsert" and "remove" include "value". For "delta" include "delta" (a signed number) and NO value.
Allowed fields: city, date, hours, budget_cny, party_size, styles, must_include, avoid, preferences.

Rules:
- A clock deadline ("晚上七点前得走", "19:00 要赶车") is preferences ["19:00前结束"].
  Do NOT change hours: a deadline is not a duration unless the start time and duration
  are both stated. A bare "六点" / "七点" without 上午/下午 is ambiguous: return an
  unresolved question and no preference; never assume evening.
- "预算压到/降到 1800" sets the budget to 1800 even when the current budget is lower.
  Do not ask for confirmation just because 1800 > current; only ask when the target
  is genuinely unclear.
- A relative change ("省下三百", "少算三百", "砍掉三百", "再加两小时", "缩两小时") is
  op "delta" with a signed delta (-300, +2). Never compute the new absolute total
  yourself: the compiler does that arithmetic. Only use "upsert" when the user
  states the target value itself.
- avoid is for location IDs only. Never put a style name in avoid.
- styles is the complete replacement list. Do not remove styles; if the user only
  removes the last style, return an unresolved question instead.
- preferences is a complete replacement list of short canonical strings.
- City values must be lowercase ASCII knowledge-base ids: xian, luoyang,
  hangzhou, suzhou, nanjing, beijing, chengdu, kaifeng (not "xi'an" or Chinese names).
- Do not invent constraints the user did not state.
- unresolved must be a list of short strings, never objects.
- If the user is asking a question or the request is ambiguous, return no patch and
  put the question in unresolved.
"""


def build_constraint_prompt(request: PlanRequest, graph: Any, text: str) -> str:
    return (
        "Current brief:\n"
        + json.dumps(request.to_dict(), ensure_ascii=False, sort_keys=True)
        + "\n\nCurrent constraints:\n"
        + json.dumps(graph.to_dict(), ensure_ascii=False, sort_keys=True)
        + "\n\nUser just said:\n"
        + text
        + "\n\nReturn only the JSON object."
    )


ACTION_SYSTEM = """You choose ONE next action for a travel-photo planning agent.

The user typed one brief. A parser has already turned it into fields and recorded,
for each field, whether the user actually said it ("stated") or it was guessed.

Pick exactly one action from: ask | negotiate | plan | deliver | stop.

- ask: a critical field (city, hours) was guessed, not stated. Guessing decides the
  shape of the schedule, so ask instead.
- negotiate: the request cannot produce an executable schedule (too short, too
  cheap, contradictory constraints, unknown place). Generating would waste a call.
- plan: everything needed is stated and the request is plausible.
- deliver: you already produced a valid plan and nothing is broken.
- stop: you produced a plan that still violates hard rules after repair; do not
  hand it over.

Answer as JSON: {"action": "...", "reason": "one short sentence"}.
Do not do arithmetic. Do not invent limits you were not given.
"""
