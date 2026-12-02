"""Graph replay must match the old fast path on real follow-up sequences."""

from shotplan.domain.models import PlanRequest
from shotplan.followup import apply_followup
from shotplan.followup_graph import replay_graph


def _base():
    return PlanRequest(city="xian", date="2026-10-04", hours=6, budget_cny=1500,
                       styles=["tang"], preferences=[])


def test_two_turn_replay_keeps_accumulated_state():
    result = replay_graph(_base(), ["预算加到两千", "时间缩到五小时"])
    assert result.request.budget_cny == 2000
    assert result.request.hours == 5
    assert result.graph.by_field("budget_cny")[0].value == 2000


def test_replay_matches_fast_path_on_a_style_swap():
    initial = _base()
    graph_result = replay_graph(initial, ["唐制不要了，换宋制"])
    fast = apply_followup(initial, "唐制不要了，换宋制")
    assert graph_result.request.styles == fast.request.styles == ["song"]
    assert graph_result.followup.recognized == fast.recognized


def test_replay_guard_leaves_the_graph_untouched():
    result = replay_graph(_base(), ["预算你看着办"])
    assert result.request.budget_cny == 1500
    assert result.graph.version == 1
    assert result.patches == []
