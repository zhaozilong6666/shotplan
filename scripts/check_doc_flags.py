"""Every `shotplan.cli <sub> --flag` the docs cite must actually parse.

`docs/FRAMEWORK.md` listed `plan --ir` as a P1 deliverable for weeks while the
flag did not exist. It was the only place the flag was mentioned, so no test,
no gate and no reader could notice: the promise was untypeable. A documented
flag is a contract with the reader, and the parser is the source of truth, so
this compares the two mechanically instead of trusting review.

    python scripts/check_doc_flags.py
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", ".mypy_cache", ".ruff_cache"}

# `python -m shotplan.cli plan --budget 100`, `SHOTPLAN_X=1 shotplan.cli serve`.
CALL = re.compile(r"shotplan\.cli\s+([a-z][a-z0-9-]*)")
# A bare code span naming a subcommand: `plan --ir`. FRAMEWORK.md used exactly
# this form when it promised `--ir` for weeks, and a prefix-only pattern would
# have missed the one citation that mattered.
SPAN = re.compile(r"`([^`\n]+)`")
FLAG = re.compile(r"--[a-z][a-z0-9-]+")


def parser_flags() -> dict[str, set[str]]:
    """Subcommand -> the option strings it accepts, straight from argparse.

    Reading the real parser (rather than grepping `add_argument`) is what makes
    this authoritative: aliases, inherited parents and defaults all come along
    for free, and the check cannot drift from the CLI it describes.
    """
    sys.path.insert(0, str(ROOT / "src"))
    from shotplan.cli import build_parser

    flags: dict[str, set[str]] = {}
    for action in build_parser()._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        for name, sub in action.choices.items():
            options: set[str] = set()
            for sub_action in sub._actions:
                options.update(sub_action.option_strings)
            flags[name] = options
    return flags


def citations(text: str, known: set[str]) -> list[tuple[str, str, str]]:
    """(subcommand, flag, the citation as written) for every documented call.

    Two forms count: a full `shotplan.cli <sub> --flag` invocation, and a bare
    code span that starts with a real subcommand (`plan --ir`). The bare form is
    not cosmetic -- it is the form FRAMEWORK.md used, so leaving it out would
    reproduce the blind spot this script exists to close.
    """
    found: list[tuple[str, str, str]] = []
    for line in text.splitlines():
        match = CALL.search(line)
        if match:
            # Stop at the table cell or code span boundary: a line can document
            # two different commands, and a neighbour's flags are not this one's.
            tail = line[match.start():]
            for stop in ("|", "`"):
                cut = tail.find(stop)
                if cut != -1:
                    tail = tail[:cut]
            for flag in FLAG.findall(tail):
                found.append((match.group(1), flag, tail.strip()))
        for span in SPAN.findall(line):
            words = span.split()
            if len(words) < 2 or words[0] not in known:
                continue
            for flag in FLAG.findall(span):
                found.append((words[0], flag, span.strip()))
    return found


def audit() -> tuple[list[str], int, int]:
    flags = parser_flags()
    problems: list[str] = []
    scanned = 0
    cited = 0
    for path in sorted(ROOT.rglob("*.md")):
        if SKIP_DIRS & set(path.relative_to(ROOT).parts):
            continue
        scanned += 1
        rel = path.relative_to(ROOT).as_posix()
        for subcommand, flag, citation in citations(path.read_text(encoding="utf-8"), set(flags)):
            cited += 1
            if subcommand not in flags:
                problems.append(f"{rel}: no such subcommand `{subcommand}` in: {citation}")
            elif flag not in flags[subcommand]:
                problems.append(
                    f"{rel}: `{subcommand}` has no {flag} in: {citation}"
                )
    return problems, scanned, cited


def main() -> int:
    problems, scanned, cited = audit()
    print(f"doc flags: {scanned} markdown file(s), {cited} flag citation(s)")
    for problem in problems:
        print("  FAIL " + problem)
    if problems:
        return 1
    print("every documented shotplan.cli flag parses")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
