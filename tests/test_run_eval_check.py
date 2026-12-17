"""The --check gate must verify the checked-in report without rewriting it."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from evals import run_eval  # noqa: E402


def _args(*extra: str) -> list[str]:
    return ["--quiet", *extra]


def test_check_passes_and_leaves_the_report_untouched(tmp_path: Path):
    report = tmp_path / "eval-report.md"
    out = tmp_path / "latest.json"
    assert run_eval.main(_args("--write-report", "--report-path", str(report),
                               "--out", str(out))) == 0
    written = report.read_bytes()

    assert run_eval.main(_args("--check", "--report-path", str(report),
                               "--out", str(out))) == 0
    assert report.read_bytes() == written, "--check must not rewrite the report"


def test_check_fails_on_a_stale_report(tmp_path: Path):
    report = tmp_path / "eval-report.md"
    out = tmp_path / "latest.json"
    assert run_eval.main(_args("--write-report", "--report-path", str(report),
                               "--out", str(out))) == 0
    report.write_text(
        report.read_text(encoding="utf-8") + "\n<!-- drift -->\n",
        encoding="utf-8",
        newline="\n",
    )

    assert run_eval.main(_args("--check", "--report-path", str(report),
                               "--out", str(out))) == 1


def test_check_fails_when_the_report_is_missing(tmp_path: Path):
    out = tmp_path / "latest.json"
    assert run_eval.main(_args("--check", "--report-path", str(tmp_path / "none.md"),
                               "--out", str(out))) == 1
