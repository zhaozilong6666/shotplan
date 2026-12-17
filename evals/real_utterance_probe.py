"""False-trigger rate on real Chinese utterances (CrossWOZ).

Synthetic sets only measure recall on phrasings we invented. They never ask the
opposite question: *does the parser fire when the user said something else?*
This probe answers that with real human text from CrossWOZ (Chinese task-oriented
dialogues about Beijing travel), and found a 12.9% false-trigger rate that no
synthetic set had caught.

The corpus is not vendored (39 MB). Fetch it once:

    curl -L -o test.json.zip \
      https://raw.githubusercontent.com/thu-coai/CrossWOZ/master/data/crosswoz/test.json.zip
    unzip test.json.zip -d var/crosswoz

Then:

    python -m evals.real_utterance_probe --corpus var/crosswoz/test.json

CrossWOZ is published by THU-CoAI under its own licence; this repo only reads it.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from shotplan.agents.openai_compatible import OpenAICompatibleProvider
from shotplan.config import get_settings
from shotplan.domain.models import PlanRequest
from shotplan.followup import apply_followup
from shotplan.followup_policy import apply_policy
from shotplan.ir.agent import OpenAIProposalProvider


def user_utterances(corpus: Path, max_chars: int = 25) -> list[str]:
    data = json.loads(corpus.read_text(encoding="utf-8"))
    said: list[str] = []
    for dialog in data.values():
        for message in dialog.get("messages", []):
            if message.get("role") != "usr":
                continue
            text = str(message.get("content") or "").strip()
            if text and len(text) <= max_chars:
                said.append(text)
    return said


def probe(
    utterances: list[str],
    previous: PlanRequest | None = None,
    provider=None,
) -> dict[str, Any]:
    base = previous or PlanRequest(
        city="xian", hours=6, budget_cny=1500, styles=["tang"], preferences=[]
    )
    triggered: list[dict[str, str]] = []
    fields: Counter[str] = Counter()
    for text in utterances:
        if provider is None:
            result = apply_followup(base, text)
        else:
            # The model path must be judged by the same question: did it change
            # the brief on an utterance that was not an instruction?
            result = apply_policy(base, text, policy="model", provider=provider).result.followup
        if not result.recognized:
            continue
        field = result.changes[0].split(" ")[0] if result.changes else "?"
        fields[field] += 1
        triggered.append({"text": text, "change": result.changes[0]})
    total = len(utterances)
    return {
        "utterances": total,
        "triggered": len(triggered),
        "false_trigger_rate": round(len(triggered) / total, 4) if total else None,
        "fields": dict(fields.most_common()),
        "examples": triggered[:20],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", type=Path, default=None,
                        help="CrossWOZ test.json")
    parser.add_argument("--text-file", type=Path, default=None,
                        help="one utterance per line (any other corpus, e.g. KdConv)")
    parser.add_argument("--max-chars", type=int, default=25)
    parser.add_argument("--write", type=Path, default=None)
    parser.add_argument("--limit", type=int, default=0,
                        help="probe the first N utterances (a model run costs ~4s each)")
    parser.add_argument("--provider", choices=("rules", "openai"), default="rules")
    args = parser.parse_args(argv)
    if args.text_file:
        if not args.text_file.exists():
            print(f"text file not found: {args.text_file}")
            return 2
        utterances = [
            line.strip()
            for line in args.text_file.read_text(encoding="utf-8").splitlines()
            if line.strip() and len(line.strip()) <= args.max_chars
        ]
        if args.limit:
            utterances = utterances[: args.limit]
    else:
        if args.corpus is None or not args.corpus.exists():
            print("corpus not found; pass --corpus or --text-file")
            return 2
        utterances = user_utterances(args.corpus, args.max_chars)
    if args.limit:
        utterances = utterances[: args.limit]
    provider = None
    if args.provider == "openai":
        settings = get_settings()
        if not settings.llm_api_key:
            print("no API key configured")
            return 2
        provider = OpenAIProposalProvider(OpenAICompatibleProvider(settings))
    card = probe(utterances, provider=provider)
    card["parser"] = args.provider
    text = json.dumps(card, ensure_ascii=False, indent=2)
    print(text)
    if args.write:
        args.write.write_text(text + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
