"""Keep the committed Plan IR JSON Schema equal to the dataclasses.

The schema exists for producers that are not this Python package: an external
agent, a TypeScript UI, a hand-written fixture. They cannot import
``shotplan.ir.model``, so they need a document. That document is the fourth
declaration of the same fields (dataclass, ``to_dict``, ``from_dict``, schema),
and the first three already drifted from each other once -- ``to_plan(to_ir(p))``
lost ``source_refs`` order for 69/69 plans while every rule check stayed green.

So the document is generated from the dataclasses and this gate holds it there:

    python scripts/build_ir_schema.py --write   # regenerate docs/plan-ir.schema.json
    python scripts/build_ir_schema.py --check    # fail if it is stale

``--check`` also validates every plan the offline suite can generate against the
freshly built schema. A schema that matches its own generator but rejects real
plans is worse than no schema: the file would be green and useless.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Both roots: `src` for the package, `ROOT` for `evals.*`. The Makefile runs
# gates as `python -m ...` from the repo root, but this file is also run by
# `python scripts/build_ir_schema.py`, where sys.path[0] is `scripts/`.
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from shotplan.ir.schema import build_schema, schema_text  # noqa: E402

TARGET = ROOT / "docs" / "plan-ir.schema.json"


def _real_plans() -> list[tuple[str, dict]]:
    """Every generatable plan in the offline suite, as ``(case_id, ir_dict)``."""
    from evals.run_eval import load_cases

    from shotplan.agents import MockProvider
    from shotplan.domain.models import PlanRequest
    from shotplan.ir.travel import to_ir
    from shotplan.pipeline import run_plan

    provider = MockProvider(mode="good")
    plans: list[tuple[str, dict]] = []
    for case in load_cases():
        result = run_plan(PlanRequest.from_dict(case["request"]), provider=provider, max_repairs=1)
        if result.status != "ok" or not result.plan.slots:
            continue
        plans.append((case["id"], to_ir(result.plan, result.request).to_dict()))
    return plans


def validate_real_plans() -> list[str]:
    """Problems where the schema and the code disagree about a real plan."""
    try:
        import jsonschema
    except ImportError:
        # Not a silent pass: the dependency is declared in the dev extra, and a
        # gate that skips itself when a dependency is missing is not a gate.
        return ["jsonschema is not installed (declared in [project.optional-dependencies].dev)"]

    schema = build_schema()
    validator = jsonschema.Draft202012Validator(schema)
    problems: list[str] = []
    plans = _real_plans()
    if not plans:
        problems.append("no generatable plans found -- the schema was never exercised")
    for case_id, payload in plans:
        for error in sorted(validator.iter_errors(payload), key=lambda item: list(item.absolute_path)):
            where = "/".join(str(part) for part in error.absolute_path) or "<root>"
            problems.append(f"{case_id} at {where}: {error.message}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true")
    group.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)

    text = schema_text()
    if args.write:
        TARGET.write_text(text, encoding="utf-8", newline="\n")
        print(f"ir schema: wrote {TARGET.relative_to(ROOT)} ({len(text)} chars)")

    stale = ""
    if TARGET.exists():
        current = TARGET.read_text(encoding="utf-8")
        if current != text:
            stale = f"{TARGET.relative_to(ROOT)} does not match the dataclasses; run --write"
    else:
        stale = f"{TARGET.relative_to(ROOT)} is missing; run --write"

    # Order matters for the reader: report the code/schema disagreement first.
    # If the file is merely stale, the obvious next move is `--write`, which
    # would bake a schema that rejects real plans into the repository.
    problems = validate_real_plans()
    for problem in problems:
        print(f"  FAIL {problem}", file=sys.stderr)
    if stale:
        print(f"  STALE {stale}", file=sys.stderr)
    print(
        f"ir schema: {len(json.loads(text)['$defs'])} definitions, "
        f"{len(_real_plans())} real plan(s) validated, "
        f"{len(problems)} schema violation(s)"
    )
    return 1 if problems or stale else 0


if __name__ == "__main__":
    raise SystemExit(main())
