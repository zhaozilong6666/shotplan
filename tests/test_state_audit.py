"""state_audit 的不变量测试：字段决定能否判，CAS 决定发不发生。"""

from __future__ import annotations

from dataclasses import replace

import pytest

from shotplan.domain.models import PlanRequest
from shotplan.state_audit import (
    AUDIT_FIELDS,
    StateLedger,
    WriteRecord,
    changed_fields,
    detect_conflicts,
)


def test_two_writers_without_cas_silently_lose_an_update_but_detector_catches_it():
    base = PlanRequest(city="xian", budget_cny=1500, request_id="same-plan")
    ledger = StateLedger(base, cas=False)

    # 两个写者读到同一个版本。
    a = ledger.read("writer-a")
    b = ledger.read("writer-b")
    # A 改预算到 2000 并写回。
    ledger.commit("writer-a", a, replace(a.request, budget_cny=2000), frozenset({"budget_cny"}))
    # B 基于旧快照改城市，整份写回——A 的预算被还原成 1500。
    ledger.commit("writer-b", b, replace(b.request, city="hangzhou"), frozenset({"city"}))

    assert ledger.request.budget_cny == 1500, "A 的写被静默覆盖"
    assert ledger.request.city == "hangzhou"
    kinds = {c.kind for c in detect_conflicts(ledger.records)}
    assert "stale_accepted" in kinds, "五字段必须让这次丢写可见"


def test_with_cas_the_stale_write_is_refused_and_state_stays_correct():
    base = PlanRequest(city="xian", budget_cny=1500, request_id="same-plan")
    ledger = StateLedger(base, cas=True)

    a = ledger.read("writer-a")
    b = ledger.read("writer-b")
    ok_a = ledger.commit("writer-a", a, replace(a.request, budget_cny=2000), {"budget_cny"})
    assert ok_a.ok
    refused = ledger.commit("writer-b", b, replace(b.request, city="hangzhou"), {"city"})

    assert not refused.ok
    assert refused.reason == "STALE_WRITE"
    assert ledger.request.budget_cny == 2000, "B 的陈旧写不能覆盖 A"
    assert ledger.request.city == "xian"
    # B 想改城市，必须重读最新版再提交。
    b2 = ledger.read("writer-b")
    retry = ledger.commit("writer-b", b2, replace(b2.request, city="hangzhou"), {"city"})
    assert retry.ok
    assert ledger.request.budget_cny == 2000 and ledger.request.city == "hangzhou"
    assert "STALE_WRITE" in [r.reason for r in ledger.records]


def test_disjoint_writers_are_not_a_conflict():
    """确定性对照：写不同字段、基于同一版本，不是丢写。"""
    base = PlanRequest(city="xian", budget_cny=1500, request_id="same-plan")
    ledger = StateLedger(base, cas=False)
    a = ledger.read("writer-a")
    b = ledger.read("writer-b")
    # 关键：B 在 A 的最新结果上整份改，write_set 与 A 不交。
    ledger.commit("writer-a", a, replace(a.request, budget_cny=2000), {"budget_cny"})
    b_fresh = replace(b.request, budget_cny=2000)
    ledger.commit("writer-b", b, replace(b_fresh, city="hangzhou"), {"city"})
    # 字段没交叠，fork 判据不应命中（stale_accepted 仍会因 parent 落后触发，
    # 这是保守告警，不是误判成「数据丢了」）。
    assert all(c.kind != "fork" for c in detect_conflicts(ledger.records))


def test_missing_write_set_makes_the_verdict_vacuous():
    """没有 write_set 就没有「改了什么」，任何 verdict 都不可信。"""
    peer = WriteRecord(
        writer_id="writer-a",
        version=2,
        parent_version=1,
        write_set=frozenset({"budget_cny"}),
        read_version=1,
        accepted=True,
    )
    degraded = WriteRecord(
        writer_id="writer-b",
        version=3,
        parent_version=1,
        write_set=frozenset(),  # 退化
        read_version=1,
        accepted=True,
    )
    kinds = {c.kind for c in detect_conflicts([peer, degraded])}
    assert "vacuous" in kinds


def test_from_dict_tolerates_a_missing_field_and_marks_it_vacuous():
    rows = [
        {
            "writer_id": "writer-a",
            "version": 2,
            "parent_version": 1,
            "write_set": ["budget_cny"],
            "read_version": 1,
            "accepted": True,
        },
        {"writer_id": "", "version": 3, "parent_version": 1},  # 两个字段缺失
    ]
    kinds = {c.kind for c in detect_conflicts(rows)}
    assert "vacuous" in kinds


def test_five_fields_are_all_present_on_a_record():
    base = PlanRequest(city="xian", request_id="p")
    ledger = StateLedger(base)
    snap = ledger.read("w")
    result = ledger.commit("w", snap, replace(snap.request, hours=3.0), {"hours"})
    data = result.record.to_dict()
    for field in AUDIT_FIELDS:
        assert field in data, f"五字段缺 {field}"


def test_rejected_write_records_its_parent_and_reason():
    base = PlanRequest(city="xian", request_id="p")
    ledger = StateLedger(base, cas=True)
    a, b = ledger.read("a"), ledger.read("b")
    ledger.commit("a", a, replace(a.request, hours=2.0), {"hours"})
    refused = ledger.commit("b", b, replace(b.request, hours=4.0), {"hours"})
    assert refused.record.version is None
    assert refused.record.parent_version == 1
    assert refused.record.reason == "STALE_WRITE"


def test_a_single_writer_is_clean():
    """负对照：只有一个写者、没有分叉时，detector 不应报冲突。"""
    base = PlanRequest(city="xian", budget_cny=1500, request_id="p")
    ledger = StateLedger(base)
    for value in (1600, 1700, 1800):
        snap = ledger.read("solo")
        ledger.commit("solo", snap, replace(snap.request, budget_cny=value), {"budget_cny"})
    assert detect_conflicts(ledger.records) == []


def test_invalid_audit_field_count_is_a_hard_error():
    assert len(AUDIT_FIELDS) == 5
    with pytest.raises(TypeError):
        # 强制让签名检查生效：五字段模块不应接受第六个字段悄悄通过。
        WriteRecord(  # type: ignore[call-arg]
            "w", 2, 1, frozenset({"x"}), 1, True, "", "extra"
        )


def test_a_lying_write_set_is_caught_even_though_it_looks_complete():
    """写者改了 city 却声明 budget_cny：写集齐全但内容假，必须报 mismatch。"""
    base = PlanRequest(city="xian", budget_cny=1000, request_id="p")
    ledger = StateLedger(base)
    snap = ledger.read("liar")
    changed = replace(snap.request, city="beijing")
    ledger.commit("liar", snap, changed, frozenset({"budget_cny"}))

    rec = ledger.records[0]
    assert rec.complete, "五字段齐备，旧 detector 会误判为干净"
    kinds = {c.kind for c in detect_conflicts(ledger.records)}
    assert "write_set_mismatch" in kinds, "假写集必须可判"
    assert "undeclared=city" in rec.reason
    assert "phantom=budget_cny" in rec.reason


def test_an_underreported_write_set_is_caught():
    """改了两个字段只声明一个：漏报也要抓。"""
    base = PlanRequest(city="xian", budget_cny=1000, request_id="p")
    ledger = StateLedger(base)
    snap = ledger.read("w")
    ledger.commit("w", snap, replace(snap.request, city="beijing", budget_cny=2000), {"city"})
    kinds = {c.kind for c in detect_conflicts(ledger.records)}
    assert "write_set_mismatch" in kinds
    assert "undeclared=budget_cny" in ledger.records[0].reason


def test_an_honest_write_set_stays_clean():
    """负对照：声明与实际一致时不应误报 mismatch。"""
    base = PlanRequest(city="xian", budget_cny=1000, request_id="p")
    ledger = StateLedger(base)
    snap = ledger.read("w")
    ledger.commit("w", snap, replace(snap.request, budget_cny=2000), {"budget_cny"})
    assert detect_conflicts(ledger.records) == []


def test_changed_fields_ignores_request_id_but_sees_every_content_shape():
    """真实写集从两份状态算：忽略身份字段，覆盖数值/枚举/列表。"""
    before = PlanRequest(city="xian", budget_cny=1000, styles=["tang"], request_id="p")
    after = replace(before, request_id="q")  # 只换身份字段
    assert changed_fields(before, after) == frozenset()
    after = replace(before, city="chengdu", budget_cny=2000, styles=["song"])
    assert changed_fields(before, after) == frozenset({"city", "budget_cny", "styles"})


def test_a_stale_write_with_a_lying_set_keeps_both_reasons():
    """CAS 拒绝的写也校验写集：STALE_WRITE 和 mismatch 都要留痕。"""
    base = PlanRequest(city="xian", budget_cny=1000, request_id="p")
    ledger = StateLedger(base, cas=True)
    a, b = ledger.read("a"), ledger.read("b")
    ledger.commit("a", a, replace(a.request, hours=2.0), {"hours"})
    # b 改的是 city，却声明 hours（且是 stale）。
    refused = ledger.commit("b", b, replace(b.request, city="chengdu"), {"hours"})
    assert "STALE_WRITE" in refused.record.reason
    assert "WRITE_SET_MISMATCH" in refused.record.reason
    kinds = {c.kind for c in detect_conflicts(ledger.records)}
    assert "write_set_mismatch" in kinds
