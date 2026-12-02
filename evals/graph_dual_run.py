"""Replay the 60 sealed conversations through the graph path.

The old parser still proposes each turn. The graph is responsible for carrying
the state and materialising the final request. This check fails if the graph
path drifts from the old fast path or from the registered expectations.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from shotplan.domain.models import PlanRequest
from shotplan.followup import apply_followup
from shotplan.followup_graph import replay_graph

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "evals" / "multi_turn" / "p1_sealed_60_v2.jsonl"


def old_final(case: dict) -> tuple[PlanRequest, bool]:
    request = PlanRequest(**case["turns"][0]["request"]).normalized()
    recognized = True
    for turn in case["turns"][1:]:
        result = apply_followup(request, turn["say"])
        request = result.request
        recognized = result.recognized
    return request, recognized


def matches(case: dict, request: PlanRequest, recognized: bool) -> list[str]:
    mismatches = []
    for key, want in case["expect"].items():
        if key == "preferences_contains":
            if want not in request.preferences:
                mismatches.append(f"preferences missing {want!r}")
            continue
        got = getattr(request, key, None)
        if isinstance(got, list) or isinstance(want, list):
            if list(got or []) != list(want):
                mismatches.append(f"{key}: want {want}, got {got}")
        elif got != want:
            mismatches.append(f"{key}: want {want}, got {got}")
    if recognized != bool(case.get("expect_recognized", True)):
        mismatches.append("last recognized state differs")
    return mismatches


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, default=CASES)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    rows = [json.loads(line) for line in args.cases.read_text(encoding="utf-8").splitlines() if line.strip()]
    drift = []
    failures = []
    for case in rows:
        initial = PlanRequest(**case["turns"][0]["request"]).normalized()
        graph_result = replay_graph(initial, [turn["say"] for turn in case["turns"][1:]])
        fast, fast_recognized = old_final(case)
        graph_dict = graph_result.request.to_dict()
        fast_dict = fast.to_dict()
        graph_dict.pop("request_id", None)
        fast_dict.pop("request_id", None)
        if graph_dict != fast_dict or graph_result.followup.recognized != fast_recognized:
            drift.append(case["id"])
            continue
        bad = matches(case, graph_result.request, graph_result.followup.recognized)
        if bad:
            failures.append((case["id"], bad))
    print(f"graph dual-run: {len(rows)} cases, {len(drift)} path drift, {len(failures)} expectation failures")
    for case_id in drift[:10]:
        print(f"  drift {case_id}")
    for case_id, bad in failures[:10]:
        print(f"  fail {case_id}: {bad}")
    return 0 if not drift else 1


if __name__ == "__main__":
    raise SystemExit(main())
