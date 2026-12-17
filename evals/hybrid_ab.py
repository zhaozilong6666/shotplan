"""Blind A/B for the hybrid policy: old fast path, model only on refusal."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from shotplan.agents.openai_compatible import OpenAICompatibleProvider
from shotplan.config import get_settings
from shotplan.domain.models import PlanRequest
from shotplan.followup_hybrid import apply_followup_hybrid
from shotplan.ir.agent import OpenAIProposalProvider

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "evals" / "multi_turn" / "p1_blind_60.jsonl"


def expected(case, request, recognized):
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


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, default=CASES)
    parser.add_argument("--write", type=Path, default=None)
    args = parser.parse_args(argv)
    rows = [json.loads(line) for line in args.cases.read_text(encoding="utf-8").splitlines() if line.strip()]
    provider = OpenAIProposalProvider(OpenAICompatibleProvider(get_settings()))
    outcomes = []
    calls = 0
    started = time.perf_counter()
    for case in rows:
        initial = PlanRequest(**case["turns"][0]["request"]).normalized()
        request = initial
        recognized = True
        used = 0
        for turn in case["turns"][1:]:
            hybrid = apply_followup_hybrid(request, turn["say"], provider)
            request, recognized = hybrid.followup.request, hybrid.followup.recognized
            if hybrid.used_model:
                used += 1
                calls += 1
        outcomes.append({"id": case["id"], "ok": expected(case, request, recognized), "model_calls": used})
    passed = sum(item["ok"] for item in outcomes)
    elapsed = time.perf_counter() - started
    print(f"hybrid blind: {passed}/{len(outcomes)} ok, {calls} model calls, {elapsed:.1f}s")
    for item in outcomes:
        if not item["ok"]:
            print(f"  fail {item['id']} model_calls={item['model_calls']}")
    if args.write:
        args.write.write_text(json.dumps(outcomes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0 if passed >= 56 else 1


if __name__ == "__main__":
    raise SystemExit(main())
