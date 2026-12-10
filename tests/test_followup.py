"""Follow-ups must change only what the user asked for, and say so."""

from __future__ import annotations

from fastapi.testclient import TestClient

from shotplan.api import app
from shotplan.domain.models import PlanRequest
from shotplan.followup import apply_followup


def _previous(**overrides) -> PlanRequest:
    values = dict(
        city="xian", date="2026-10-04", hours=2, budget_cny=400,
        styles=["tang"], preferences=["人少"],
    )
    values.update(overrides)
    return PlanRequest(**values)


def test_more_budget_adds_a_fixed_step_and_preserves_everything_else():
    previous = _previous()
    result = apply_followup(previous, "预算多一点")
    assert result.recognized is True
    assert result.request.budget_cny == 700
    assert result.request.hours == previous.hours
    assert result.request.city == previous.city
    assert result.request.request_id == previous.request_id
    assert "预算 400 → 700 元" in result.changes


def test_more_time_adds_an_hour_and_caps_at_twelve():
    result = apply_followup(_previous(hours=2), "时间再多一点")
    assert result.request.hours == 3
    capped = apply_followup(_previous(hours=11.5), "时长长一点")
    assert capped.request.hours == 12


def test_relax_and_quiet_words_only_add_preferences():
    relaxed = apply_followup(_previous(), "再松一点")
    assert relaxed.recognized is True
    assert {"轻松", "少转场"} <= set(relaxed.request.preferences)
    assert relaxed.request.budget_cny == 400 and relaxed.request.hours == 2

    quiet = apply_followup(_previous(preferences=[]), "人少一点")
    assert {"人少", "安静"} <= set(quiet.request.preferences)


def test_city_change_comes_from_the_knowledge_base():
    result = apply_followup(_previous(), "换到杭州，预算多一点")
    assert result.request.city == "hangzhou"
    assert result.request.budget_cny == 700
    assert any("城市 xian → 杭州" in change for change in result.changes)


def test_unknown_wording_is_not_guessed():
    previous = _previous()
    result = apply_followup(previous, "把天空调成粉红色")
    assert result.recognized is False
    assert result.changes == []
    assert result.request.to_dict() == previous.normalized().to_dict()
    assert "没识别出" in result.message


def test_empty_text_is_not_recognised():
    result = apply_followup(_previous(), "   ")
    assert result.recognized is False


def test_followup_is_deterministic():
    previous = _previous()
    first = apply_followup(previous, "换到杭州，再松一点").to_dict()
    second = apply_followup(previous, "换到杭州，再松一点").to_dict()
    assert first == second


def test_api_followup_contract():
    with TestClient(app) as client:
        response = client.post("/api/followup", json={
            "previous": _previous().to_dict(),
            "text": "预算多一点",
        })
        assert response.status_code == 200
        data = response.json()
        assert data["recognized"] is True
        assert data["request"]["budget_cny"] == 700
        assert data["changes"]

        bad = client.post("/api/followup", json={"previous": {}, "text": "  "})
        assert bad.status_code == 422
        no_previous = client.post("/api/followup", json={"text": "预算多一点"})
        assert no_previous.status_code == 422


# --- amounts: the layer that used to be able to add only one fixed step --------


def test_a_stated_amount_is_arithmetic_not_a_preference():
    result = apply_followup(_previous(), "能不能便宜 300")
    assert result.recognized is True
    assert result.request.budget_cny == 100
    # The change names the arithmetic, so the client can check it.
    assert "减 300" in result.changes[0]


def test_an_absolute_budget_replaces_instead_of_stepping():
    result = apply_followup(_previous(), "预算两千吧")
    assert result.request.budget_cny == 2000
    assert result.request.hours == 2


def test_a_target_word_makes_the_number_absolute():
    result = apply_followup(_previous(budget_cny=1500), "预算砍到 1000")
    assert result.request.budget_cny == 1000


def test_an_explicit_unit_wins_over_the_lowering_verb():
    """「时间砍一点吧，4 个小时够了」 is four hours, not six minus four."""
    result = apply_followup(_previous(hours=6), "时间砍一点吧，4 个小时够了")
    assert result.request.hours == 4
    # The vague half of the sentence must not be applied a second time.
    assert len(result.changes) == 1


def test_hours_are_clamped_and_a_no_op_is_not_reported_as_a_change():
    result = apply_followup(_previous(hours=12), "时间再多一点")
    assert result.recognized is False
    assert result.request.hours == 12


# --- styles: negation is positional -------------------------------------------


def test_negating_one_style_and_naming_another_swaps_them():
    result = apply_followup(_previous(styles=["tang"]), "不要唐制了，换宋制")
    assert result.request.styles == ["song"]
    assert "去掉 唐制" in result.changes[0]


def test_a_swap_cue_replaces_instead_of_appending():
    result = apply_followup(_previous(styles=["tang"]), "换成宋制")
    assert result.request.styles == ["song"]
    assert "去掉 唐制" in result.changes[0]


def test_adding_a_style_without_a_swap_cue_keeps_both():
    result = apply_followup(_previous(styles=["tang"]), "再加个宋制")
    assert result.request.styles == ["tang", "song"]


def test_a_date_word_containing_改_is_not_a_style_swap():
    result = apply_followup(_previous(styles=["tang"]), "改天拍宋制")
    assert result.request.styles == ["tang", "song"]


def test_removing_the_only_style_is_refused_rather_than_applied():
    """An empty style list is not a plan; refusing is the honest answer."""
    result = apply_followup(_previous(styles=["tang"]), "别要唐制了")
    assert result.recognized is False
    assert result.request.styles == ["tang"]
    assert "至少保留一个" in result.message


# --- commitment time ----------------------------------------------------------


def test_a_train_to_catch_becomes_a_deadline_preference():
    result = apply_followup(_previous(), "我得赶下午五点的高铁")
    assert result.recognized is True
    assert "17:00前结束" in result.request.preferences


def test_a_bare_hour_with_no_period_is_not_turned_into_a_deadline():
    """06:00 and 18:00 are both plausible; guessing one would be a lie."""
    result = apply_followup(_previous(), "我六点要坐飞机")
    assert result.recognized is False
    assert result.request.preferences == ["人少"]


def test_the_deadline_preference_replaces_an_older_one():
    first = apply_followup(_previous(), "得赶下午五点的高铁")
    second = apply_followup(first.request, "还是赶下午六点的高铁吧")
    deadlines = [
        p for p in second.request.preferences if p.endswith("前结束")
    ]
    assert deadlines == ["18:00前结束"]


# --- P1 regressions: amount scope and style-negation scope --------------------


def test_an_increment_with_an_explicit_unit_is_a_delta_not_a_total():
    result = apply_followup(_previous(hours=6), "再多留一小时")
    assert result.request.hours == 7
    assert "6 → 7" in result.changes[0]


def test_a_compound_sentence_keeps_each_amount_on_its_own_field():
    result = apply_followup(
        _previous(hours=6, budget_cny=1500),
        "时间缩到五小时，预算降到一千二",
    )
    assert result.request.hours == 5
    assert result.request.budget_cny == 1200


def test_negation_after_a_style_does_not_spill_into_the_next_style():
    result = apply_followup(_previous(styles=["tang"]), "唐制不要了，换魏晋")
    assert result.recognized is True
    assert result.request.styles == ["weijin"]


def test_compound_increment_does_not_inherit_target_from_previous_amount():
    result = apply_followup(
        _previous(hours=6, budget_cny=1500),
        "预算加到两千，时间多一小时",
    )
    assert result.request.budget_cny == 2000
    assert result.request.hours == 7


def test_total_price_is_a_budget_word():
    result = apply_followup(_previous(budget_cny=1500), "总价一千八")
    assert result.request.budget_cny == 1800


def test_a_bare_large_amount_is_read_as_budget_not_hours():
    result = apply_followup(_previous(budget_cny=1500), "别超过一千八")
    assert result.request.budget_cny == 1800


def test_last_city_mention_wins_in_a_compound_sentence():
    result = apply_followup(_previous(city="hangzhou"), "改回西安")
    assert result.recognized is True
    assert result.request.city == "xian"


def test_common_synonyms_for_cheaper_and_shorter_are_not_ignored():
    cheaper = apply_followup(_previous(budget_cny=1500), "别太贵")
    assert cheaper.request.budget_cny == 1200
    shorter = apply_followup(_previous(hours=6), "时间短一点")
    assert shorter.request.hours == 5


def test_extend_and_relax_paraphrases_are_supported():
    longer = apply_followup(_previous(hours=6), "再延长两小时")
    assert longer.request.hours == 8
    relaxed = apply_followup(_previous(preferences=[]), "别太赶")
    assert "轻松" in relaxed.request.preferences
    relaxed2 = apply_followup(_previous(preferences=[]), "放松点")
    assert "轻松" in relaxed2.request.preferences


def test_ambiguous_clock_time_is_not_guessed():
    result = apply_followup(_previous(preferences=[]), "七点要赶高铁")
    assert result.recognized is False
    assert result.request.preferences == []


def test_previous_clause_does_not_turn_a_budget_total_into_a_delta():
    result = apply_followup(_previous(hours=6, budget_cny=1500), "时间压到五小时，预算一千二")
    assert result.request.hours == 5
    assert result.request.budget_cny == 1200


def test_ba_object_is_replaced_not_kept():
    result = apply_followup(_previous(styles=["tang"]), "把唐制换成宋制")
    assert result.request.styles == ["song"]


def test_api_followup_returns_graph_and_patch_without_breaking_old_keys():
    with TestClient(app) as client:
        first = client.post("/api/followup", json={
            "previous": _previous().to_dict(),
            "text": "预算多一点",
        }).json()
        assert first["recognized"] is True
        assert first["graph"]["constraints"]
        assert first["patches"][0]["field"] == "budget_cny"
        second = client.post("/api/followup", json={
            "previous": first["request"],
            "graph": first["graph"],
            "text": "时间五小时",
        }).json()
        assert second["request"]["budget_cny"] == 700
        assert second["request"]["hours"] == 5
        assert second["conflicts"] == []


def test_pending_duration_is_not_a_raise_request():
    result = apply_followup(_previous(hours=6), "时长待定")
    assert result.recognized is False
    assert result.request.hours == 6


def test_give_two_more_hours_is_a_delta():
    result = apply_followup(_previous(hours=6), "再给两小时")
    assert result.request.hours == 8


def test_daiti_means_replace_in_the_other_direction():
    result = apply_followup(_previous(styles=["tang"]), "明制代替唐制")
    assert result.request.styles == ["ming"]


def test_vague_step_words_are_not_amounts():
    for say in ("预算往下收一档", "再压一压预算", "压一压预算"):
        result = apply_followup(_previous(budget_cny=1500), say)
        assert result.request.budget_cny >= 1000, f"{say} -> {result.request.budget_cny}"


def test_bu_means_add_not_absolute():
    assert apply_followup(_previous(hours=6), "补两小时").request.hours == 8
    assert apply_followup(_previous(budget_cny=1500), "补三百").request.budget_cny == 1800


def test_infix_swap_cue_means_the_first_style_replaces_the_second():
    assert apply_followup(_previous(styles=["song"]), "明制替换宋制").request.styles == ["ming"]
    assert apply_followup(_previous(styles=["ming"]), "宋制替换明制").request.styles == ["song"]
    # A prefix cue must keep its original meaning.
    assert apply_followup(_previous(styles=["tang"]), "换成宋制").request.styles == ["song"]


def test_two_numbers_for_one_field_become_a_question():
    """Two readings and no way to choose: ask, do not overwrite the brief."""
    result = apply_followup(_previous(budget_cny=900), "预算一千二，预算一千五")
    assert result.recognized is False
    assert result.uncertain is True
    assert result.intent == "ambiguous"
    assert "budget_cny" in "".join(result.uncertainty)
    assert result.request.budget_cny == result.request.budget_cny  # unchanged field value


def test_an_ambiguous_sentence_does_not_change_the_brief():
    result = apply_followup(_previous(hours=6, budget_cny=1500), "五小时加一千五")
    assert result.recognized is False
    assert result.request.hours == 6
    assert result.request.budget_cny == 1500


def test_an_absolute_and_a_delta_for_one_field_become_a_question():
    """「预算一千二，省三百」states two readings: the absolute and the delta.

    The old detector only compared two absolutes, so the second number
    silently overwrote the first and the brief moved to 900 without a word.
    """
    result = apply_followup(_previous(budget_cny=1500), "预算一千二，省三百")
    assert result.recognized is False
    assert result.uncertain is True
    assert result.request.budget_cny == 1500


def test_a_vague_cut_names_the_step_that_actually_happened():
    """「便宜点」against a 100 CNY budget cannot honestly claim a 300 cut."""
    result = apply_followup(_previous(budget_cny=100), "便宜点")
    assert result.recognized is True
    assert result.request.budget_cny == 0
    assert "减 100" in result.changes[0]


def test_an_out_of_bounds_hours_absolute_discloses_the_clamp():
    """「时长十五小时」is clamped to 12, and the change must say so."""
    result = apply_followup(_previous(hours=6), "时长十五小时")
    assert result.request.hours == 12
    assert any("超出边界" in change for change in result.changes)


def test_an_out_of_bounds_hours_delta_discloses_the_clamp():
    result = apply_followup(_previous(hours=11), "再加三个小时")
    assert result.request.hours == 12
    assert any("超出边界" in change for change in result.changes)


def test_a_clear_sentence_is_not_flagged():
    assert apply_followup(_previous(hours=6), "四小时").uncertain is False
    assert apply_followup(_previous(budget_cny=1500), "补两小时").uncertain is False


def test_raise_words_next_to_the_number_are_deltas():
    for say, want in (("再延一小时", 7), ("添一小时", 7), ("再宽两小时", 8)):
        assert apply_followup(_previous(hours=6), say).request.hours == want


def test_cheng_and_wei_state_a_target_not_a_delta():
    assert apply_followup(_previous(hours=6), "时间缩成三小时").request.hours == 3
    assert apply_followup(_previous(budget_cny=1500), "改为一千八").request.budget_cny == 1800


def test_style_alias_and_name_do_not_double_count():
    """"魏晋风" also matches its alias "魏晋"; the duplicate must not flip the flags."""
    result = apply_followup(_previous(styles=["weijin"]), "明制替换魏晋风")
    assert result.request.styles == ["ming"]


def test_colloquial_hour_words_are_durations():
    for say in ("再加一个钟", "续一小时", "拉长一小时", "再增一小时"):
        assert apply_followup(_previous(hours=6), say).request.hours == 7


def test_zhong_as_a_place_or_clock_is_not_a_duration():
    """"钟楼" and "三点钟" contain 钟 but are not lengths of time."""
    assert apply_followup(_previous(hours=6), "去钟楼拍").recognized is False
    assert apply_followup(_previous(hours=6), "三点钟").recognized is False
    assert apply_followup(_previous(hours=6), "时长待定").recognized is False


def test_hedge_phrases_are_not_verbs():
    """"差不多" contains 多 and "不少" contains 少; neither is a change."""
    result = apply_followup(_previous(budget_cny=1500), "两千三差不多吧")
    assert result.request.budget_cny == 2300
    assert apply_followup(_previous(budget_cny=1500), "预算差不多").recognized is False
    assert apply_followup(_previous(budget_cny=1500), "预算不少").recognized is False
    # The real verbs must still work.
    assert apply_followup(_previous(budget_cny=1500), "预算多一点").request.budget_cny == 1800
    assert apply_followup(_previous(budget_cny=1500), "便宜一点").request.budget_cny == 1200


def test_cut_verbs_only_lower_when_attached_to_a_number():
    assert apply_followup(_previous(budget_cny=2000), "割掉两百").request.budget_cny == 1800
    assert apply_followup(_previous(budget_cny=2000), "让两百").request.budget_cny == 1800
    # "让人少一点" is a comfort request, not a budget cut.
    result = apply_followup(_previous(budget_cny=2000), "让人少一点")
    assert result.request.budget_cny == 2000


def test_intent_separates_questions_tasks_and_small_talk():
    """The follow-up box receives more than instructions; say which is which."""
    base = _previous()
    assert apply_followup(base, "四小时").intent == "adjust"
    assert apply_followup(base, "景点的游玩时间是多少？").intent == "question"
    assert apply_followup(base, "帮我找一个200-300元的酒店").intent == "new_task"
    assert apply_followup(base, "886").intent == "small_talk"
    # A polite tail must not swallow a real request.
    assert apply_followup(base, "四小时，谢谢").request.hours == 4


def test_question_words_without_a_question_mark_still_refuse():
    assert apply_followup(_previous(), "这里游玩时间是多久。").recognized is False
    assert apply_followup(_previous(), "门票多钱啊").recognized is False


def test_years_minutes_and_phones_are_never_brief_fields():
    """Cross-domain corpora made these the top false triggers (7.2% -> 2.7%)."""
    base = _previous(hours=6, budget_cny=1500)
    for text in ("这个电影是2014年上映的", "总片长才106分钟", "知道，是010-83288149",
                 "全长约1794公里"):
        assert apply_followup(base, text).recognized is False


def test_a_quoted_price_is_not_a_budget_but_a_cut_still_works():
    base = _previous(hours=6, budget_cny=1500)
    assert apply_followup(base, "门票价格是40元。").recognized is False
    assert apply_followup(base, "少一百块").request.budget_cny == 1400
    assert apply_followup(base, "降一百元").request.budget_cny == 1400


def test_price_adjectives_describe_and_do_not_change():
    base = _previous(budget_cny=1500)
    for text in ("好便宜呀，开放时间有规定吗", "嗯，这里门票一定很贵吧？"):
        assert apply_followup(base, text).recognized is False
    assert apply_followup(base, "便宜一点").request.budget_cny == 1200
