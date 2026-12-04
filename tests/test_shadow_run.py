"""The shadow replay must produce a log the decision tool can read."""

import json
from pathlib import Path

from evals.policy_decision import summarise_shadow
from evals.shadow_run import main

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "evals" / "multi_turn" / "p1_sealed.jsonl"


def test_rule_provider_replay_is_readable(tmp_path):
    log = tmp_path / "shadow.jsonl"
    code = main(["--provider", "rule", "--cases", str(CASES), "--limit", "5",
                 "--write", str(log)])
    assert code == 0
    records = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 5
    assert all("diff" in record and "agree" in record["diff"] for record in records)
    summary = summarise_shadow(records)
    assert summary["turns"] == 5
    # The offline rule provider proposes exactly what the rules propose, so the
    # two sides must agree; if this fails the shadow diff is broken, not lucky.
    assert summary["agreement_rate"] == 1.0
