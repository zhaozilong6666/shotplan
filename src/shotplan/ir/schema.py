"""The structural JSON Schema for Plan IR, derived from the dataclasses.

Two different questions, two different mechanisms:

- ``PlanIR.validate()`` answers *"is this IR self-consistent?"* -- unique ids,
  references that resolve, a non-empty constraint field. Those are relational
  facts no JSON Schema can express.
- This module answers *"can a non-Python producer write an IR we will accept?"*
  -- field names, types, enums, required keys, nothing unknown. That is a
  structural fact ``validate()`` cannot express either, because by the time it
  runs the payload has already been coerced by ``from_dict`` (``int(raw[...])``
  happily turns ``"300"`` into ``300``, so a type error upstream becomes a
  silent fix here).

The schema is **generated**, not hand-written. A hand-copied schema is a second
declaration of the same fields, and the two drift: someone adds a field to
``Action``, ``to_dict`` emits it, the schema says ``additionalProperties:
false``, and every consumer that validates rejects valid plans. So the field
list is read from ``dataclasses.fields`` and the per-field fragments live in
``_SPECS``; ``_object_schema`` refuses to build a class whose field has no
fragment, and ``tests/test_ir_schema.py`` asserts the mapping covers every
field in both directions.

Zero runtime dependencies on purpose: ``build_schema`` returns a plain dict and
nothing here imports ``jsonschema``. The package declares ``dependencies = []``
and a schema generator is not a reason to break that. The *checking* side
(``evals/ir_schema_lab.py``, the tests) does import ``jsonschema``, and it is a
dev dependency for exactly that reason.
"""

from __future__ import annotations

import dataclasses
import json
from typing import Any

from .constraints import HARDNESS, OPS, Constraint
from .model import SCHEMA_VERSION, Action, Dependency, Evidence, Interval, PlanIR, Resource

SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"
SCHEMA_ID = "https://shotplan.dev/schema/plan-ir-1.json"

_STRING: dict[str, Any] = {"type": "string"}
_INT: dict[str, Any] = {"type": "integer"}
_STR_LIST: dict[str, Any] = {"type": "array", "items": {"type": "string"}}
_OBJECT: dict[str, Any] = {"type": "object"}

# One fragment per dataclass field. Bounds are copied from the code, not from
# what would be nice: `cost_cny` has no minimum because `Action` enforces none,
# and a schema stricter than the code rejects payloads the planner really emits.
_SPECS: dict[type, dict[str, dict[str, Any]]] = {
    Interval: {
        "start_min": {"type": "integer", "minimum": 0, "maximum": 24 * 60,
                      "description": "Minutes from midnight."},
        "end_min": {"type": "integer", "minimum": 0, "maximum": 24 * 60,
                    "description": "Minutes from midnight; must exceed start_min (checked by Interval, not here)."},
    },
    Resource: {
        "id": {"type": "string", "minLength": 1},
        "kind": _STRING,
        "label": _STRING,
        "attributes": _OBJECT,
    },
    Action: {
        "id": {"type": "string", "minLength": 1},
        "kind": {"type": "string", "minLength": 1},
        "label": _STRING,
        "interval": {"$ref": "#/$defs/interval"},
        "resource_ids": _STR_LIST,
        "cost_cny": _INT,
        "source_refs": _STR_LIST,
        "notes": _STRING,
        "attributes": _OBJECT,
    },
    Dependency: {
        "before": {"type": "string", "minLength": 1},
        "after": {"type": "string", "minLength": 1},
        "kind": _STRING,
        "min_gap_min": _INT,
    },
    Evidence: {
        "id": {"type": "string", "minLength": 1},
        "kind": {"type": "string", "minLength": 1},
        "ref": {"type": "string", "minLength": 1},
        "detail": _STRING,
    },
    Constraint: {
        "id": {"type": "string", "minLength": 1},
        # `PlanIR.validate()` rejects an empty field explicitly, so the schema
        # says the same thing; this is one of the few places both can agree.
        "field": {"type": "string", "minLength": 1},
        "op": {"type": "string", "enum": list(OPS)},
        "value": {
            "description": (
                "Operator-dependent: a scalar for eq/neq/lte/gte, a list for "
                "in/not_in/contains_all/excludes_all."
            ),
            "anyOf": [
                {"type": "string"},
                {"type": "number"},
                {"type": "boolean"},
                {"type": "array", "items": {"type": ["string", "number", "boolean"]}},
            ],
        },
        "hardness": {"type": "string", "enum": list(HARDNESS)},
        "scope": _STRING,
        "provenance": _STRING,
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
    PlanIR: {
        "schema_version": {"type": "string", "const": SCHEMA_VERSION},
        "domain": {"type": "string", "minLength": 1},
        "actions": {"type": "array", "items": {"$ref": "#/$defs/action"}},
        "resources": {"type": "array", "items": {"$ref": "#/$defs/resource"}},
        "dependencies": {"type": "array", "items": {"$ref": "#/$defs/dependency"}},
        "constraints": {"type": "array", "items": {"$ref": "#/$defs/constraint"}},
        "assumptions": _STR_LIST,
        "evidence": {"type": "array", "items": {"$ref": "#/$defs/evidence"}},
        "metadata": _OBJECT,
    },
}

# `$defs` name per class. The root schema inlines PlanIR's own properties and
# refers to everything else, so a consumer can validate a single Action too.
_DEF_NAMES: dict[type, str] = {
    Interval: "interval",
    Resource: "resource",
    Action: "action",
    Dependency: "dependency",
    Evidence: "evidence",
    Constraint: "constraint",
}


def _required(cls: type) -> list[str]:
    """Fields with no default: the keys a payload cannot omit."""
    return [
        item.name
        for item in dataclasses.fields(cls)
        if item.default is dataclasses.MISSING and item.default_factory is dataclasses.MISSING
    ]


def _object_schema(cls: type) -> dict[str, Any]:
    specs = _SPECS[cls]
    names = [item.name for item in dataclasses.fields(cls)]
    missing = [name for name in names if name not in specs]
    if missing:
        # Loud on purpose: a field without a fragment would silently drop out of
        # the schema, and `additionalProperties: false` would then reject the
        # payloads `to_dict` produces. Failing here makes the omission a build
        # error instead of a runtime surprise for an external producer.
        raise RuntimeError(f"{cls.__name__} has fields with no schema fragment: {missing}")
    extra = [name for name in specs if name not in names]
    if extra:
        raise RuntimeError(f"{cls.__name__} schema fragments name fields that do not exist: {extra}")
    return {
        "type": "object",
        "properties": {name: specs[name] for name in names},
        "required": _required(cls),
        "additionalProperties": False,
    }


def build_schema() -> dict[str, Any]:
    """The JSON Schema document for ``SCHEMA_VERSION``. Deterministic."""
    root = _object_schema(PlanIR)
    defs = {name: _object_schema(cls) for cls, name in _DEF_NAMES.items()}
    return {
        "$schema": SCHEMA_DIALECT,
        "$id": SCHEMA_ID,
        "title": f"ShotPlan Plan IR ({SCHEMA_VERSION})",
        "description": (
            "Structural contract for the domain-neutral Plan IR. Relational rules "
            "(unique ids, resolvable references, ordering) are enforced by "
            "PlanIR.validate() and cannot be expressed here."
        ),
        **root,
        "$defs": defs,
    }


def schema_text() -> str:
    """The committed mirror, as bytes-ready text. LF endings, no BOM."""
    return json.dumps(build_schema(), ensure_ascii=False, indent=2) + "\n"
