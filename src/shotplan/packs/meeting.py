"""会议室领域包：同一个内核的第二个实例。

规则完全不同——容量、设备、布置/撤场时间、房间开放时段——但内核要的东西一样：
一个 validate、一组目标、一个 perturb。**内核一行都不用改。**

两个通道：
- ``overrun``：这场会拖了多久（布置/撤场也跟着后移）；
- ``room_down``：这间房今天不能用（预订撞上 UNKNOWN_ROOM）。
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from ..core.packs import Perturbation
from ..domain.models import fmt_minutes, to_minutes
from ..domain_packs.meetingroom import ROOMS, Booking
from ..domain_packs.meetingroom import validate as meeting_validate


def _demo_bookings() -> list[Booking]:
    return [
        Booking("R1", "2026-12-08", "09:30", "10:30", 6, ("projector",)),
        Booking("R3", "2026-12-08", "10:00", "11:30", 18, ("projector", "audio")),
        Booking("R5", "2026-12-08", "14:00", "15:00", 3, ("whiteboard",)),
        Booking("R1", "2026-12-08", "14:00", "15:30", 8, ("projector",)),
    ]


def _split(state: Any) -> tuple[list[Booking], Any]:
    """状态有两种形状：只有预订（默认全部房间可用），或 (预订, 可用房间)。

    每个原语都必须先过这里。之前 overrun 的三个原语直接假定 list——
    而 room_down 的 perturb 返回的正是 tuple，于是「一间房停用后再延误」
    会崩在 'list' object has no attribute 'room_id'。形状不是调用方的约定，
    是这个包自己产出的两种状态之一。
    """
    if isinstance(state, tuple):
        bookings, rooms = state
        return list(bookings), rooms
    return list(state), ROOMS


def _wrap(bookings: list[Booking], rooms: Any, original: Any) -> Any:
    """按输入的形状回写：tuple 进 tuple 出，别把「房间停用」这个事实丢掉。"""
    return (bookings, rooms) if isinstance(original, tuple) else bookings


class MeetingPack:
    name = "meeting"
    channels = ("overrun", "room_down")
    unit = "分"
    discrete_channels = ("room_down",)

    def demo(self) -> Any:
        return _demo_bookings()

    def validate(self, state: Any) -> Any:
        bookings, rooms = _split(state)
        return meeting_validate(bookings, rooms)

    def targets(self, state: Any, channel: str) -> list[str]:
        bookings, rooms = _split(state)
        if channel == "overrun":
            return [str(index) for index in range(len(bookings))]
        if channel == "room_down":
            return sorted({booking.room_id for booking in bookings})
        return []

    def label(self, state: Any, target: str) -> str:
        # 目标到底是房间还是预订序号，由当前状态决定，不由 id 前缀决定：
        # 前缀推断在房间编号换一种写法时会静默错位。
        bookings, rooms = _split(state)
        room_ids = {room.id for room in rooms}
        if target in room_ids:
            return f"房间 {target} 今天不可用"
        if target.isdigit() and int(target) < len(bookings):
            booking = bookings[int(target)]
            return f"{booking.room_id} {booking.start}-{booking.end}（{booking.people} 人）"
        return f"未知目标 {target}"

    def perturb(self, state: Any, perturbation: Perturbation) -> Any | None:
        bookings, rooms = _split(state)
        if perturbation.channel == "overrun":
            try:
                index = int(perturbation.target)
            except (TypeError, ValueError):
                # 目标不是序号就是不可达，不是「崩给它看」。
                return None
            if not (0 <= index < len(bookings)):
                return None
            booking = bookings[index]
            try:
                end = to_minutes(booking.end) + int(perturbation.magnitude)
            except ValueError:
                return None
            if end > 23 * 60 + 59:
                return None
            bookings[index] = replace(booking, end=fmt_minutes(end))
            return _wrap(bookings, rooms, state)
        if perturbation.channel == "room_down":
            remaining = [room for room in rooms if room.id != perturbation.target]
            if len(remaining) == len(rooms):
                return None
            return bookings, remaining
        return None

