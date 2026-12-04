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

from shotplan.domain.models import PlanRequest
from shotplan.followup import apply_followup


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


def probe(utterances: list[str], previous: PlanRequest | None = None) -> dict[str, Any]:
    base = previous or PlanRequest(
        city="xian", hours=6, budget_cny=1500, styles=["tang"], preferences=[]
    )
    triggered: list[dict[str, str]] = []
    fields: Counter[str] = Counter()
    for text in utterances:
        result = apply_followup(base, text)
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
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--max-chars", type=int, default=25)
    parser.add_argument("--write", type=Path, default=None)
    args = parser.parse_args(argv)
    if not args.corpus.exists():
        print(f"corpus not found: {args.corpus}")
        return 2
    card = probe(user_utterances(args.corpus, args.max_chars))
    text = json.dumps(card, ensure_ascii=False, indent=2)
    print(text)
    if args.write:
        args.write.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
