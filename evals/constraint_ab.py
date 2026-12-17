"""Paired A/B: keyword follow-up vs provider proposal -> compiler.

This is intentionally separate from CI when `--provider openai` is used: a real
model costs money and time. The default `rule` provider is offline and only
proves the harness and compiler path; it is not evidence about a model.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

from shotplan.agents.openai_compatible import OpenAICompatibleProvider
from shotplan.config import get_settings
from shotplan.domain.models import PlanRequest
from shotplan.followup import apply_followup
from shotplan.ir.agent import OpenAIProposalProvider, RuleProposalProvider, apply_compiled_turn
from shotplan.ir.constraints import ConstraintGraph
from shotplan.ir.travel import constraints_from_request

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CASES = ROOT / "evals" / "multi_turn" / "p1_sealed_60_v2.jsonl"


def _expected(case: dict, request: PlanRequest, recognized: bool) -> bool:
    for key, want in case["expect"].items():
        if key == "preferences_contains":
            if want not in request.preferences:
                return False
        else:
            got = getattr(request, key, None)
            if isinstance(got, list) or isinstance(want, list):
                if list(got or []) != list(want):
                    return False
            elif got != want:
                return False
    return recognized == bool(case.get("expect_recognized", True))


def _old(case: dict) -> tuple[PlanRequest, bool]:
    request = PlanRequest(**case["turns"][0]["request"]).normalized()
    recognized = True
    for turn in case["turns"][1:]:
        result = apply_followup(request, turn["say"])
        request, recognized = result.request, result.recognized
    return request, recognized


def _compiled(case: dict, provider: Any) -> tuple[PlanRequest, bool, dict[str, int]]:
    initial = PlanRequest(**case["turns"][0]["request"]).normalized()
    graph = ConstraintGraph(constraints=constraints_from_request(initial))
    request = initial
    recognized = False
    stats = {"accepted": 0, "rejected": 0, "unresolved": 0}
    for turn in case["turns"][1:]:
        result = apply_compiled_turn(provider, graph, request, turn["say"])
        graph, request, recognized = result.graph, result.request, result.recognized
        stats["accepted"] += len(result.compiled.accepted)
        stats["rejected"] += len(result.compiled.rejected)
        stats["unresolved"] += len(result.compiled.unresolved)
    return request, recognized, stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", choices=("rule", "openai"), default="rule")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--limit", type=int, default=0, help="0 = all")
    parser.add_argument("--write", type=Path, default=None)
    args = parser.parse_args(argv)
    rows = [json.loads(line) for line in args.cases.read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.limit:
        rows = rows[: args.limit]
    provider = RuleProposalProvider()
    if args.provider == "openai":
        settings = get_settings()
        if not settings.llm_api_key:
            print("openai provider requested but no API key is configured", file=__import__("sys").stderr)
            return 2
        provider = OpenAIProposalProvider(OpenAICompatibleProvider(settings))
    outcomes = []
    for case in rows:
        old_request, old_recognized = _old(case)
        started = time.perf_counter()
        new_request, new_recognized, stats = _compiled(case, provider)
        elapsed = (time.perf_counter() - started) * 1000
        outcomes.append({
            "id": case["id"],
            "old_ok": _expected(case, old_request, old_recognized),
            "new_ok": _expected(case, new_request, new_recognized),
            "drift": old_request.to_dict() | {"request_id": None} != new_request.to_dict() | {"request_id": None},
            "new_ms": round(elapsed, 1),
            "stats": stats,
        })
    old_ok = sum(item["old_ok"] for item in outcomes)
    new_ok = sum(item["new_ok"] for item in outcomes)
    drifts = sum(item["drift"] for item in outcomes)
    print(f"A/B {len(outcomes)} cases: old {old_ok} ok, new {new_ok} ok, path drift {drifts}")
    for item in outcomes:
        if not item["old_ok"] or not item["new_ok"] or item["drift"]:
            print(
                f"  {item['id']}: old_ok={item['old_ok']} "
                f"new_ok={item['new_ok']} drift={item['drift']} {item['stats']}"
            )
    if args.write:
        args.write.write_text(json.dumps(outcomes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0 if drifts == 0 and new_ok >= old_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
