"""A/B the old fast path against provider -> proposal -> compiler -> graph."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from shotplan.domain.models import PlanRequest
from shotplan.followup import apply_followup
from shotplan.ir.agent import RuleProposalProvider, apply_compiled_turn
from shotplan.ir.constraints import ConstraintGraph
from shotplan.ir.travel import constraints_from_request

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "evals" / "multi_turn" / "p1_sealed_60_v2.jsonl"


def _old(case, initial):
    request = initial
    recognized = True
    for turn in case["turns"][1:]:
        result = apply_followup(request, turn["say"])
        request, recognized = result.request, result.recognized
    return request, recognized


def _compiled(case, initial):
    graph = ConstraintGraph(constraints=constraints_from_request(initial))
    request = initial
    recognized = False
    for turn in case["turns"][1:]:
        result = apply_compiled_turn(RuleProposalProvider(), graph, request, turn["say"])
        graph, request, recognized = result.graph, result.request, result.recognized
    return request, recognized


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, default=CASES)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    rows = [json.loads(line) for line in args.cases.read_text(encoding="utf-8").splitlines() if line.strip()]
    drift = []
    for case in rows:
        initial = PlanRequest(**case["turns"][0]["request"]).normalized()
        old, old_recognized = _old(case, initial)
        new, new_recognized = _compiled(case, initial)
        old_dict, new_dict = old.to_dict(), new.to_dict()
        old_dict.pop("request_id", None)
        new_dict.pop("request_id", None)
        if old_dict != new_dict or old_recognized != new_recognized:
            drift.append(case["id"])
    print(f"compiler dual-run: {len(rows)} cases, {len(drift)} path drift")
    for case_id in drift[:10]:
        print(f"  drift {case_id}")
    return 0 if not drift else 1


if __name__ == "__main__":
    raise SystemExit(main())
