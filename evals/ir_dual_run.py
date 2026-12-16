"""Dual-run the six IR rules against the existing travel validator.

This is the P1 safety net. It does not change production behaviour; it fails
when the adapter or the IR rules disagree with the referee on the 80-case
offline suite.
"""

from __future__ import annotations

import argparse

from evals.run_eval import load_cases
from shotplan.agents import MockProvider
from shotplan.domain.models import PlanRequest
from shotplan.ir.rules import validate_ir
from shotplan.ir.travel import to_ir, to_plan
from shotplan.knowledge.tools import get_tools
from shotplan.pipeline import run_plan

CODES = {
    "TIME_OVERLAP", "MAKEUP_ORDER", "TRANSFER_BUFFER",
    "BUDGET_EXCEEDED", "MISSING_REQUIRED_LOCATION", "UNKNOWN_SOURCE_REF",
}


def known_refs() -> set[str]:
    tools = get_tools()
    refs = {f"locations.json#{location}" for city in tools.city_ids() for location in tools.location_ids(city)}
    refs |= {f"styles.json#{style['id']}" for style in tools.styles() if style.get("id")}
    return refs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.parse_args(argv)
    cases = load_cases()
    provider = MockProvider(mode="good")
    refs = known_refs()
    mismatches: list[str] = []
    round_trip_failures: list[str] = []
    compared = 0
    for case in cases:
        result = run_plan(
            PlanRequest.from_dict(case["request"]), provider=provider, max_repairs=1
        )
        if result.status != "ok" or not result.plan.slots:
            continue
        old = {issue.code for issue in result.validation.issues if issue.severity == "hard"} & CODES
        ir = to_ir(result.plan, result.request)
        new = {issue.code for issue in validate_ir(ir, refs).issues if issue.severity == "hard"} & CODES
        compared += 1
        if old != new:
            mismatches.append(f"{case['id']}: old={sorted(old)} new={sorted(new)}")
        rebuilt = to_plan(ir).to_dict()
        original = result.plan.to_dict()
        if rebuilt != original:
            fields = sorted(key for key in original if original[key] != rebuilt.get(key))
            round_trip_failures.append(f"{case['id']}: fields={fields}")
    print(f"ir dual-run: {compared} plans, {len(mismatches)} mismatches")
    for line in mismatches:
        print("  " + line)
    # Round-trip is the whole point of an adapter: if `to_plan(to_ir(p)) != p`
    # the IR is not carrying the plan, it is approximating it. The first run of
    # this check found 69/69 plans failing on `source_refs` order alone, while
    # the rule comparison above stayed green -- the rules never look at order.
    print(f"ir round-trip: {compared} plans, {len(round_trip_failures)} not identical")
    for line in round_trip_failures:
        print("  " + line)
    return 0 if not mismatches and not round_trip_failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
