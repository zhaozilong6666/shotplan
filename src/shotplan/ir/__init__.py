"""Domain-neutral plan IR and typed constraints."""

from .constraints import Constraint, ConstraintGraph
from .model import (
    SCHEMA_VERSION,
    Action,
    Dependency,
    Evidence,
    Interval,
    IRValidationError,
    PlanIR,
    Resource,
)
from .repair import RepairCandidate, RepairPoint, RepairReport, repair_headroom, repairs_for
from .rules import verify
from .schema import SCHEMA_DIALECT, SCHEMA_ID, build_schema, schema_text

__all__ = [
    "SCHEMA_DIALECT",
    "SCHEMA_ID",
    "SCHEMA_VERSION",
    "Action",
    "Constraint",
    "ConstraintGraph",
    "Dependency",
    "Evidence",
    "IRValidationError",
    "Interval",
    "PlanIR",
    "RepairCandidate",
    "RepairPoint",
    "RepairReport",
    "Resource",
    "build_schema",
    "repair_headroom",
    "repairs_for",
    "schema_text",
    "verify",
]
