"""Shape checks for the sealed P1 set; do not assert its score here."""

import json
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "evals" / "multi_turn" / "p1_sealed.jsonl"


def test_sealed_sets_have_the_registered_shape():
    expected = [
        (PATH, 30, 6),
        (PATH.with_name("p1_sealed_60_v2.jsonl"), 60, 20),
        (PATH.with_name("p1_blind_60.jsonl"), 60, 20),
    ]
    for path, total, guards in expected:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        assert len(rows) == total
        assert sum(str(row.get("kind", "")).startswith("guard") for row in rows) == guards
        assert len({row["id"] for row in rows}) == total
        for row in rows:
            assert row.get("turns") and "expect" in row
