"""Keep generated text files on the line endings the repository already stores.

`Path.write_text` defaults to `newline=None`, which on Windows translates every
`\\n` into `\\r\\n`. Generators that were never given `newline="\\n"` therefore
rewrite tracked files with CRLF while git keeps LF in the index. Git's own
`core.autocrlf` then hides the difference from `git diff`, but `git status`
still compares stat sizes -- so the worktree reported 192 modified files while
`git diff` could only show 35. That cost an afternoon to untangle, twice.

The rule this gate enforces: a tracked text file must use the ending it is
committed with. Two files are committed with CRLF on purpose (they were
generated on Windows before this rule existed); rewriting them would produce a
900-line diff that says nothing, so they are listed rather than silently fixed.
`docs/report-audit.md` used to be a third entry: its writer now passes
`newline="\n"`, so the file was converted once (172 lines, not 900) and dropped
from the set. That is the intended way out -- fix the writer, convert once,
remove the entry -- and it is why the set must only shrink.

    python scripts/check_line_endings.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Committed with CRLF. Do not add new entries: fix the writer instead.
CRLF_BY_DESIGN = {
    "docs/mutation-report.md",
    "evals/mutation.json",
}

# Binary-ish suffixes that may legitimately contain the bytes 0d 0a.
SKIP_SUFFIXES = {
    ".pyc", ".db", ".sqlite", ".png", ".jpg", ".jpeg", ".gif", ".ico",
    ".zip", ".gz", ".whl", ".pdf", ".woff", ".woff2", ".ttf",
}


def _git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8"
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def audit() -> tuple[list[str], int]:
    """Tracked text files whose worktree endings differ from the index."""
    problems: list[str] = []
    scanned = 0
    for line in _git("ls-files", "--eol").splitlines():
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        flags, path = parts[0], parts[1].strip()
        if not path or Path(path).suffix.lower() in SKIP_SUFFIXES:
            continue
        index_end = "crlf" if "i/crlf" in flags else "lf" if "i/lf" in flags else ""
        work_end = "crlf" if "w/crlf" in flags else "lf" if "w/lf" in flags else ""
        if not index_end or not work_end:
            continue  # mixed or unspecified: git cannot tell us anything useful
        scanned += 1
        if index_end == work_end:
            continue
        problems.append(
            f"{path}: index={index_end} worktree={work_end}"
            + (" (CRLF is by design here -- restore it)" if path in CRLF_BY_DESIGN else "")
        )
    return problems, scanned


def untracked_generated_docs() -> list[str]:
    """Untracked docs/*.md that carry CRLF and would import the problem on commit."""
    found: list[str] = []
    tracked = set(_git("ls-files").split())
    for path in sorted((ROOT / "docs").glob("*.md")):
        rel = path.relative_to(ROOT).as_posix()
        if rel in tracked or rel in CRLF_BY_DESIGN:
            continue
        try:
            if b"\r\n" in path.read_bytes():
                found.append(f"{rel}: untracked and CRLF -- regenerate with newline=\"\\n\"")
        except OSError:
            continue
    return found


def main() -> int:
    problems, scanned = audit()
    drift = untracked_generated_docs()
    print(
        f"line endings: {scanned} tracked text file(s), "
        f"{len(problems)} ending mismatch(es), {len(drift)} untracked CRLF doc(s)"
    )
    for path in sorted(CRLF_BY_DESIGN):
        print(f"  CRLF by design (not rewritten): {path}")
    for problem in problems + drift:
        print(f"  FAIL {problem}", file=sys.stderr)
    return 1 if (problems or drift) else 0


if __name__ == "__main__":
    raise SystemExit(main())
