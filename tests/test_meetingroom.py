"""The second-domain prototype must enforce rules travel does not have."""

from shotplan.domain_packs.meetingroom import ROOMS, Booking, validate


def _book(**overrides):
    values = dict(room_id="R1", date="2026-12-01", start="10:00", end="11:00", people=4)
    values.update(overrides)
    return Booking(**values)


def test_capacity_is_a_hard_rule():
    report = validate([_book(people=10)])
    assert report.hard_pass is False
    assert any(issue.code == "ROOM_CAPACITY" for issue in report.hard_issues)


def test_missing_equipment_is_a_hard_rule():
    report = validate([_book(room_id="R6", start="10:10", end="11:10", equipment=("projector",))])
    assert any(issue.code == "EQUIPMENT_MISSING" for issue in report.hard_issues)


def test_overlap_includes_setup_and_teardown():
    report = validate(
        [
            _book(start="10:00", end="11:00"),
            _book(start="11:10", end="12:00"),
        ]
    )
    assert any(issue.code == "ROOM_OVERLAP" for issue in report.hard_issues)


def test_a_clean_booking_passes():
    report = validate([_book()])
    assert report.hard_pass is True
    assert not report.hard_issues
    assert len(ROOMS) == 8
