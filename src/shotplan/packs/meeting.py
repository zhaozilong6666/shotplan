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


class MeetingPack:
    name = "meeting"
    channels = ("overrun", "room_down")
    unit = "分"
    discrete_channels = ("room_down",)

    def demo(self) -> Any:
        return _demo_bookings()

    def validate(self, state: Any) -> Any:
        # 状态有两种形状：只有预订（默认全部房间可用），或 (预订, 可用房间)。
        # 内核不关心这件事，它只把 perturb 的返回值原样递回来。
        if isinstance(state, tuple):
            bookings, rooms = state
            return meeting_validate(bookings, rooms)
        return meeting_validate(state)

    def targets(self, state: Any, channel: str) -> list[str]:
        if channel == "overrun":
            return [str(index) for index in range(len(state))]
        if channel == "room_down":
            return sorted({booking.room_id for booking in state})
        return []

    def label(self, state: Any, target: str) -> str:
        if target.startswith("R"):
            return f"房间 {target} 今天不可用"
        booking = state[int(target)]
        return f"{booking.room_id} {booking.start}-{booking.end}（{booking.people} 人）"

    def perturb(self, state: Any, perturbation: Perturbation) -> Any | None:
        bookings = list(state)
        if perturbation.channel == "overrun":
            index = int(perturbation.target)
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
            return bookings
        if perturbation.channel == "room_down":
            remaining = [room for room in ROOMS if room.id != perturbation.target]
            if len(remaining) == len(ROOMS):
                return None
            return bookings, remaining
        return None
