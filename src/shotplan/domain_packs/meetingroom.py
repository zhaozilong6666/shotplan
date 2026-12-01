"""A thin second-domain pack: meeting rooms, not photo shoots.

This is the P2 prototype from ADR 0020. It deliberately reuses the core
`ValidationIssue` / `ValidationReport` contract and `to_minutes`, but keeps
its own rules and data. Nothing in the travel pipeline is changed.

The point is not "meeting rooms are a product". It is to test whether the
*shape* of the judgement -- hard constraints, soft warnings, executable
intervals, a report -- survives a different domain with rules travel does not
have (capacity, setup/teardown, equipment).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ..domain.models import ValidationIssue, ValidationReport, to_minutes

HARD = "hard"
SOFT = "soft"


@dataclass(frozen=True)
class Room:
    id: str
    name: str
    capacity: int
    open_time: str
    close_time: str
    setup_minutes: int
    teardown_minutes: int
    equipment: frozenset[str]


@dataclass(frozen=True)
class Booking:
    room_id: str
    date: str
    start: str
    end: str
    people: int
    equipment: tuple[str, ...] = ()
    break_minutes: int = 0


@dataclass(frozen=True)
class MeetingRequest:
    """A request-level view, kept separate from a booking for feasibility."""

    room_id: str
    date: str
    start: str
    end: str
    people: int
    equipment: tuple[str, ...] = ()


ROOMS: tuple[Room, ...] = (
    Room("R1", "长安厅", 8, "09:00", "18:00", 10, 10, frozenset({"projector", "whiteboard"})),
    Room("R2", "雁塔厅", 12, "09:00", "17:00", 15, 15, frozenset({"projector", "video"})),
    Room("R3", "曲江厅", 20, "09:00", "20:00", 20, 20, frozenset({"projector", "audio"})),
    Room("R4", "大明宫", 30, "09:00", "18:00", 30, 30, frozenset({"projector", "audio", "stage"})),
    Room("R5", "小会议室", 4, "08:00", "20:00", 5, 5, frozenset({"whiteboard"})),
    Room("R6", "创意空间", 10, "10:00", "19:00", 10, 10, frozenset({"whiteboard", "video"})),
    Room("R7", "董事会议室", 6, "09:00", "18:00", 10, 10, frozenset({"projector", "video"})),
    Room("R8", "路演厅", 50, "08:00", "21:00", 25, 25, frozenset({"projector", "audio", "stage"})),
)

BY_ID = {room.id: room for room in ROOMS}


def _issue(code: str, message: str, *, actual: str = "", expected: str = "", suggestion: str = "") -> ValidationIssue:
    return ValidationIssue(
        code=code,
        severity=HARD,
        message=message,
        actual=actual,
        expected=expected,
        suggestion=suggestion,
    )


def validate(bookings: Iterable[Booking], rooms: Iterable[Room] = ROOMS) -> ValidationReport:
    """Validate a day's bookings against the room contract.

    Same report shape as the travel validator; different rules. Overlap is
    checked with setup/teardown included, because two meetings that look
    adjacent on paper can still collide while the room is being reset.
    """
    rooms_by_id = {room.id: room for room in rooms}
    items = list(bookings)
    issues: list[ValidationIssue] = []

    for booking in items:
        room = rooms_by_id.get(booking.room_id)
        if room is None:
            issues.append(_issue("UNKNOWN_ROOM", f"房间不存在：{booking.room_id}", actual=booking.room_id))
            continue
        try:
            start = to_minutes(booking.start)
            end = to_minutes(booking.end)
            open_at = to_minutes(room.open_time)
            close_at = to_minutes(room.close_time)
        except ValueError:
            issues.append(_issue("BAD_TIME", f"时间格式非法：{booking.start}-{booking.end}"))
            continue

        if end <= start:
            issues.append(_issue("BAD_INTERVAL", f"结束时间必须晚于开始时间：{booking.start}-{booking.end}"))
        if end - start < 30:
            issues.append(_issue("TOO_SHORT", f"会议至少 30 分钟，实际 {end - start} 分钟"))
        if booking.people > room.capacity:
            issues.append(_issue(
                "ROOM_CAPACITY",
                f"{room.name} 容量 {room.capacity} 人，预订 {booking.people} 人",
                actual=f"{booking.people} 人",
                expected=f"≤ {room.capacity} 人",
                suggestion="换更大的房间或拆分为两场",
            ))
        missing = sorted(set(booking.equipment) - room.equipment)
        if missing:
            issues.append(_issue(
                "EQUIPMENT_MISSING",
                f"{room.name} 缺少设备：{', '.join(missing)}",
                actual=", ".join(sorted(room.equipment)) or "无",
                expected=", ".join(missing),
                suggestion="换有设备的房间，或自带设备",
            ))
        if start - room.setup_minutes < open_at:
            issues.append(_issue(
                "SETUP_OUTSIDE_HOURS",
                f"布置需要 {room.setup_minutes} 分钟，{booking.start} 前房间未开放",
                expected=f"开始不早于 {room.open_time} 加布置时间",
            ))
        if end + room.teardown_minutes > close_at:
            issues.append(_issue(
                "TEARDOWN_OUTSIDE_HOURS",
                f"撤场需要 {room.teardown_minutes} 分钟，{booking.end} 后房间已关闭",
                expected=f"结束不晚于 {room.close_time} 减撤场时间",
            ))
        if end - start > 120 and booking.break_minutes < 10:
            issues.append(ValidationIssue(
                code="NO_BREAK",
                severity=SOFT,
                message=f"超过 2 小时的会议只有 {booking.break_minutes} 分钟休息",
                suggestion="至少安排 10 分钟休息",
            ))
        if room.capacity and booking.people / room.capacity > 0.9:
            issues.append(ValidationIssue(
                code="CAPACITY_TIGHT",
                severity=SOFT,
                message=f"上座率 {booking.people / room.capacity:.0%}，接近容量上限",
                suggestion="留出 10% 余量，或换更大的房间",
            ))

    # Overlap includes setup/teardown, and only compares same room + date.
    for i, first in enumerate(items):
        first_room = rooms_by_id.get(first.room_id)
        if first_room is None:
            continue
        try:
            first_start = to_minutes(first.start) - first_room.setup_minutes
            first_end = to_minutes(first.end) + first_room.teardown_minutes
        except ValueError:
            continue
        for second in items[i + 1 :]:
            if first.room_id != second.room_id or first.date != second.date:
                continue
            try:
                second_start = to_minutes(second.start) - first_room.setup_minutes
                second_end = to_minutes(second.end) + first_room.teardown_minutes
            except ValueError:
                continue
            if first_start < second_end and second_start < first_end:
                issues.append(_issue(
                    "ROOM_OVERLAP",
                    f"{first_room.name} 在 {first.date} 有两场时间重叠（含布置/撤场）",
                    actual=f"{first.start}-{first.end} / {second.start}-{second.end}",
                    suggestion="顺延其中一场，或换房间",
                ))

    hard = [issue for issue in issues if issue.severity == HARD]
    soft = [issue for issue in issues if issue.severity == SOFT]
    score = max(0.0, 1.0 - 0.05 * len(soft))
    return ValidationReport(
        issues=issues,
        scores={"hard": float(len(hard)), "soft": float(len(soft))},
        score=score,
        hard_pass=not hard,
    )
