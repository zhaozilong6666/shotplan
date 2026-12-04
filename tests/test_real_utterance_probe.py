"""The probe must stay honest: questions and place names are not adjustments."""

from evals.real_utterance_probe import probe


def test_info_questions_and_poi_names_do_not_trigger():
    utterances = [
        "北京自然博物馆电话是多少？",
        "景点的游玩时间是多久啊？",
        "可以玩1小时吗？",
        "那也好，这个景点的电话是多少啊？",
    ]
    card = probe(utterances)
    assert card["triggered"] == 0
    assert card["false_trigger_rate"] == 0.0


def test_real_adjustments_still_fire():
    card = probe(["换成杭州", "预算两千", "四小时"])
    assert card["triggered"] == 3
    assert card["false_trigger_rate"] == 1.0
    assert card["fields"]
