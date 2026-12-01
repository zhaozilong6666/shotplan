"""Typed constraints: the contract between natural language and the planner.

A constraint is not a sentence in a prompt. It has a field, an operator, a
value, a hardness, a scope and a provenance. The graph can be patched by a
follow-up without rewriting the original request, and unresolved items are
kept explicit instead of being guessed.

This module only defines the data contract. Compilation from natural language
and enforcement live in later P2 work; the travel adapter already emits a
small graph so the IR round-trip has something real to carry.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

HARDNESS = ("hard", "soft")
OPS = ("eq", "neq", "lte", "gte", "in", "not_in", "contains_all", "excludes_all")


@dataclass(frozen=True)
class Constraint:
    id: str
    field: str
    op: str
    value: Any
    hardness: str = "hard"
    scope: str = "request"
    provenance: str = "user"
    confidence: float = 1.0

    def __post_init__(self) -> None:
        if self.op not in OPS:
            raise ValueError(f"unsupported constraint op: {self.op!r}")
        if self.hardness not in HARDNESS:
            raise ValueError(f"unsupported hardness: {self.hardness!r}")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "field": self.field,
            "op": self.op,
            "value": self.value,
            "hardness": self.hardness,
            "scope": self.scope,
            "provenance": self.provenance,
            "confidence": self.confidence,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Constraint:
        return cls(
            id=str(raw["id"]),
            field=str(raw["field"]),
            op=str(raw["op"]),
            value=raw.get("value"),
            hardness=str(raw.get("hardness", "hard")),
            scope=str(raw.get("scope", "request")),
            provenance=str(raw.get("provenance", "user")),
            confidence=float(raw.get("confidence", 1.0)),
        )


@dataclass
class ConstraintGraph:
    constraints: list[Constraint] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)
    version: int = 1

    def add(self, constraint: Constraint) -> None:
        if any(existing.id == constraint.id for existing in self.constraints):
            raise ValueError(f"duplicate constraint id: {constraint.id}")
        self.constraints.append(constraint)
        self.version += 1

    def by_field(self, field: str) -> list[Constraint]:
        return [item for item in self.constraints if item.field == field]

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "constraints": [item.to_dict() for item in self.constraints],
            "unresolved": list(self.unresolved),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ConstraintGraph:
        return cls(
            constraints=[Constraint.from_dict(item) for item in raw.get("constraints", [])],
            unresolved=[str(item) for item in raw.get("unresolved", [])],
            version=int(raw.get("version", 1)),
        )
