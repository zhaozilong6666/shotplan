from shotplan.counterfactual import SCENARIOS, run_all, summarize


def test_ten_scenarios_are_unique_and_reproducible() -> None:
    assert len(SCENARIOS) == 10
    assert len({spec.id for spec in SCENARIOS}) == 10
    first = [item.to_dict() for item in run_all()]
    second = [item.to_dict() for item in run_all()]
    assert first == second


def test_r_lifts_after_repair() -> None:
    data = summarize(run_all())
    assert data["repairs"] >= 3
    assert data["r_repaired"] > data["r_base"]
    assert data["delivered"] >= data["survived"]


def test_discrete_channels_show_failures_that_minutes_cannot() -> None:
    data = summarize(run_all())
    discrete = [row for row in data["outcomes"] if row["channel"] in ("weather", "room_down")]
    assert discrete
    assert any(not row["after_pass"] and row["rule_codes"] for row in discrete)
    assert any(any(code.startswith("UNKNOWN_") for code in row["rule_codes"]) for row in discrete)


def test_weakest_assumption_is_named() -> None:
    data = summarize(run_all())
    assert data["weakest"] is not None
    assert data["weakest"]["id"]
    assert data["weakest"]["story"]


def test_generated_report_matches_lab() -> None:
    from evals import counterfactual_lab as lab

    data = lab.run_lab()
    assert not lab.problems(data)
    expected = lab.build_report(data, lab.problems(data)).strip()
    assert lab.DEFAULT_REPORT.read_text(encoding="utf-8").strip() == expected
