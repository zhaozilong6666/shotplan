"""The IR schema is generated from the dataclasses, so it cannot drift.

The interesting failures here are not "does jsonschema work" but the three ways
a generated schema goes wrong:

1. it stops covering a field (someone adds one, ``_SPECS`` is not updated);
2. it becomes stricter than the code (rejects payloads ``to_dict`` emits);
3. it becomes looser than the code in a way that matters (accepts a payload
   ``from_dict`` will explode on, so an external producer gets a green schema
   check and a red runtime).

(1) and (2) are pinned by comparing the schema to ``dataclasses.fields`` and by
validating every real plan the offline suite can generate. (3) is pinned by
construction: the schema's ``required`` list is the fields with no default, and
every object is closed with ``additionalProperties: false``.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import jsonschema
import pytest

from shotplan.ir import Action, Constraint, Dependency, Evidence, Interval, PlanIR, Resource
from shotplan.ir.schema import SCHEMA_ID, SCHEMA_VERSION, build_schema, schema_text

ROOT = Path(__file__).resolve().parents[1]
COMMITTED = ROOT / "docs" / "plan-ir.schema.json"

CLASSES = [Interval, Resource, Action, Dependency, Evidence, Constraint, PlanIR]


@pytest.fixture(scope="module")
def schema() -> dict:
    return build_schema()


@pytest.fixture(scope="module")
def validator(schema: dict) -> jsonschema.Draft202012Validator:
    return jsonschema.Draft202012Validator(schema)


def _props(schema: dict, cls: type) -> dict:
    """The property map for one class, wherever the class lives in the document."""
    if cls is PlanIR:
        return schema["properties"]
    return schema["$defs"][cls.__name__.lower()]["properties"]


def _required(schema: dict, cls: type) -> list[str]:
    if cls is PlanIR:
        return schema["required"]
    return schema["$defs"][cls.__name__.lower()]["required"]


def _minimal_payload() -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "domain": "travel",
        "actions": [
            {
                "id": "a_1",
                "kind": "shoot",
                "interval": {"start_min": 540, "end_min": 630},
                "resource_ids": ["city_wall"],
                "cost_cny": 120,
            }
        ],
        "resources": [{"id": "city_wall", "kind": "location"}],
    }


# --- the schema covers the code -------------------------------------------


@pytest.mark.parametrize("cls", CLASSES, ids=lambda item: item.__name__)
def test_every_dataclass_field_is_in_the_schema(schema: dict, cls: type) -> None:
    names = {item.name for item in dataclasses.fields(cls)}
    assert set(_props(schema, cls)) == names


@pytest.mark.parametrize("cls", CLASSES, ids=lambda item: item.__name__)
def test_every_schema_property_is_a_real_field(schema: dict, cls: type) -> None:
    names = {item.name for item in dataclasses.fields(cls)}
    assert set(_props(schema, cls)) <= names


@pytest.mark.parametrize("cls", CLASSES, ids=lambda item: item.__name__)
def test_required_keys_are_the_fields_with_no_default(schema: dict, cls: type) -> None:
    expected = [
        item.name
        for item in dataclasses.fields(cls)
        if item.default is dataclasses.MISSING and item.default_factory is dataclasses.MISSING
    ]
    assert _required(schema, cls) == expected


@pytest.mark.parametrize("cls", CLASSES, ids=lambda item: item.__name__)
def test_every_object_is_closed(schema: dict, cls: type) -> None:
    block = schema if cls is PlanIR else schema["$defs"][cls.__name__.lower()]
    assert block["additionalProperties"] is False


def test_building_twice_produces_identical_bytes() -> None:
    assert schema_text() == schema_text()


def test_the_committed_file_matches_the_dataclasses() -> None:
    assert COMMITTED.exists(), "docs/plan-ir.schema.json is missing; run scripts/build_ir_schema.py --write"
    assert COMMITTED.read_text(encoding="utf-8") == schema_text(), (
        "docs/plan-ir.schema.json is stale; run scripts/build_ir_schema.py --write"
    )


def test_the_committed_file_is_valid_json_with_a_dialect_and_an_id() -> None:
    data = json.loads(COMMITTED.read_text(encoding="utf-8"))
    assert data["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert data["$id"] == SCHEMA_ID
    assert data["title"].endswith(f"({SCHEMA_VERSION})")


def test_every_ref_resolves(schema: dict) -> None:
    def refs(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "$ref":
                    yield value
                else:
                    yield from refs(value)
        elif isinstance(node, list):
            for item in node:
                yield from refs(item)

    found = list(refs(schema))
    assert found, "a schema with no $ref does not use $defs"
    for ref in found:
        assert ref.startswith("#/$defs/")
        assert ref.removeprefix("#/$defs/") in schema["$defs"]


# --- it accepts what the code emits ---------------------------------------


def test_a_minimal_hand_written_ir_validates(validator) -> None:
    validator.validate(_minimal_payload())


def test_every_generatable_plan_in_the_offline_suite_validates(validator) -> None:
    """The schema's real test: 69 plans produced by the planner, not by a fixture."""
    from scripts.build_ir_schema import _real_plans

    plans = _real_plans()
    assert len(plans) >= 60, f"only {len(plans)} plans; the suite shrank and this test weakened"
    failures = []
    for case_id, payload in plans:
        for error in validator.iter_errors(payload):
            failures.append(f"{case_id}: {error.message}")
    assert failures == []


def test_a_plan_that_round_trips_through_from_dict_still_validates(validator) -> None:
    payload = _minimal_payload()
    rebuilt = PlanIR.from_dict(payload).to_dict()
    validator.validate(rebuilt)


# --- it rejects what the code would choke on ------------------------------


def test_an_unknown_key_is_rejected(validator) -> None:
    payload = _minimal_payload()
    payload["mystery"] = 1
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(payload)


def test_an_unknown_key_inside_an_action_is_rejected(validator) -> None:
    payload = _minimal_payload()
    payload["actions"][0]["colour"] = "red"
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(payload)


def test_a_missing_domain_is_rejected(validator) -> None:
    payload = _minimal_payload()
    del payload["domain"]
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(payload)


def test_an_empty_domain_is_rejected(validator) -> None:
    payload = _minimal_payload()
    payload["domain"] = ""
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(payload)


def test_the_wrong_schema_version_is_rejected(validator) -> None:
    payload = _minimal_payload()
    payload["schema_version"] = "ir/2"
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(payload)


def test_a_string_cost_is_rejected_even_though_from_dict_would_coerce_it(validator) -> None:
    """The schema is deliberately stricter than `from_dict` here.

    ``int("300")`` works, so a Python producer never notices. A JSON producer
    that writes a string has a bug, and silently coercing it hides the bug in
    the one place the IR is supposed to be a contract.
    """
    payload = _minimal_payload()
    payload["actions"][0]["cost_cny"] = "300"
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(payload)
    assert PlanIR.from_dict(payload).actions[0].cost_cny == 300


def test_an_interval_outside_the_day_is_rejected(validator) -> None:
    payload = _minimal_payload()
    payload["actions"][0]["interval"] = {"start_min": 0, "end_min": 24 * 60 + 1}
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(payload)


def test_a_negative_interval_start_is_rejected(validator) -> None:
    payload = _minimal_payload()
    payload["actions"][0]["interval"] = {"start_min": -1, "end_min": 60}
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(payload)


def test_an_unknown_constraint_op_is_rejected(validator) -> None:
    payload = _minimal_payload()
    payload["constraints"] = [
        {"id": "c_1", "field": "budget_cny", "op": "approximately", "value": 1500}
    ]
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(payload)


def test_an_unknown_hardness_is_rejected(validator) -> None:
    payload = _minimal_payload()
    payload["constraints"] = [
        {"id": "c_1", "field": "budget_cny", "op": "lte", "value": 1500, "hardness": "vibes"}
    ]
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(payload)


def test_confidence_outside_zero_to_one_is_rejected(validator) -> None:
    payload = _minimal_payload()
    payload["constraints"] = [
        {"id": "c_1", "field": "budget_cny", "op": "lte", "value": 1500, "confidence": 1.4}
    ]
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(payload)


def test_an_empty_constraint_field_is_rejected(validator) -> None:
    """`PlanIR.validate()` rejects this too -- one of the few places both agree."""
    payload = _minimal_payload()
    payload["constraints"] = [{"id": "c_1", "field": "", "op": "lte", "value": 1}]
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(payload)


def test_a_non_list_action_array_is_rejected(validator) -> None:
    payload = _minimal_payload()
    payload["actions"] = {"a_1": "shoot"}
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(payload)


# --- the split between structure and relations is deliberate --------------


def test_the_schema_does_not_pretend_to_catch_duplicate_ids(validator) -> None:
    """Structural validity is not IR validity.

    A payload with two actions sharing an id passes the schema and must still be
    refused by `PlanIR.validate()`. If this ever flips, the schema has grown a
    relational rule and external producers get a confusing second error path.
    """
    payload = _minimal_payload()
    payload["actions"].append(dict(payload["actions"][0]))
    validator.validate(payload)
    from shotplan.ir import IRValidationError

    with pytest.raises(IRValidationError, match="duplicate action id"):
        PlanIR.from_dict(payload)


def test_the_schema_does_not_pretend_to_catch_dangling_references(validator) -> None:
    payload = _minimal_payload()
    payload["actions"][0]["resource_ids"] = ["nowhere"]
    validator.validate(payload)
    from shotplan.ir import IRValidationError

    with pytest.raises(IRValidationError, match="references unknown resources"):
        PlanIR.from_dict(payload)
