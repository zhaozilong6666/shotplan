"""The system must understand intent honestly and never propose a broken fix."""

from __future__ import annotations

import datetime as dt

from fastapi.testclient import TestClient

from shotplan.api import app
from shotplan.brief import understand
from shotplan.domain.feasibility import check_feasibility
from shotplan.domain.models import PlanRequest
from shotplan.knowledge.tools import get_tools
from shotplan.negotiation import headroom, negotiate, tradeoffs
from shotplan.pipeline import run_plan

TODAY = dt.date(2026, 11, 15)


def test_explicit_brief_is_parsed_without_silent_guesses():
    u = understand(
        "10月4号苏州拍宋制，两个人，预算2000元以内，想要园林和小众一点",
        today=TODAY,
    )
    r = u.request
    assert r.city == "suzhou" and r.date == "2027-10-04"
    assert r.budget_cny == 2000 and r.party_size == 2
    assert r.styles == ["song"]
    assert "小众" in r.preferences
    by_field = {a.field: a for a in u.assumptions}
    for key in ("city", "date", "budget_cny", "styles", "party_size"):
        assert by_field[key].source == "stated", (key, by_field[key])
    assert not u.clarifications


def test_aesthetic_words_produce_a_low_confidence_inference_not_a_fake_fact():
    u = understand("想拍点温柔的氛围感照片", today=TODAY)
    by_field = {a.field: a for a in u.assumptions}
    assert u.request.styles == ["song"]
    assert by_field["styles"].source == "inferred"
    assert by_field["styles"].confidence < 0.7
    assert "温柔" in by_field["styles"].evidence
    assert by_field["atmosphere"].source == "inferred"
    assert any(q["why"] == "关键条件几乎全是默认值" for q in u.clarifications)


def test_inferred_time_becomes_a_question_not_a_hidden_decision():
    u = understand("国庆去西安拍唐风，最好上午收工", today=TODAY)
    assert u.request.hours == 3.0
    assert any("推断" in q["why"] or "推断" in q["question"] for q in u.clarifications)


def test_year_is_never_misread_as_a_budget():
    u = understand("2026年11月去西安拍唐风", today=TODAY)
    assert u.request.budget_cny == 1500
    assert next(a for a in u.assumptions if a.field == "budget_cny").source == "default"


def test_understand_is_deterministic():
    text = "国庆去西安拍唐风，预算一千五，人少一点"
    assert understand(text, today=TODAY).to_dict() == understand(text, today=TODAY).to_dict()


def test_avoid_maps_a_human_place_name_to_a_location_id():
    u = understand("去西安，别去大唐芙蓉园", today=TODAY)
    assert "datang_furong_garden" in u.request.avoid


def test_every_negotiation_is_verified_feasible():
    impossible = PlanRequest(city="xian", hours=1.0, budget_cny=100)
    assert not check_feasibility(impossible, get_tools()).feasible
    options = negotiate(impossible)
    assert len(options) >= 2, "give the user a choice, not a single decree"
    for option in options:
        assert option.verified
        assert check_feasibility(option.request, get_tools()).feasible, option.label


def test_negotiate_returns_nothing_when_the_brief_is_already_feasible():
    assert negotiate(PlanRequest()) == []


def test_tight_but_feasible_brief_gets_verified_headroom():
    """Feasible is not the same as comfortable; say so before generation."""
    request = PlanRequest(
        city="xian", date="2026-10-04", hours=2, budget_cny=400, styles=["tang"]
    )
    assert check_feasibility(request, get_tools()).feasible
    options = headroom(request)
    assert options
    assert {key for option in options for key in option.changes} == {
        "budget_cny", "hours",
    }
    for option in options:
        assert option.verified
        assert check_feasibility(option.request, get_tools()).feasible, option.label
        assert "具体方案以生成结果为准" in option.tradeoff


def test_comfortable_brief_gets_no_headroom():
    assert headroom(PlanRequest()) == []


def test_infeasible_brief_gets_no_headroom():
    assert headroom(PlanRequest(city="xian", hours=1, budget_cny=100)) == []


def test_feasible_brief_with_several_outdoor_spots_gets_verified_tradeoffs():
    """Content-structure options exist and are preflight-verified."""
    request = PlanRequest(
        city="xian", date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"]
    )
    assert check_feasibility(request, get_tools()).feasible
    options = tradeoffs(request)
    assert options
    assert any("avoid" in option.changes for option in options)
    for option in options:
        assert option.verified
        assert check_feasibility(option.request, get_tools()).feasible, option.label
        assert "以生成结果为准" in option.tradeoff


def test_infeasible_brief_gets_no_tradeoffs():
    assert tradeoffs(PlanRequest(city="xian", hours=1, budget_cny=100)) == []


def test_every_verified_option_can_actually_be_generated():
    """The invariant behind the whole negotiation layer, asserted end to end.

    An option is shown as `verified` because preflight said the amended brief is
    feasible. That claim is only worth something if the pipeline can honour it:
    `check_feasibility` once ignored `avoid` when computing the cost floor, so
    "keep only 西安城墙 as the outdoor spot" was certified feasible at 400 CNY and
    then failed BUDGET_EXCEEDED at 470. Every option offered to a client has to
    survive generation, not just the arithmetic.
    """
    from shotplan.agents import MockProvider

    for request in (
        PlanRequest(city="xian", date="2026-10-04", hours=2, budget_cny=400, styles=["tang"]),
        PlanRequest(city="xian", date="2026-10-04", hours=6, budget_cny=1500, styles=["tang"]),
    ):
        for option in headroom(request) + tradeoffs(request):
            assert check_feasibility(option.request, get_tools()).feasible, option.label
            result = run_plan(
                option.request, provider=MockProvider(mode="good"), max_repairs=1
            )
            assert result.status == "ok", (option.label, result.status)
            assert result.validation.hard_pass, (
                option.label,
                [issue.code for issue in result.validation.issues],
            )
            assert result.plan.slots, option.label


def test_api_understand_endpoint_contract():
    with TestClient(app) as client:
        response = client.post("/api/understand", json={
            "text": "去西安，1小时，预算100元", "today": "2026-11-15",
        })
        assert response.status_code == 200
        data = response.json()
        assert data["feasibility"]["feasible"] is False
        assert data["negotiations"]
        assert all(o["verified"] for o in data["negotiations"])
        assert data["headroom"] == []
        assert data["tradeoffs"] == []
        assert data["assumptions"] and data["raw_text"]

        tight = client.post("/api/understand", json={
            "text": "去西安，2小时，预算400元，唐风", "today": "2026-11-15",
        })
        assert tight.status_code == 200
        tight_data = tight.json()
        assert tight_data["feasibility"]["feasible"] is True
        assert tight_data["negotiations"] == []
        assert tight_data["headroom"]
        assert all(o["verified"] for o in tight_data["headroom"])
        assert tight_data["tradeoffs"]
        assert all(o["verified"] for o in tight_data["tradeoffs"])

        bad = client.post("/api/understand", json={"text": "  "})
        assert bad.status_code == 422
        bad_date = client.post("/api/understand", json={"text": "去西安", "today": "oops"})
        assert bad_date.status_code == 422
        # An impossible month/day must not bubble up as a 500.
        for bad_text in ("2月30日去拍", "13月1日拍"):
            bad_md = client.post("/api/understand", json={"text": bad_text})
            assert bad_md.status_code == 200, (bad_text, bad_md.text)


def test_city_and_style_aliases_come_from_the_knowledge_base():
    """Adding a city to locations.json must be enough for the parser to see it."""
    from shotplan.brief import city_aliases, style_aliases

    tools = get_tools()
    cities = city_aliases(tools)
    for city_id in tools.city_ids():
        assert city_id in cities
        assert tools.city(city_id)["name"] in cities[city_id], city_id

    styles = style_aliases(tools)
    for style in tools.styles():
        assert style["id"] in styles
        assert style["name"] in styles[style["id"]], style["id"]


def test_every_supported_city_is_recognised_from_its_official_name():
    tools = get_tools()
    for city_id in tools.city_ids():
        name = tools.city(city_id)["name"]
        parsed = understand(f"想去{name}拍一套", today=TODAY, tools=tools)
        assert parsed.request.city == city_id, (name, parsed.request.city)
        source = next(a for a in parsed.assumptions if a.field == "city")
        assert source.source == "stated"
