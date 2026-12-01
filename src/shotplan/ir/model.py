"""Domain-neutral Plan IR.

The IR is deliberately small: entities (resources), actions over intervals,
dependencies, constraints, assumptions and evidence. It is not a generic JSON
blob: every field has a meaning the verifier can use, and unsupported versions
fail loudly instead of being half-read.

Travel is the first adapter; meeting rooms are the proof that the shape is not
a travel schema with the names changed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .constraints import Constraint, ConstraintGraph

SCHEMA_VERSION = "ir/1"


class IRValidationError(ValueError):
    """The IR is structurally invalid and must not reach the verifier."""


@dataclass(frozen=True)
class Interval:
    start_min: int
    end_min: int

    def __post_init__(self) -> None:
        if self.start_min < 0 or self.end_min > 24 * 60:
            raise IRValidationError("interval must be inside one day")
        if self.end_min <= self.start_min:
            raise IRValidationError("interval end must be after start")

    @property
    def duration(self) -> int:
        return self.end_min - self.start_min

    def to_dict(self) -> dict[str, int]:
        return {"start_min": self.start_min, "end_min": self.end_min}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Interval:
        return cls(int(raw["start_min"]), int(raw["end_min"]))


@dataclass(frozen=True)
class Resource:
    id: str
    kind: str
    label: str = ""
    attributes: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "label": self.label,
            "attributes": dict(self.attributes),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Resource:
        return cls(
            id=str(raw["id"]),
            kind=str(raw["kind"]),
            label=str(raw.get("label", "")),
            attributes=dict(raw.get("attributes") or {}),
        )


@dataclass(frozen=True)
class Action:
    id: str
    kind: str
    interval: Interval
    label: str = ""
    resource_ids: tuple[str, ...] = ()
    cost_cny: int = 0
    source_refs: tuple[str, ...] = ()
    notes: str = ""
    attributes: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "label": self.label,
            "interval": self.interval.to_dict(),
            "resource_ids": list(self.resource_ids),
            "cost_cny": self.cost_cny,
            "source_refs": list(self.source_refs),
            "notes": self.notes,
            "attributes": dict(self.attributes),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Action:
        return cls(
            id=str(raw["id"]),
            kind=str(raw["kind"]),
            interval=Interval.from_dict(raw["interval"]),
            label=str(raw.get("label", "")),
            resource_ids=tuple(str(item) for item in raw.get("resource_ids", [])),
            cost_cny=int(raw.get("cost_cny", 0)),
            source_refs=tuple(str(item) for item in raw.get("source_refs", [])),
            notes=str(raw.get("notes", "")),
            attributes=dict(raw.get("attributes") or {}),
        )


@dataclass(frozen=True)
class Dependency:
    before: str
    after: str
    kind: str = "finish_to_start"
    min_gap_min: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "before": self.before,
            "after": self.after,
            "kind": self.kind,
            "min_gap_min": self.min_gap_min,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Dependency:
        return cls(
            before=str(raw["before"]),
            after=str(raw["after"]),
            kind=str(raw.get("kind", "finish_to_start")),
            min_gap_min=int(raw.get("min_gap_min", 0)),
        )


@dataclass(frozen=True)
class Evidence:
    id: str
    kind: str
    ref: str
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "ref": self.ref, "detail": self.detail}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Evidence:
        return cls(
            id=str(raw["id"]),
            kind=str(raw["kind"]),
            ref=str(raw["ref"]),
            detail=str(raw.get("detail", "")),
        )


@dataclass
class PlanIR:
    domain: str
    actions: list[Action] = field(default_factory=list)
    resources: list[Resource] = field(default_factory=list)
    dependencies: list[Dependency] = field(default_factory=list)
    constraints: list[Constraint] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    schema_version: str = SCHEMA_VERSION

    def validate(self) -> None:
        if self.schema_version != SCHEMA_VERSION:
            raise IRValidationError(f"unsupported IR schema: {self.schema_version!r}")
        action_ids = [action.id for action in self.actions]
        if len(action_ids) != len(set(action_ids)):
            raise IRValidationError("duplicate action id")
        resource_ids = [resource.id for resource in self.resources]
        if len(resource_ids) != len(set(resource_ids)):
            raise IRValidationError("duplicate resource id")
        known_actions = set(action_ids)
        known_resources = set(resource_ids)
        for action in self.actions:
            unknown = set(action.resource_ids) - known_resources
            if unknown:
                raise IRValidationError(f"action {action.id} references unknown resources: {sorted(unknown)}")
        for dep in self.dependencies:
            if dep.before not in known_actions or dep.after not in known_actions:
                raise IRValidationError(f"dependency references unknown action: {dep}")
        for constraint in self.constraints:
            if constraint.field == "":
                raise IRValidationError("constraint field must not be empty")

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return {
            "schema_version": self.schema_version,
            "domain": self.domain,
            "actions": [item.to_dict() for item in self.actions],
            "resources": [item.to_dict() for item in self.resources],
            "dependencies": [item.to_dict() for item in self.dependencies],
            "constraints": [item.to_dict() for item in self.constraints],
            "assumptions": list(self.assumptions),
            "evidence": [item.to_dict() for item in self.evidence],
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> PlanIR:
        version = str(raw.get("schema_version", ""))
        if version != SCHEMA_VERSION:
            raise IRValidationError(f"unsupported IR schema: {version!r}")
        plan = cls(
            domain=str(raw["domain"]),
            actions=[Action.from_dict(item) for item in raw.get("actions", [])],
            resources=[Resource.from_dict(item) for item in raw.get("resources", [])],
            dependencies=[Dependency.from_dict(item) for item in raw.get("dependencies", [])],
            constraints=[Constraint.from_dict(item) for item in raw.get("constraints", [])],
            assumptions=[str(item) for item in raw.get("assumptions", [])],
            evidence=[Evidence.from_dict(item) for item in raw.get("evidence", [])],
            metadata=dict(raw.get("metadata") or {}),
            schema_version=version,
        )
        plan.validate()
        return plan

    def constraint_graph(self) -> ConstraintGraph:
        return ConstraintGraph(constraints=list(self.constraints))
