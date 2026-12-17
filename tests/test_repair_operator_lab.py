"""The repair operator gate has to fail when the order or the report goes wrong.

A gate that only ever prints numbers is not a gate. These tests inject the two
failure modes the survey is supposed to catch: an operator list that is no
longer cheapest-first, and a report that no longer matches the data.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evals import repair_operator_lab as lab  # noqa: E402


def test_the_survey_finds_every_declared_operator_in_the_source():
    """The labels this gate knows about must exist in `_repairs`' output.

    If someone renames an operator, the gate would silently report "never
    fires" for the old name and never notice the new one -- it would keep
    passing while measuring nothing.
    """
    source = (ROOT / "src" / "shotplan" / "recovery.py").read_text(encoding="utf-8")
    for name in lab._declared_operators():
        assert f'"{name}"' in source, f"operator {name!r} is declared here but absent from recovery.py"


def test_the_report_is_stale_when_the_data_changes(monkeypatch):
    """A report that keeps passing after the numbers move is a stale report."""
    original = lab.survey()
    tampered = lab.Survey(
        decisions=original.decisions[:1],
        usage=original.usage,
        offered=original.offered,
        validated=original.validated,
        boundaries=original.boundaries,
        slack_boundaries=original.slack_boundaries,
        first_step_failures=original.first_step_failures,
    )
    monkeypatch.setattr(lab, "survey", lambda: tampered)
    assert lab.main(["--check"]) == 1


def test_a_wrong_order_fails_even_when_the_report_is_fresh(monkeypatch, tmp_path):
    """The ordering check must not depend on the report being stale.

    This is the whole point: with a `--write` run right before, the file
    matches, and only the cost comparison can catch a reordered operator list.
    """
    original = lab.survey()
    expensive_first = lab.Decision(
        case_id="C01",
        slot=1,
        delay=30,
        chosen="放弃后一段拍摄",
        chosen_cost=(1, 60),
        best_cost=(0, 0),
        alternatives=2,
    )
    tampered = lab.Survey(
        decisions=[expensive_first, *original.decisions],
        usage=original.usage,
        offered=original.offered,
        validated=original.validated,
        boundaries=original.boundaries,
        slack_boundaries=original.slack_boundaries,
        first_step_failures=original.first_step_failures,
    )
    report = tmp_path / "repair-operators.md"
    monkeypatch.setattr(lab, "survey", lambda: tampered)
    monkeypatch.setattr(lab, "DEFAULT_REPORT", report)
    report.write_text(lab.build_report(tampered), encoding="utf-8", newline="\n")

    # Fresh report, still fails: the cost comparison is what decides.
    assert lab.main(["--check"]) == 1


def test_the_committed_report_matches_the_current_survey():
    """Same contract as `--check`, minus the file write."""
    assert lab.DEFAULT_REPORT.exists(), "docs/repair-operators.md is missing; run --write"
    assert lab.DEFAULT_REPORT.read_text(encoding="utf-8") == lab.build_report(lab.survey())


def test_a_declared_operator_that_never_fires_is_named_in_the_report():
    """Dead operators must be visible, not silently absorbed into the total."""
    original = lab.survey()
    idle = [name for name in lab._declared_operators() if original.usage.get(name, 0) == 0]
    text = lab.build_report(original)
    for name in idle:
        assert name in text, f"{name} never fires but the report does not say so"


@pytest.mark.parametrize("code", ["TIME_OVERRUN", "MISSING_REQUIRED_LOCATION"])
def test_the_conclusion_follows_the_data_not_the_template(code):
    """The prose after the failure table must match the codes actually found.

    An earlier draft hardcoded "every failure is TIME_OVERRUN" directly below a
    table that listed two codes. This pins the derivation.
    """
    from collections import Counter

    survey = lab.Survey(
        decisions=[],
        usage=Counter(),
        offered=Counter(),
        validated=Counter(),
        boundaries=10,
        slack_boundaries=0,
        first_step_failures=Counter({code: 3}),
    )
    text = lab.build_report(survey)
    if code == "TIME_OVERRUN":
        assert "全部落在同一条码上" in text
    else:
        assert "失败不止一种原因" not in text or code in text
        assert "`MISSING_REQUIRED_LOCATION`" in text
