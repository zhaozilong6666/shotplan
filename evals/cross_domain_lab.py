"""跨领域回归：旅拍 80 例 + 会议室 20 例，同一个命令。

P3 要证明的不是"会议室也能跑"，而是**同一套 IR、同一套验证器、同一套修复循环**
在第二个领域上成立。所以这个实验室不新增任何判定逻辑，只做三件比对：

1. 旅拍 80 例：`run_plan` 的验证器与 IR 验证器对硬错误的判定必须一致
   （P1 的 dual-run 结论在 P3 之后仍然成立，否则就是接线接坏了）；
2. 会议室 20 例：IR 路径的硬错误码集合必须等于用例的 `expect_hard`
   （与 `meetingroom_lab.py` 的直连路径同源，但走的是 IR）；
3. 两个领域的修复循环都必须给出**可解释的数字**：每个动作的冻结半径、
   可修复半径、用掉的算子名，且会议室用到的间隔必须是房间自己的
   撤场+布置，不是旅拍的 0。

第 3 条是这里唯一有真正新信息的一项。前两条只能说"没坏"，第 3 条才回答
"修复循环真的领域无关吗"。它同时也是回归：`_absorb` 曾把下一场排在前一场
结束的同一分钟，旅拍看不出来（转场缓冲已在 interval 内），会议室直接
ROOM_OVERLAP。这个实验室把那个缺陷钉在门禁上。

用法：
    python -m evals.cross_domain_lab --write
    python -m evals.cross_domain_lab --check
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from evals.run_eval import load_cases  # noqa: E402
from shotplan.agents import MockProvider  # noqa: E402
from shotplan.domain.models import PlanRequest  # noqa: E402
from shotplan.domain_packs.meetingroom import Booking, to_minutes  # noqa: E402
from shotplan.ir import repair_headroom, repairs_for, verify  # noqa: E402
from shotplan.ir.meeting import room_gap, same_room_successors  # noqa: E402
from shotplan.ir.meeting import to_ir as meeting_to_ir  # noqa: E402
from shotplan.ir.rules import validate_ir  # noqa: E402
from shotplan.ir.travel import to_ir as travel_to_ir  # noqa: E402
from shotplan.knowledge.tools import get_tools  # noqa: E402
from shotplan.pipeline import run_plan  # noqa: E402

DEFAULT_REPORT = REPO_ROOT / "docs" / "cross-domain-2026-12-17.md"
MEETING_CASES = REPO_ROOT / "evals" / "meetingroom" / "cases.jsonl"

# The six codes the travel IR rules implement. Compared as a set because the two
# validators order issues differently, and issue order is not a claim.
TRAVEL_CODES = {
    "TIME_OVERLAP",
    "MAKEUP_ORDER",
    "TRANSFER_BUFFER",
    "BUDGET_EXCEEDED",
    "MISSING_REQUIRED_LOCATION",
    "UNKNOWN_SOURCE_REF",
}

# Horizons are per-domain on purpose, but both are set to a full operating day
# rather than to "a plausible overrun". At 60 minutes every travel radius came
# back as 60.0 -- the search hit the cap on all 69 plans, so the number said
# nothing. 600/720 are the first values where no point is capped and where the
# answers stop moving: travel is identical at 600/900/1200, meeting at 720/900/1200,
# and the five pinned scenarios are identical from 400 to 2000.
TRAVEL_HORIZON = 600
MEETING_HORIZON = 720

@dataclass(frozen=True)
class RepairScenario:
    """One hand-built meeting case plus the numbers the shared loop must return.

    The 20 catalogue cases are almost all single-booking, so they can only show
    that verification works -- a single booking has nothing to repair. These
    five each pin one claim about the loop, and the expected numbers are
    assertions, not samples: if the loop changes behaviour, the gate goes red.
    """

    name: str
    bookings: tuple[tuple[str, str, str, int], ...]
    must_keep: tuple[str, ...]
    frozen: float
    repairable: float
    first_operators: tuple[str, ...]
    why: str


# R1 长安厅: setup 10, teardown 10, closes 18:00. So the contract's minimum gap
# is 20 minutes, and the last booking must end by 17:50.
REPAIR_SCENARIOS: list[RepairScenario] = [
    RepairScenario(
        name="MR-R1 四十分钟空档",
        bookings=(("R1", "09:10", "10:10", 6), ("R1", "10:50", "11:50", 4)),
        must_keep=(),
        frozen=20.0,
        repairable=360.0,
        first_operators=("顺延后续动作", "顺延后续动作"),
        why="空档 40 分，扣掉撤场+布置 20 分还剩 20 分：冻结半径必须正好是 20，"
        "多一分就说明 gap 没被扣，少一分就说明扣了两次",
    ),
    RepairScenario(
        name="MR-R2 正好撤场加布置",
        bookings=(("R1", "09:10", "10:10", 6), ("R1", "10:30", "11:30", 4)),
        must_keep=(),
        frozen=0.0,
        repairable=380.0,
        first_operators=("顺延后续动作", "顺延后续动作"),
        why="空档 20 分正好等于撤场+布置，一分钟都不剩：不重排扛不住 0 分钟，"
        "这正是 gap 参数的用武之处（见下面的间隔探针）",
    ),
    RepairScenario(
        name="MR-R3 撞闭馆",
        bookings=(("R1", "16:00", "17:00", 6), ("R1", "17:20", "17:50", 4)),
        must_keep=(),
        frozen=0.0,
        repairable=0.0,
        first_operators=("放弃下一段动作", ""),
        why="第二场已顶到 17:50（18:00 闭馆减 10 分撤场），顺延没有空间，"
        "只能放弃下一段：可修复半径必须是 0，而不是一个自信的数字",
    ),
    RepairScenario(
        name="MR-R4 必须保留",
        bookings=(("R1", "16:00", "17:00", 6), ("R1", "17:20", "17:50", 4)),
        must_keep=("R1",),
        frozen=0.0,
        repairable=0.0,
        first_operators=("", ""),
        why="与 MR-R3 同一组预约，但声明 R1 不能丢：唯一可行的那一档修复必须被拒，"
        "可修复半径从 50 掉到 0 —— 掉不下来就说明 must_keep 没生效",
    ),
    RepairScenario(
        name="MR-R5 不同房间同时间",
        bookings=(("R1", "10:00", "11:00", 6), ("R2", "10:00", "11:00", 8)),
        must_keep=(),
        frozen=345.0,
        repairable=345.0,
        first_operators=("", "顺延后续动作"),
        why="两个房间同时段不冲突：不该发明任何修复。长安厅的 410 分冻结半径是它自己的"
        "闭馆约束，雁塔厅晚 10 分钟开场所以是 345 —— 最弱一环取 345，两个数都不许被"
        "当成 horizon 上界",
    ),
]

# The one place where the gap parameter changes an answer rather than a label.
# Delaying the first booking by 25 minutes leaves MR-R2's second booking
# unshiftable (it would run past closing), so the only cheap repair is to shorten
# it from the front -- and shortening it to touch the previous booking's last
# minute is exactly what the room contract forbids.
GAP_PROBE_DELTA = 25


def known_refs() -> set[str]:
    tools = get_tools()
    refs = {f"locations.json#{item}" for city in tools.city_ids() for item in tools.location_ids(city)}
    refs |= {f"styles.json#{style['id']}" for style in tools.styles() if style.get("id")}
    return refs


def travel_rows() -> list[dict[str, Any]]:
    """Every travel case that produces a plan, judged twice."""
    provider = MockProvider(mode="good")
    refs = known_refs()
    rows: list[dict[str, Any]] = []
    for case in load_cases():
        result = run_plan(PlanRequest.from_dict(case["request"]), provider=provider, max_repairs=1)
        if result.status != "ok" or not result.plan.slots:
            rows.append({"id": case["id"], "generated": False, "agree": True, "codes": [], "repair": None})
            continue
        old = {issue.code for issue in result.validation.issues if issue.severity == "hard"} & TRAVEL_CODES
        ir = travel_to_ir(result.plan, result.request)
        new = {issue.code for issue in validate_ir(ir, refs).issues if issue.severity == "hard"} & TRAVEL_CODES
        report = repair_headroom(ir, lambda item: verify(item, refs), horizon=TRAVEL_HORIZON)
        rows.append(
            {
                "id": case["id"],
                "generated": True,
                "agree": old == new,
                "codes": sorted(old | new),
                "repair": {
                    "radius": report.repairable_radius,
                    "frozen": report.radius,
                    "actions": len(report.points),
                    "operators": sorted({point.action for point in report.points if point.action}),
                    # Hitting the horizon means "no failure inside the window",
                    # which is an upper bound, not a measurement. Marking it
                    # keeps a 60.0 from reading as "failed at 61 minutes".
                    "upper_bound": report.repairable_radius >= TRAVEL_HORIZON,
                },
            }
        )
    return rows


def _meeting_bookings(case: dict[str, Any]) -> list[Booking]:
    return [
        Booking(
            room_id=item["room_id"],
            date=item["date"],
            start=item["start"],
            end=item["end"],
            people=item["people"],
            equipment=tuple(item.get("equipment") or ()),
            break_minutes=item.get("break_minutes", 0),
        )
        for item in case["bookings"]
    ]


def meeting_rows() -> list[dict[str, Any]]:
    """The same 20 cases as `meetingroom_lab`, but judged through the IR."""
    rows: list[dict[str, Any]] = []
    for line in MEETING_CASES.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        case = json.loads(line)
        ir = meeting_to_ir(_meeting_bookings(case))
        report = verify(ir)
        actual = sorted({issue.code for issue in report.issues if issue.severity == "hard"})
        expected = sorted(case["expect_hard"])
        repair = repair_headroom(
            ir,
            verify,
            successors=same_room_successors,
            gap=room_gap,
            horizon=MEETING_HORIZON,
        )
        rows.append(
            {
                "id": case["id"],
                "match": actual == expected,
                "expected": expected,
                "actual": actual,
                "repair": {
                    "radius": repair.repairable_radius,
                    "frozen": repair.radius,
                    "actions": len(repair.points),
                    "operators": sorted({point.action for point in repair.points if point.action}),
                    "upper_bound": repair.repairable_radius >= MEETING_HORIZON,
                    "note": repair.notes[0] if repair.notes else "",
                },
            }
        )
    return rows


def _scenario_ir(scenario: RepairScenario):
    bookings = [
        Booking(room_id, "2026-12-01", start, end, people)
        for room_id, start, end, people in scenario.bookings
    ]
    return meeting_to_ir(bookings)


def repair_rows() -> list[dict[str, Any]]:
    """Run the five hand-built cases and compare against the pinned numbers.

    The operator asserted here is the *first* one that survives, at the first
    minute that needs repairing, not the last one the scan happened to reach.
    The last one moves with the horizon (a longer scan simply keeps going until
    every operator dies), so pinning it would pin the horizon instead of the
    behaviour. The first one is horizon-independent: measured identical at
    400/720/1440/3000.
    """
    rows: list[dict[str, Any]] = []
    for scenario in REPAIR_SCENARIOS:
        ir = _scenario_ir(scenario)
        report = repair_headroom(
            ir,
            verify,
            successors=same_room_successors,
            gap=room_gap,
            horizon=MEETING_HORIZON,
            must_keep=scenario.must_keep,
        )
        operators = _first_operators(scenario, ir, report)
        rows.append(
            {
                "name": scenario.name,
                "frozen": report.radius,
                "repairable": report.repairable_radius,
                "first_operators": operators,
                "expected_frozen": scenario.frozen,
                "expected_repairable": scenario.repairable,
                "expected_first_operators": scenario.first_operators,
                "ok": (
                    report.radius == scenario.frozen
                    and report.repairable_radius == scenario.repairable
                    and operators == scenario.first_operators
                ),
                "why": scenario.why,
            }
        )
    return rows


def _first_operators(scenario: RepairScenario, ir, report) -> tuple[str, ...]:
    """Per action, in plan order, the cheapest repair that works at ``frozen+1``."""
    order = {action.id: index for index, action in enumerate(ir.actions)}
    out: list[str] = []
    for point in sorted(report.points, key=lambda item: order[item.action_id]):
        index = order[point.action_id]
        delta = int(point.frozen) + 1
        names = [
            candidate.name
            for candidate in repairs_for(
                _delayed_ir(scenario, delta),
                index,
                delta,
                successors=same_room_successors,
                gap=room_gap,
                must_keep=scenario.must_keep,
            )
            if verify(candidate.ir).hard_pass
        ]
        out.append(names[0] if names else "")
    return tuple(out)


def _delayed_ir(scenario: RepairScenario, delta: int):
    """The scenario with its first booking pushed ``delta`` minutes later.

    Built from bookings rather than by shifting the IR so the probe depends only
    on the public surface: a delayed booking is just a booking that starts late.
    """
    first_room, first_start, first_end, first_people = scenario.bookings[0]
    late_start = to_minutes(first_start) + delta
    late_end = to_minutes(first_end) + delta
    bookings = [
        Booking(
            first_room,
            "2026-12-01",
            f"{late_start // 60:02d}:{late_start % 60:02d}",
            f"{late_end // 60:02d}:{late_end % 60:02d}",
            first_people,
        )
    ]
    bookings += [
        Booking(room_id, "2026-12-01", start, end, people)
        for room_id, start, end, people in scenario.bookings[1:]
    ]
    return meeting_to_ir(bookings)


def gap_probe() -> dict[str, Any]:
    """The same delay, repaired with and without the room's own gap.

    This is the only place where ``gap`` changes an answer instead of a label,
    so it is the only place that can prove the parameter is load-bearing.
    """
    delayed = _delayed_ir(REPAIR_SCENARIOS[1], GAP_PROBE_DELTA)  # MR-R2

    def viable(**kwargs: Any) -> list[str]:
        return [
            candidate.name
            for candidate in repairs_for(
                delayed,
                0,
                GAP_PROBE_DELTA,
                successors=same_room_successors,
                **kwargs,
            )
            if verify(candidate.ir).hard_pass
        ]

    with_gap = viable(gap=room_gap)
    without_gap = viable()
    return {
        "delta": GAP_PROBE_DELTA,
        "with_gap": with_gap,
        "without_gap": without_gap,
        # Without the gap the absorb operator either does not exist or produces
        # a booking that touches the previous one, which the referee rejects.
        # Either way it must not be viable -- that is the whole claim.
        "ok": "压缩下一段动作" in with_gap and "压缩下一段动作" not in without_gap,
    }


def run_lab() -> dict[str, Any]:
    travel = travel_rows()
    meeting = meeting_rows()
    return {
        "travel": travel,
        "meeting": meeting,
        "repair": repair_rows(),
        "gap_probe": gap_probe(),
        "travel_total": len(travel),
        "travel_generated": sum(1 for row in travel if row["generated"]),
        "travel_disagree": [row["id"] for row in travel if not row["agree"]],
        "meeting_total": len(meeting),
        "meeting_mismatch": [row["id"] for row in meeting if not row["match"]],
        "meeting_repairable": sum(1 for row in meeting if row["repair"]["actions"]),
    }


def render(result: dict[str, Any]) -> str:
    travel = result["travel"]
    meeting = result["meeting"]
    repair = result["repair"]
    probe = result["gap_probe"]
    lines = [
        "# 跨领域回归：旅拍 80 例 + 会议室 20 例",
        "",
        "同一命令跑两个领域：旅拍走 `run_plan` 的验证器与 IR 验证器双判，会议室只走 IR。",
        "会议室没有第二个验证器可比——IR 路径就是它的唯一路径，`meetingroom.validate`",
        "是被 `ir.meeting.validate_meeting_ir` 直接委托调用的，不是副本。",
        "",
        "## 旅拍",
        "",
        f"- 用例：{result['travel_total']} 例，其中 {result['travel_generated']} 例产出了方案",
        f"- 双判不一致：{len(result['travel_disagree'])} 例"
        + (f"（{', '.join(result['travel_disagree'])}）" if result["travel_disagree"] else ""),
        "",
        "| 用例 | 产出 | 双判一致 | 硬码 | 可修复半径 | 冻结半径 | 用到的算子 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in travel:
        item = row["repair"] or {}
        operators = "、".join(item.get("operators", [])) or "—"
        bound = "（上界）" if item.get("upper_bound") else ""
        lines.append(
            f"| {row['id']} | {'是' if row['generated'] else '否'} | "
            f"{'✓' if row['agree'] else '✗'} | {', '.join(row['codes']) or '—'} | "
            f"{item.get('radius', '—')}{bound} | {item.get('frozen', '—')} | {operators} |"
        )
    lines += [
        "",
        "## 会议室",
        "",
        f"- 用例：{result['meeting_total']} 例，"
        f"与预期一致 {result['meeting_total'] - len(result['meeting_mismatch'])} 例",
        f"- 有可修复动作的用例：{result['meeting_repairable']} 例",
        "",
        "| 用例 | 预期硬码 | 实际硬码 | 一致 | 可修复半径 | 冻结半径 | 用到的算子 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in meeting:
        item = row["repair"]
        operators = "、".join(item["operators"]) or "—"
        bound = "（上界）" if item.get("upper_bound") else ""
        lines.append(
            f"| {row['id']} | {', '.join(row['expected']) or '—'} | "
            f"{', '.join(row['actual']) or '—'} | {'✓' if row['match'] else '✗'} | "
            f"{item['radius']}{bound} | {item['frozen']} | {operators} |"
        )
    lines += [
        "",
        "## 修复循环：五个手搭用例",
        "",
        "上面 20 个用例几乎都是单场预约，只能证明验证器接上了——单场没有可修复的东西。",
        "下面五个用例各钉住一条关于修复循环的断言，期望值是断言不是样本：",
        "数字一变，门禁就红。",
        "",
        "「首用算子」是每个动作在**第一次需要修复的那一分钟**（冻结半径 + 1）里第一个存活的",
        "算子，按动作顺序排列。不用「扫描到的最后一个算子」是因为它随 horizon 漂移——扫描越长",
        "就越晚停下，最后一个存活算子自然越贵；首用算子实测在 horizon 400/720/1440/3000 下完全相同。",
        "",
        "| 用例 | 可修复半径 | 冻结半径 | 首用算子 | 与期望一致 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in repair:
        bound = "（上界）" if row["repairable"] >= MEETING_HORIZON else ""
        frozen_bound = "（上界）" if row["frozen"] >= MEETING_HORIZON else ""
        first = "、".join(item or "—" for item in row["first_operators"]) or "—"
        expected = "、".join(item or "—" for item in row["expected_first_operators"]) or "—"
        lines.append(
            f"| {row['name']} | {row['repairable']}{bound}（期望 {row['expected_repairable']}） | "
            f"{row['frozen']}{frozen_bound}（期望 {row['expected_frozen']}） | "
            f"{first}（期望 {expected}） | {'✓' if row['ok'] else '✗'} |"
        )
    lines += [
        "",
        "每条用例要钉的断言：",
        "",
    ]
    for row in repair:
        lines.append(f"- **{row['name']}**：{row['why']}")
    lines += [
        "",
        "## 间隔参数探针",
        "",
        f"MR-R2 的第一场延误 {probe['delta']} 分钟，同一组候选在两种间隔下判定的存活情况：",
        "",
        f"- 带房间间隔（撤场+布置）：{'、'.join(probe['with_gap']) or '—'}",
        f"- 间隔为 0（旅拍语义）：{'、'.join(probe['without_gap']) or '—'}",
        "",
        "这是 `gap` 唯一改变**答案**而不是标签的地方：`压缩下一段动作` 会把第二场压到紧贴",
        "第一场最后一分钟，房间合同要求撤场与布置，所以带间隔时它存活、不带间隔时它被裁判否决。",
        "如果哪天这个探针也变成两边都存活，说明间隔参数又被绕过了。",
        "",
        f"结论：{'✓ 间隔参数是承重的' if probe['ok'] else '✗ 间隔参数没有生效'}",
        "",
        "## 读法",
        "",
        "- **冻结半径**：不做任何修复、纯靠原有间隙能吸收的最大延误。会议室普遍比旅拍大，",
        "  因为房间之间本来就有空档，而旅拍的转场缓冲是算在 interval 里的硬需求。",
        "- **可修复半径**：修复循环介入后还能救回来的最大延误。两者之差就是这个领域的",
        "  “修复空间”，也是 P2 在旅拍上量的同一个量，现在会议室有了自己的数。",
        "- **算子**：`压缩下一段动作` 在会议室里只在还有富余空间时存活，一旦要吃掉撤场或",
        "  布置的分钟数就会被裁判否决（见间隔探针）。旅拍那边同理，只是它的转场缓冲本来",
        "  就算在 interval 里，所以“紧贴”在旅拍合法、在会议室非法——这就是 `gap` 的理由。",
        f"- 上面两张自动表里的「用到的算子」是扫描到 horizon 为止**最后一个**存活的算子，",
        f"  它会随 horizon（旅拍 {TRAVEL_HORIZON} / 会议室 {MEETING_HORIZON}）漂移，只当现象看；",
        "  要钉住行为的是下面五个用例的「首用算子」，它不随 horizon 变。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="重写报告")
    group.add_argument("--check", action="store_true", help="校验报告与实现一致")
    args = parser.parse_args(argv)

    result = run_lab()
    report = render(result)

    # Report the real violations before the stale-report symptom, for the same
    # reason `preflight_gen_lab` does: pointing at "stale" sends the next reader
    # to `--write`, which would bake broken numbers into the docs.
    problems = 0
    if result["travel_disagree"]:
        problems += len(result["travel_disagree"])
        print(
            f"旅拍双判不一致 {len(result['travel_disagree'])} 例：{', '.join(result['travel_disagree'])}",
            file=sys.stderr,
        )
    if result["meeting_mismatch"]:
        problems += len(result["meeting_mismatch"])
        print(
            f"会议室与预期不一致 {len(result['meeting_mismatch'])} 例：{', '.join(result['meeting_mismatch'])}",
            file=sys.stderr,
        )
    repair_off = [row["name"] for row in result["repair"] if not row["ok"]]
    if repair_off:
        problems += len(repair_off)
        print(f"修复用例与期望不一致 {len(repair_off)} 例：{'、'.join(repair_off)}", file=sys.stderr)
    if not result["gap_probe"]["ok"]:
        problems += 1
        print("间隔参数探针失败：去掉 gap 之后压缩算子依然存活", file=sys.stderr)

    if args.write:
        DEFAULT_REPORT.write_text(report, encoding="utf-8", newline="\n")
        print(f"wrote {DEFAULT_REPORT.relative_to(REPO_ROOT)}")
    else:
        if not DEFAULT_REPORT.exists():
            print(f"{DEFAULT_REPORT.name} 不存在，运行 --write", file=sys.stderr)
            return 1
        if DEFAULT_REPORT.read_text(encoding="utf-8") != report:
            print(f"{DEFAULT_REPORT.name} 与实现不一致，运行 --write", file=sys.stderr)
            return 1

    if problems:
        return 1

    print(
        f"cross-domain: travel {result['travel_generated']}/{result['travel_total']} plans dual-judged, "
        f"meeting {result['meeting_total']}/{result['meeting_total']} cases match, "
        f"{result['meeting_repairable']} meeting case(s) repairable, "
        f"repair {sum(1 for row in result['repair'] if row['ok'])}/{len(result['repair'])} scenarios as expected, "
        f"gap probe {'load-bearing' if result['gap_probe']['ok'] else 'INERT'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
