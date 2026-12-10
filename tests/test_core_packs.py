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
from shotplan.domain_packs.meetingroom import ROOMS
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


def test_perturbed_state_is_still_a_valid_state():
    """扰动产出的状态必须能被同一批原语继续消费。

    room_down 的 perturb 返回 (bookings, rooms) 元组，而 overrun 的三个原语
    曾经直接假定 list——「一间房停用后再延误」因此崩在
    'list' object has no attribute 'room_id'。内核会在 perturb 之后接着调
    validate / targets / label，所以这不是边缘情况。
    """
    pack = MeetingPack()
    moved = pack.perturb(pack.demo(), Perturbation("room_down", "R1", 1))
    assert isinstance(moved, tuple)

    assert pack.validate(moved).hard_pass is False, "R1 有预订，停用当天即不成立"
    assert pack.targets(moved, "overrun") == ["0", "1", "2", "3"]
    assert pack.label(moved, "0")
    again = pack.perturb(moved, Perturbation("overrun", "0", 400))
    assert again is None or isinstance(again, tuple)
    if again is not None:
        assert pack.validate(again) is not None


def test_disabling_a_room_keeps_the_other_rooms_available():
    """停用一间房只该少一间，不该把房间表重置回全集。"""
    pack = MeetingPack()
    moved = pack.perturb(pack.demo(), Perturbation("room_down", "R1", 1))
    _, rooms = moved
    assert len(rooms) == len(ROOMS) - 1
    assert "R1" not in {room.id for room in rooms}


def test_label_does_not_infer_channel_from_id_prefix():
    """target 是房间还是序号，由状态里的房间集合决定，不由 'R' 前缀猜。

    前缀推断在房间编号换写法（B1、厅-01）时会静默错位：房间被当成序号去
    索引 bookings，或者反过来。
    """
    pack = MeetingPack()
    assert "不可用" in pack.label(pack.demo(), "R3")
    assert "人" in pack.label(pack.demo(), "1")
    assert "未知目标" in pack.label(pack.demo(), "zzz")


def test_non_numeric_target_is_unreachable_not_a_crash():
    """两个领域都得扛住非数字 target：不可达 ≠ 崩。"""
    for pack in (TravelPack(), MeetingPack()):
        assert pack.perturb(pack.demo(), Perturbation("overrun", "abc", 5)) is None
        assert pack.label(pack.demo(), "abc")
