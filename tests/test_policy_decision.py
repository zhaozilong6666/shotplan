"""The switch criterion must be conservative: never lose a case rules already won."""

from evals.policy_decision import summarise_ab, summarise_shadow


def _row(case_id, old_ok, new_ok):
    return {"id": case_id, "old_ok": old_ok, "new_ok": new_ok}


def test_model_that_never_loses_is_a_switch_candidate():
    summary = summarise_ab([_row("a", True, True), _row("b", False, True)])
    assert summary["model_wins"] == ["b"]
    assert summary["rules_wins"] == []
    assert summary["switch_recommended"] is True


def test_a_single_rules_win_blocks_the_switch():
    summary = summarise_ab([_row("a", True, False), _row("b", False, True), _row("c", False, True)])
    assert summary["rules_wins"] == ["a"]
    assert summary["switch_recommended"] is False


def test_a_tie_keeps_the_free_path():
    summary = summarise_ab([_row("a", True, False), _row("b", False, True)])
    assert summary["rules_ok"] == summary["model_ok"]
    assert summary["switch_recommended"] is False


def test_shadow_agreement_and_field_frequency():
    records = [
        {"diff": {"agree": True, "fields": []}},
        {"diff": {"agree": False, "fields": ["hours"], "rules_recognized": True,
                  "model_recognized": True}},
        {"diff": {"agree": False, "fields": ["hours"], "rules_recognized": False,
                  "model_recognized": True}},
        {"diff": {"agree": False, "fields": ["budget_cny"], "rules_recognized": True,
                  "model_recognized": True}},
    ]
    summary = summarise_shadow(records)
    assert summary["turns"] == 4
    assert summary["agree"] == 1
    assert summary["agreement_rate"] == 0.25
    assert summary["disagreements"] == 3
    assert summary["recognised_gap"] == 1
    assert summary["fields"]["hours"] == 2


def test_empty_shadow_log_is_not_a_crash():
    summary = summarise_shadow([])
    assert summary["agreement_rate"] is None
