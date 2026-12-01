"""Run the meeting-room DomainPack prototype on 20 cases."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from shotplan.domain_packs.meetingroom import Booking, validate

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "evals" / "meetingroom" / "cases.jsonl"


def run(cases_path: Path) -> list[dict[str, object]]:
    rows = []
    for line in cases_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        case = json.loads(line)
        bookings = [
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
        report = validate(bookings)
        actual = sorted({issue.code for issue in report.issues if issue.severity == "hard"})
        expected = sorted(case["expect_hard"])
        rows.append(
            {
                "id": case["id"],
                "pass": actual == expected,
                "expected": expected,
                "actual": actual,
                "hard_pass": report.hard_pass,
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, default=CASES)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    rows = run(args.cases)
    passed = sum(bool(row["pass"]) for row in rows)
    print(f"meetingroom: {passed}/{len(rows)} cases match expected hard codes")
    for row in rows:
        if not row["pass"]:
            print(f"  {row['id']}: expected {row['expected']} actual {row['actual']}")
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
