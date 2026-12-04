"""Shape checks for the sealed P1 set; do not assert its score here."""

import json
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "evals" / "multi_turn" / "p1_sealed.jsonl"


def test_sealed_sets_have_the_registered_shape():
    expected = [
        (PATH, 30, 6),
        (PATH.with_name("p1_sealed_60_v2.jsonl"), 60, 20),
        (PATH.with_name("p1_blind_60.jsonl"), 60, 20),
        (PATH.with_name("p1_blind_60_v2.jsonl"), 60, 20),
        (PATH.with_name("p1_blind_60_v3.jsonl"), 60, 20),
        (PATH.with_name("p1_blind_60_v4.jsonl"), 60, 20),
        (PATH.with_name("p1_blind_60_v5.jsonl"), 60, 20),
        (PATH.with_name("p1_blind_60_v6.jsonl"), 60, 20),
        (PATH.with_name("p1_blind_60_v7.jsonl"), 60, 20),
    ]
    for path, total, guards in expected:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        assert len(rows) == total
        assert sum(str(row.get("kind", "")).startswith("guard") for row in rows) == guards
        assert len({row["id"] for row in rows}) == total
        for row in rows:
            assert row.get("turns") and "expect" in row


def test_blind_sets_do_not_share_a_single_utterance():
    """A re-used utterance is not a blind test, it is a memory test."""
    import json as _json

    paths = [PATH.with_name(name) for name in ("p1_sealed_60_v2.jsonl", "p1_blind_60.jsonl")]
    says = []
    for path in paths:
        rows = [_json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        says += [turn["say"] for row in rows for turn in row["turns"][1:]]
    blind_text = PATH.with_name("p1_blind_60_v2.jsonl").read_text(encoding="utf-8")
    blind = [_json.loads(line) for line in blind_text.splitlines() if line.strip()]
    blind_says = [turn["say"] for row in blind for turn in row["turns"][1:]]
    assert len(set(blind_says)) == len(blind_says)
    assert not set(blind_says) & set(says)


def test_every_blind_set_is_disjoint_from_all_earlier_ones():
    """Each new set must contain no utterance already used anywhere before."""
    import json as _json

    order = ["p1_blind_60.jsonl", "p1_blind_60_v2.jsonl", "p1_blind_60_v3.jsonl",
             "p1_blind_60_v4.jsonl", "p1_blind_60_v5.jsonl",
             "p1_blind_60_v6.jsonl", "p1_blind_60_v7.jsonl"]
    seen: set[str] = set()
    for name in order:
        text = PATH.with_name(name).read_text(encoding="utf-8")
        rows = [_json.loads(line) for line in text.splitlines() if line.strip()]
        says = {turn["say"] for row in rows for turn in row["turns"][1:]}
        assert not says & seen, f"{name} repeats earlier utterances"
        seen |= says
