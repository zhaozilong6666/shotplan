"""Replay a cases file through the shadow policy and write the same JSONL the API writes.

This is the offline twin of `SHOTPLAN_FOLLOWUP_POLICY=shadow`: it exercises the
real policy code path (rules answers, model answers, diff recorded) without a
deployment. The output is consumable by `evals.policy_decision --from-shadow`.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from shotplan.agents.openai_compatible import OpenAICompatibleProvider
from shotplan.config import get_settings
from shotplan.domain.models import PlanRequest
from shotplan.followup_policy import apply_policy
from shotplan.ir.agent import OpenAIProposalProvider, RuleProposalProvider
from shotplan.ir.constraints import ConstraintGraph
from shotplan.ir.travel import constraints_from_request

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CASES = ROOT / "evals" / "multi_turn" / "p1_blind_60_v6.jsonl"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--write", type=Path, required=True)
    # "rule" is an offline smoke test of the policy plumbing; it is not a model
    # and must never be quoted as evidence about one.
    parser.add_argument("--provider", choices=("openai", "rule"), default="openai")
    args = parser.parse_args(argv)

    if args.provider == "rule":
        provider = RuleProposalProvider()
    else:
        settings = get_settings()
        if not settings.llm_api_key:
            print("no API key configured; shadow needs a real provider")
            return 2
        provider = OpenAIProposalProvider(OpenAICompatibleProvider(settings))
    rows = [json.loads(line) for line in args.cases.read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.limit:
        rows = rows[: args.limit]

    args.write.parent.mkdir(parents=True, exist_ok=True)
    turns = 0
    started = time.perf_counter()
    with args.write.open("w", encoding="utf-8", newline="\n") as handle:
        for case in rows:
            previous = PlanRequest(**case["turns"][0]["request"]).normalized()
            graph = ConstraintGraph(constraints=constraints_from_request(previous))
            for turn in case["turns"][1:]:
                outcome = apply_policy(
                    previous, turn["say"], policy="shadow", provider=provider, graph=graph
                )
                payload = outcome.shadow or {}
                payload["id"] = case["id"]
                payload["say"] = turn["say"]
                handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
                previous = outcome.result.followup.request
                graph = outcome.result.graph
                turns += 1
    elapsed = time.perf_counter() - started
    print(f"shadow replay: {turns} turns from {len(rows)} cases in {elapsed:.1f}s -> {args.write}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
