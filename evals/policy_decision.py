"""Turn existing A/B output and shadow logs into a "should we switch?" answer.

Two inputs, one question: when the fast path and the model disagree, who is
right more often? That ratio, not the headline score, decides a default.

* ``--from-ab``     reads the per-case JSON written by ``evals.constraint_ab``.
* ``--from-shadow`` reads the JSONL written by ``SHOTPLAN_FOLLOWUP_POLICY=shadow``.

Both are offline: no provider call happens here.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def summarise_ab(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Case-level: agreement, and who wins when they disagree."""
    rules_right = model_right = both_right = both_wrong = 0
    model_wins: list[str] = []
    rules_wins: list[str] = []
    for row in rows:
        old_ok, new_ok = bool(row["old_ok"]), bool(row["new_ok"])
        if old_ok and new_ok:
            both_right += 1
        elif old_ok and not new_ok:
            rules_wins.append(row["id"])
        elif new_ok and not old_ok:
            model_wins.append(row["id"])
        else:
            both_wrong += 1
        rules_right += old_ok
        model_right += new_ok
    total = len(rows)
    decided = len(model_wins) + len(rules_wins)
    return {
        "cases": total,
        "rules_ok": rules_right,
        "model_ok": model_right,
        "both_right": both_right,
        "both_wrong": both_wrong,
        "model_wins": model_wins,
        "rules_wins": rules_wins,
        "model_win_rate_when_disagreed": round(len(model_wins) / decided, 3) if decided else None,
        # A default switch only pays for itself if the model is right strictly
        # more often; a tie means "keep the free path".
        "switch_recommended": model_right > rules_right and not rules_wins,
    }


def summarise_shadow(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Turn-level: how often the two parsers agree, and on which fields."""
    agree = 0
    field_counts: dict[str, int] = {}
    recognised_gap = 0
    for record in records:
        diff = record.get("diff") or {}
        if diff.get("agree"):
            agree += 1
            continue
        for name in diff.get("fields") or []:
            field_counts[name] = field_counts.get(name, 0) + 1
        if diff.get("rules_recognized") != diff.get("model_recognized"):
            recognised_gap += 1
    total = len(records)
    return {
        "turns": total,
        "agree": agree,
        "agreement_rate": round(agree / total, 3) if total else None,
        "disagreements": total - agree,
        "recognised_gap": recognised_gap,
        "fields": dict(sorted(field_counts.items(), key=lambda item: -item[1])),
    }


def _load_rows(path: Path) -> list[dict[str, Any]]:
    if path.suffix == ".jsonl":
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-ab", type=Path, nargs="+", default=None)
    parser.add_argument("--from-shadow", type=Path, nargs="+", default=None)
    parser.add_argument("--write", type=Path, default=None)
    args = parser.parse_args(argv)
    payload: dict[str, Any] = {}
    if args.from_ab:
        payload["ab"] = {path.stem: summarise_ab(_load_rows(path)) for path in args.from_ab}
    if args.from_shadow:
        payload["shadow"] = {
            path.stem: summarise_shadow(_load_rows(path)) for path in args.from_shadow
        }
    if not payload:
        parser.error("pass --from-ab and/or --from-shadow")
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    print(text)
    if args.write:
        args.write.write_text(text + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
