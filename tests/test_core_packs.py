"""通用内核的接口契约：三个原语，两个领域，外加一次交叉验证。

这里不测「旅拍排得好不好」，测的是**内核与领域之间的合同**：

1. 内核只通过 validate / targets / perturb 工作，不认识任何规则名；
2. 同一个扰动，在 limit 处必须通过、在 limit+1 处必须失败（见证）；
3. 通用解与旅拍的解析解逐块一致——两条独立路径给出同一个答案。

第 3 条最重要：它把「可迁移」从口径变成实现层面的证据。
"""

from __future__ import annotations

import pytest

from shotplan.core.packs import Perturbation, across_channels, radius_by_search
from shotplan.packs import MeetingPack, TravelPack
from shotplan.robustness import fragility


def test_generic_and_analytic_agree_on_travel(tools):
    pack = TravelPack()
    plan, request = pack.demo()
    analytic = fragility(plan, request, certify=False)
    generic = radius_by_search(pack, pack.demo(), "overtime")
    by_index = {int(spot.target): spot for spot in generic.spots}

    compared = 0
    for point in analytic.points:
        if point.channel != "overtime" or point.slot_index is None:
            continue
        spot = by_index[point.slot_index]
        assert spot.limit == point.limit, (point.label, spot.limit, point.limit)
        assert spot.rule_code == point.rule_code, (point.label, spot.rule_code, point.rule_code)
        compared += 1
    assert compared >= 3


@pytest.mark.parametrize("pack_factory", [TravelPack, MeetingPack])
def test_witness_contract(pack_factory):
    """limit 处通过、limit+1 处失败——两个领域都得守。"""
    pack = pack_factory()
    state = pack.demo()
    for channel in pack.channels:
        report = radius_by_search(pack, state, channel, horizon=60)
        discrete = channel in pack.discrete_channels
        for spot in report.spots:
            if spot.rule_code == "HORIZON" or discrete:
                continue
            at_limit = pack.validate(pack.perturb(state, Perturbation(channel, spot.target, spot.limit)))
            past = pack.validate(pack.perturb(state, Perturbation(channel, spot.target, spot.limit + 1)))
            assert at_limit.hard_pass, (channel, spot.target)
            assert not past.hard_pass, (channel, spot.target)
            assert spot.verified


def test_meeting_room_closure_is_a_single_point():
    """关掉一个有预订的房间，当天立刻不成立——另一种领域的「脆」。"""
    pack = MeetingPack()
    report = radius_by_search(pack, pack.demo(), "room_down", horizon=10)
    assert report.radius == 0
    assert report.weakest is not None
    assert report.weakest.rule_code == "UNKNOWN_ROOM"


def test_meeting_overrun_needs_a_long_horizon():
    """示例预订之间空隙很大，所以短视界内超时根本不失败——这本身是信息。"""
    pack = MeetingPack()
    short = radius_by_search(pack, pack.demo(), "overrun", horizon=60)
    assert all(spot.rule_code == "HORIZON" for spot in short.spots)

    long = radius_by_search(pack, pack.demo(), "overrun", horizon=400)
    assert any(spot.rule_code != "HORIZON" for spot in long.spots)


def test_unknown_target_is_unreachable_not_a_crash():
    pack = MeetingPack()
    assert pack.perturb(pack.demo(), Perturbation("room_down", "R99", 1)) is None
    assert pack.perturb(pack.demo(), Perturbation("overrun", "99", 1)) is None
    assert pack.perturb(pack.demo(), Perturbation("mystery", "0", 1)) is None


def test_channel_report_shapes_match_across_domains():
    """两个领域的报告结构必须一样，否则「同一段代码」是假的。"""
    shapes = []
    for pack in (TravelPack(), MeetingPack()):
        reports = across_channels(pack, pack.demo(), horizon=60)
        shapes.append({channel: sorted(report.to_dict()) for channel, report in reports.items()})
    for shape in shapes:
        for keys in shape.values():
            assert keys == sorted(shapes[0][next(iter(shapes[0]))])
