from evals.run_eval import load_cases
from evals.scorers import CaseOutcome, aggregate, regression_check


def _outcome(case_id, score, hard, passed, group="normal"):
    return CaseOutcome(
        case_id=case_id, group=group, description="", provider="mock-good",
        hard_pass=hard, score=score, scores={"constraints": score},
        passed=passed,
    )


def test_aggregate_computes_expected_values():
    outcomes = [_outcome("A", 0.9, True, True), _outcome("B", 0.7, False, False, "edge")]
    metrics = aggregate(outcomes)
    assert metrics["case_count"] == 2
    assert metrics["avg_score"] == 0.8
    assert metrics["hard_pass_rate"] == 0.5
    assert metrics["cases_passed"] == 1
    assert metrics["cases_failed"] == 1
    assert set(metrics["by_group"]) == {"normal", "edge"}


def test_aggregate_handles_empty_suite():
    assert aggregate([]) == {"case_count": 0}


def test_aggregate_reports_difficulty_and_degradation():
    outcomes = [
        _outcome("A", 0.9, True, True),
        _outcome("B", 0.8, True, True),
        _outcome("C", 0.6, False, False),
        _outcome("D", 0.5, False, False),
    ]
    outcomes[0].difficulty = "easy"
    outcomes[1].difficulty = "easy"
    outcomes[2].difficulty = "hard"
    outcomes[3].difficulty = "hard"
    metrics = aggregate(outcomes)
    assert metrics["by_difficulty"]["easy"]["cases"] == 2
    assert metrics["by_difficulty"]["hard"]["hard_pass_rate"] == 0.0
    assert metrics["difficulty_degradation"]["easy->hard"] == 1.0
    # Group and difficulty are independent slices: every case still has a group.
    assert set(metrics["by_group"]) == {"normal"}


def test_difficulty_falls_back_to_group_and_explicit_wins():
    from evals.scorers import _difficulty_for

    assert _difficulty_for({"group": "edge"}) == "hard"
    assert _difficulty_for({"group": "normal", "difficulty": "expert"}) == "expert"


def test_eval_difficulty_labels_are_known_when_present():
    for case in load_cases():
        if "difficulty" in case:
            assert case["difficulty"] in {"easy", "medium", "hard", "expert"}, case["id"]


def test_regression_check_catches_low_score():
    metrics = aggregate([_outcome("A", 0.5, True, True)])
    problems = regression_check(metrics, min_score=0.8)
    assert any("avg_score" in p for p in problems)


def test_regression_check_catches_failed_cases():
    metrics = aggregate([_outcome("A", 0.95, True, False)])
    assert any("case(s) failed" in p for p in regression_check(metrics, 0.8))


def test_regression_check_passes_clean_suite():
    metrics = aggregate([_outcome("A", 0.95, True, True)])
    assert regression_check(metrics, 0.8) == []


def test_eval_cases_are_well_formed_and_unique():
    cases = load_cases()
    assert len(cases) >= 10
    assert len({c["id"] for c in cases}) == len(cases)
    for case in cases:
        assert "request" in case and "expect_hard_pass" in case
        assert "expect_min_score" in case
        assert case["group"] in {"normal", "conflict", "edge", "infeasible"}


def test_infeasible_case_scores_a_structured_refusal():
    from evals.scorers import evaluate_case

    from shotplan.domain.models import PlanRequest
    from shotplan.pipeline import run_plan

    result = run_plan(PlanRequest(hours=1.0, budget_cny=0), max_repairs=0)
    outcome = evaluate_case(
        {"id": "X", "group": "infeasible", "expect_infeasible": True}, result
    )
    assert outcome.passed is True
    assert outcome.score == 1.0
    assert outcome.status == "infeasible"
    assert outcome.issues == ["INFEASIBLE"]


def test_candidates_injected_is_extracted_from_retrieve_trace():
    from evals.scorers import _candidates_injected

    from shotplan.domain.models import RunTrace, TraceEvent

    class _Result:
        pass

    trace = RunTrace(provider="fake", prompt_version="v")
    trace.events.append(TraceEvent(step=1, name="retrieve", duration_ms=1.0, detail={"candidates": 4}))
    result = _Result()
    result.trace = trace
    assert _candidates_injected(result) == 4


def test_aggregate_reports_latency_percentiles_and_tokens():
    outcomes = [_outcome("A", 0.9, True, True), _outcome("B", 0.7, True, True)]
    outcomes[0].duration_ms = 10.0
    outcomes[1].duration_ms = 30.0
    outcomes[0].tokens_in = 5
    metrics = aggregate(outcomes)
    assert metrics["p50_duration_ms"] == 10.0
    assert metrics["p95_duration_ms"] == 30.0
    assert metrics["total_tokens_in"] == 5
