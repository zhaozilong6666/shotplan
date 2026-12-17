"""Meeting rooms as a second adapter on the neutral IR.

This is the P3 payload. The room pack already had its own validator
(`domain_packs/meetingroom.py`) and its own robustness pack
(`packs/meeting.py`); what it did not have was the IR, so it could not use the
shared verifier entry point or the shared repair loop. Both of those now exist,
and this module is the only new code the second domain needed.

The design rule held throughout: **do not re-implement a rule here.** Every
hard code comes from `meetingroom.validate`, reached by rebuilding `Booking`
objects from IR actions and `Room` objects from IR resources. If the room
contract changes, this adapter keeps working; if the adapter starts disagreeing
with the referee, the cross-domain lab goes red.

Two domain facts live in the IR and not in the adapter, because the repair loop
needs them:

* the room contract travels as **resource attributes**, so a plan is verifiable
  from the IR alone and an unknown room stays distinguishable from a known one;
* each booking carries its `date`, `people`, `equipment` and `break_minutes` in
  **action attributes**, because capacity and equipment are rules travel has no
  analogue for.

Setup and teardown are *not* folded into the action interval. They are room
properties applied around the booking, which is why two bookings that look
adjacent on paper still collide -- and why the interval must stay the meeting
itself.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ..domain.models import ValidationReport, fmt_minutes, to_minutes
from ..domain_packs.meetingroom import ROOMS, Booking, Room
from ..domain_packs.meetingroom import validate as meeting_validate
from .constraints import Constraint
from .model import Action, Interval, PlanIR, Resource


def _room_resource(room: Room) -> Resource:
    return Resource(
        id=room.id,
        kind="room",
        label=room.name,
        attributes={
            "capacity": room.capacity,
            "open_time": room.open_time,
            "close_time": room.close_time,
            "setup_minutes": room.setup_minutes,
            "teardown_minutes": room.teardown_minutes,
            "equipment": sorted(room.equipment),
        },
    )


def rooms_from_ir(ir: PlanIR) -> list[Room]:
    """Rebuild the room contract from resources.

    A resource without a ``capacity`` attribute is a room the plan names but the
    catalogue does not know. It is kept out of the rebuilt catalogue on purpose:
    the validator then reports ``UNKNOWN_ROOM``, which is the same verdict the
    direct path gives. Dropping the resource instead would make the IR
    structurally invalid and hide the real problem behind an adapter error.
    """
    out: list[Room] = []
    for resource in ir.resources:
        if resource.kind != "room" or "capacity" not in resource.attributes:
            continue
        attrs = resource.attributes
        out.append(
            Room(
                id=resource.id,
                name=resource.label or resource.id,
                capacity=int(attrs["capacity"]),
                open_time=str(attrs.get("open_time", "00:00")),
                close_time=str(attrs.get("close_time", "23:59")),
                setup_minutes=int(attrs.get("setup_minutes", 0)),
                teardown_minutes=int(attrs.get("teardown_minutes", 0)),
                equipment=frozenset(str(item) for item in attrs.get("equipment", [])),
            )
        )
    return out


def bookings_from_ir(ir: PlanIR) -> list[Booking]:
    """IR actions -> the booking shape the room validator already understands."""
    out: list[Booking] = []
    for action in sorted(ir.actions, key=lambda item: item.interval.start_min):
        attrs = action.attributes
        out.append(
            Booking(
                room_id=action.resource_ids[0] if action.resource_ids else "",
                date=str(attrs.get("date", "")),
                start=fmt_minutes(action.interval.start_min),
                end=fmt_minutes(action.interval.end_min),
                people=int(attrs.get("people", 0)),
                equipment=tuple(str(item) for item in attrs.get("equipment", [])),
                break_minutes=int(attrs.get("break_minutes", 0)),
            )
        )
    return out


def validate_meeting_ir(ir: PlanIR) -> ValidationReport:
    """The shared verifier entry point, with the room contract plugged in.

    Deliberately a delegation and not a rewrite: two copies of a rule is how a
    dual-run check stops meaning anything.
    """
    ir.validate()
    if ir.domain != "meeting":
        raise ValueError(f"meeting verifier cannot judge domain {ir.domain!r}")
    return meeting_validate(bookings_from_ir(ir), rooms_from_ir(ir))


def to_ir(
    bookings: Iterable[Booking],
    *,
    request: Any = None,
    rooms: Iterable[Room] = ROOMS,
) -> PlanIR:
    """Bookings -> IR. Resource attributes carry the room contract."""
    catalogue = {room.id: room for room in rooms}
    items = sorted(bookings, key=lambda item: (item.date, to_minutes(item.start)))

    resources: dict[str, Resource] = {}
    actions: list[Action] = []
    for index, booking in enumerate(items, 1):
        room = catalogue.get(booking.room_id)
        if booking.room_id not in resources:
            resources[booking.room_id] = (
                _room_resource(room) if room is not None else Resource(booking.room_id, "room", booking.room_id)
            )
        actions.append(
            Action(
                id=f"b_{index}",
                kind="meeting",
                label=f"{room.name if room else booking.room_id} {booking.start}-{booking.end}",
                interval=Interval(to_minutes(booking.start), to_minutes(booking.end)),
                resource_ids=(booking.room_id,),
                attributes={
                    "date": booking.date,
                    "people": booking.people,
                    "equipment": list(booking.equipment),
                    "break_minutes": booking.break_minutes,
                },
            )
        )

    constraints: list[Constraint] = []
    dates = sorted({booking.date for booking in items})
    if len(dates) == 1:
        constraints.append(Constraint("c_date", "date", "eq", dates[0], scope="plan"))
    if request is not None:
        constraints.append(Constraint("c_room", "room_id", "eq", getattr(request, "room_id", ""), scope="plan"))
        constraints.append(Constraint("c_people", "people", "lte", getattr(request, "people", 0), scope="plan"))

    return PlanIR(
        domain="meeting",
        actions=actions,
        resources=list(resources.values()),
        constraints=constraints,
        metadata={"room_count": len(resources), "booking_count": len(actions)},
    )


def to_bookings(ir: PlanIR) -> list[Booking]:
    """IR -> bookings, so the round-trip can be asserted instead of assumed."""
    if ir.domain != "meeting":
        raise ValueError(f"meeting adapter cannot render domain {ir.domain!r}")
    return bookings_from_ir(ir)


def same_room_successors(ir: PlanIR, index: int) -> list[int]:
    """Only later bookings in the same room on the same date are disturbed.

    This is the one place where the second domain genuinely differs from travel:
    a delay in R1 does not move a meeting in R3. Using travel's
    "everything after me" rule would push unrelated bookings and then report a
    repair for a conflict the domain never had.
    """
    action = ir.actions[index]
    room = action.resource_ids[0] if action.resource_ids else ""
    date = str(action.attributes.get("date", ""))
    return [
        position
        for position in range(index + 1, len(ir.actions))
        if (ir.actions[position].resource_ids[0] if ir.actions[position].resource_ids else "") == room
        and str(ir.actions[position].attributes.get("date", "")) == date
    ]


def room_gap(ir: PlanIR, before: int, after: int) -> int:
    """Slack the room contract needs between two consecutive bookings.

    The previous booking must be struck and the next one set up, so "adjacent"
    is not legal here even though it is legal in travel. Derived from the same
    resource attributes the verifier reads, so the repair loop cannot disagree
    with the referee about how much slack exists.
    """
    rooms = {resource.id: resource for resource in ir.resources}

    def _minutes(action: Action, key: str) -> int:
        room_id = action.resource_ids[0] if action.resource_ids else ""
        resource = rooms.get(room_id)
        if resource is None:
            return 0
        return int(resource.attributes.get(key, 0))

    return _minutes(ir.actions[before], "teardown_minutes") + _minutes(ir.actions[after], "setup_minutes")
