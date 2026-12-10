"""Keep the headline numbers in README truthful.

The repo already gates generated reports, gate counts, knowledge freshness and
snapshot hygiene. But claims like "80 cases / 200 blind briefs / 15 rules" were
still prose that nothing checked. This script derives each number from its
source of truth and fails if README drifts.

    python scripts/check_doc_claims.py
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
# The portfolio documents quote the same numbers as README, so they drifted the
# same way (780 tests / 40 gates / 91.29% survived several releases after the
# real values changed). They are checked too; a gate that only guards the file
# people read less is not a gate.
ALSO_CHECKED = (
    ROOT / "docs/quality-assurance.md",
    ROOT / "docs/portfolio/resume.md",
    ROOT / "docs/portfolio/interview-onepager.md",
    ROOT / "docs/portfolio/interview-notes.md",
)
sys.path.insert(0, str(ROOT / "src"))


def _jsonl(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            rows.append(json.loads(line))
    return rows


def _collected_tests() -> int:
    """Count the tests pytest would run, without running them.

    Collection costs ~2s here and is the only honest source for a number that has
    already been wrong by 150 in four documents at once. `-q` collapses the
    listing to one `tests/file.py: N` line per module, so the sum is exact and
    does not depend on the terminal width.
    """
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise SystemExit(
            "cannot collect the test suite; doc claims cannot be checked:\n"
            + result.stdout[-2000:]
            + result.stderr[-2000:]
        )
    total = 0
    for line in result.stdout.splitlines():
        match = re.match(r"^\S+\.py:\s*(\d+)\s*$", line.strip())
        if match:
            total += int(match.group(1))
    return total


def actuals() -> dict[str, int]:
    from shotplan.domain.constraints import RULES

    cases = [row for path in sorted((ROOT / "evals/cases").glob("*.jsonl")) for row in _jsonl(path)]
    challenge = [row for path in sorted((ROOT / "evals/challenge").glob("*.jsonl")) for row in _jsonl(path)]
    failures = _jsonl(ROOT / "evals/failures/cases.jsonl")
    locations = json.loads(
        (ROOT / "src/shotplan/knowledge/data/locations.json").read_text(encoding="utf-8")
    )
    adrs = len(list((ROOT / "docs/adr").glob("*.md")))
    infeasible = sum(1 for case in cases if case["group"] == "infeasible")
    return {
        "cases": len(cases),
        "planning_cases": len(cases) - infeasible,
        "infeasible_cases": infeasible,
        "challenge": len(challenge),
        "failures": len(failures),
        "rules": len(RULES),
        "hard_rules": sum(1 for rule in RULES if rule["severity"] == "hard"),
        "soft_rules": sum(1 for rule in RULES if rule["severity"] == "soft"),
        "cities": len(locations["cities"]),
        "adrs": adrs,
        "tests": _collected_tests(),
        # The gate count stays the business of `check_gate_count.py`: it reads
        # the same Makefile but scopes the regex to "N 道 CI 门禁", so it does not
        # misfire on the numbered gate list in README.
    }


def _number(text: str) -> int | None:
    """Arabic numeral or a Chinese one from 一 to 十.

    The prose writes both ("覆盖 8 座城市" and "覆盖八座城市"), so a digit-only
    pattern reads the second form as nothing and the claim goes unchecked --
    which is how "五座城市" survived while the knowledge base had eight.
    """
    digits = {c: i for i, c in enumerate("零一二三四五六七八九", start=0)}
    if text.isdigit():
        return int(text)
    if text == "十":
        return 10
    if text.startswith("十"):
        return 10 + digits.get(text[1:], 0)
    if text.endswith("十"):
        return digits.get(text[:-1], 0) * 10
    if len(text) == 2 and text[1] == "十":
        return digits.get(text[0], 0) * 10
    if len(text) == 1 and text in digits:
        return digits[text]
    return None


_NUM = r"(\d+|[零一二三四五六七八九十]+)"


def claims(text: str) -> list[tuple[str, int, str]]:
    """(claim name, declared number, matched text)."""
    # Patterns are deliberately specific. A loose `(\d+) 个用例` also matches
    # "在这 11 个用例上" and "其余 69 个用例", and `(\d+) 硬` matches a score
    # table cell "0.975 硬约束" -- both produced false failures in the first
    # version of this gate.
    patterns = {
        "cases": r"(?:建了|用了)?\s*(\d+)\s*个回归用例|(\d+)\s*个用例分四组",
        "planning_cases": r"其余\s*(\d+)\s*个用例|(\d+)\s*个用例需要生成方案",
        "infeasible_cases": r"(\d+)\s*个不可行用例|在这\s*(\d+)\s*个用例上",
        "challenge": r"(\d+)\s*个盲测\s*brief",
        "failures": r"(\d+)\s*条失败记录",
        "rules": r"(\d+)\s*条(?:确定性|可测试的)?规则",
        "hard_soft": r"(\d+)\s*条硬约束\s*\+\s*(\d+)\s*项软评分",
        # The old pattern only matched "城市从 N 个" and therefore never fired:
        # the prose says "覆盖八座城市" and "五座城市", and both the numeral
        # and the Chinese form have to be read or the check is decoration.
        "cities": rf"覆盖\s*{_NUM}\s*座城市|城市从\s*{_NUM}\s*个",
        "adrs": r"(\d+)\s*份\s*ADR",
        "tests": r"(\d+)\s*个单测|\*\*(\d+)\*\*\s*单测",
    }
    found: list[tuple[str, int, str]] = []
    for name, pattern in patterns.items():
        for match in re.finditer(pattern, text):
            groups = [g for g in match.groups() if g is not None]
            if name == "hard_soft":
                found.append(("hard_rules", int(groups[0]), match.group(0)))
                found.append(("soft_rules", int(groups[1]), match.group(0)))
            elif name == "cities":
                value = _number(groups[0])
                if value is not None:
                    found.append((name, value, match.group(0)))
            else:
                found.append((name, int(groups[0]), match.group(0)))
    return found


# Coverage needs a full run, so it cannot be derived in a 2-second gate. It is
# checked only for *agreement*: every document quoting a coverage number must
# quote the same one. The observed failure was four documents drifting apart,
# and disagreement is unambiguous evidence that at least one is wrong.
HANDWRITTEN = {
    # The shields badge writes the percent sign escaped (`coverage-90%25`), so
    # the badge form has to be matched too or it drifts unnoticed -- which is
    # exactly what happened with 91.29% surviving three releases after the
    # number moved to 90.
    "coverage": r"(\d+(?:\.\d+)?)\s*%\s*覆盖(?:率)?|coverage-(\d+(?:\.\d+)?)%25?",
}


def handwritten_claims(text: str) -> list[tuple[str, float, str]]:
    found: list[tuple[str, float, str]] = []
    for name, pattern in HANDWRITTEN.items():
        for match in re.finditer(pattern, text):
            value = next(g for g in match.groups() if g is not None)
            found.append((name, float(value), match.group(0)))
    return found


def main() -> int:
    values = actuals()
    problems: list[str] = []
    total_checked = 0
    reported: dict[str, dict[str, float]] = {}

    for path in (README, *ALSO_CHECKED):
        text = path.read_text(encoding="utf-8")
        found = claims(text)
        total_checked += len(found)
        for name, declared, raw in found:
            if declared != values[name]:
                problems.append(
                    f"{path.relative_to(ROOT).as_posix()}: {raw!r} says {declared}, "
                    f"source says {values[name]}"
                )
        for name, value, _ in handwritten_claims(text):
            reported.setdefault(name, {})[path.relative_to(ROOT).as_posix()] = value

    # Cross-document agreement on the numbers no source file can derive.
    for name, by_path in reported.items():
        distinct = set(by_path.values())
        if len(distinct) > 1:
            detail = ", ".join(f"{path}={value:g}" for path, value in sorted(by_path.items()))
            problems.append(f"documents disagree on {name}: {detail}")
        else:
            print(f"  {name} agreed in {len(by_path)} document(s): {next(iter(distinct)):g}")

    print("doc claims (source of truth): " + ", ".join(f"{k}={v}" for k, v in sorted(values.items())))
    print(f"checked {total_checked} numeric claims in {1 + len(ALSO_CHECKED)} documents")
    for problem in problems:
        print(f"  FAIL {problem}", file=sys.stderr)
    if not total_checked:
        print("  FAIL no numeric claims found -- did the documents change shape?", file=sys.stderr)
        return 1
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
