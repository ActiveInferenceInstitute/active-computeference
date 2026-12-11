"""Exact native observables and independently declared reference/calibration roles.

These records admit evidence for a bounded query. They never turn a process exit
code, probe verdict, or a manifest's existence into layer qualification.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from ..evidence_references import ReferenceSet
from ..stack.capabilities import required_capabilities
from ..stack.events import TypedValue

PHASES = ("fit", "validation", "heldout")
OUTCOMES = ("completed", "failed", "unavailable", "unsupported", "timed-out", "inconclusive")


def sha(value: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("an exact lowercase SHA-256 is required")
    return value


def instant(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("campaign timestamps require an explicit timezone")
    return parsed


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    @field_validator("*", mode="before")
    @classmethod
    def strings(cls, value):
        if isinstance(value, str) and (not value.strip() or len(value) > 4096):
            raise ValueError("campaign strings must be substantive and bounded")
        return value


class Value(Contract):
    """The existing exact event wire type, including explicit units and widths."""

    kind: Literal["uint", "sint", "bytes", "bool", "text", "rational"]
    value: Any
    width_bits: StrictInt | None = None
    units: str | None = None
    address_space: str | None = None
    endianness: Literal["little", "big"] | None = None

    @model_validator(mode="after")
    def exact(self):
        try:
            TypedValue.from_dict(self.model_dump())
        except (TypeError, KeyError) as error:
            raise ValueError("malformed exact native wire value") from error
        if self.kind in ("uint", "sint") and str(int(self.value)) != self.value:
            raise ValueError("wire integers require canonical exact decimal strings")
        if self.units is None:
            raise ValueError("campaign observables require explicit units, including dimensionless")
        return self


class Role(Contract):
    role_id: str
    implementation_sha256: str
    method: str
    independence_limitations: list[str] = Field(min_length=1, max_length=32)

    @field_validator("implementation_sha256")
    @classmethod
    def implementation(cls, value):
        return sha(value)


class GroupSpec(Contract):
    group_id: str
    phase: Literal["fit", "validation", "heldout"]
    workload_configuration_sha256: str
    repetitions: StrictInt = Field(ge=1, le=32)
    seeds: list[StrictInt] = Field(min_length=1, max_length=32)

    @field_validator("workload_configuration_sha256")
    @classmethod
    def configuration(cls, value):
        return sha(value)

    @model_validator(mode="after")
    def bounded_seeds(self):
        if len(self.seeds) != self.repetitions or len(set(self.seeds)) != len(self.seeds):
            raise ValueError("each fresh repetition requires a distinct declared seed")
        if any(not 0 <= seed < 2**32 for seed in self.seeds):
            raise ValueError("campaign seeds must be uint32")
        return self


class QuerySpec(Contract):
    query_id: str
    capabilities: list[str] = Field(min_length=1, max_length=64)
    native_clauses: list[str] = Field(min_length=1, max_length=64)
    observation_name: str
    value_contract: Value
    comparison: Literal["exact", "maximum_absolute_error"]
    maximum_absolute_error: str = "0"
    measurement: Role
    reference: Role
    model_ref: str
    model_semantic_sha256: str
    projection_contract_sha256: str

    @field_validator("model_semantic_sha256", "projection_contract_sha256")
    @classmethod
    def hashes(cls, value):
        return sha(value)

    @model_validator(mode="after")
    def independent(self):
        from ..stack.events import rational

        if self.measurement.role_id == self.reference.role_id:
            raise ValueError("measurement and reference roles must differ")
        if self.measurement.implementation_sha256 == self.reference.implementation_sha256:
            raise ValueError("measurement and reference implementations must differ")
        if self.observation_name.lower() in {"passed", "pass", "success", "probe_passed", "assertions"}:
            raise ValueError("a probe verdict is not a native observable")
        threshold = rational(self.maximum_absolute_error)
        if threshold < 0 or (self.comparison == "exact" and threshold != 0):
            raise ValueError("exact queries require zero error; error bounds cannot be negative")
        if self.comparison != "exact" and self.value_contract.kind not in ("uint", "sint", "rational"):
            raise ValueError("numeric error bounds require numeric native observables")
        if len(set(self.capabilities)) != len(self.capabilities):
            raise ValueError("query capabilities must be unique")
        if any("pending" in clause.lower() for clause in self.native_clauses):
            raise ValueError("unresolved source clauses cannot be admitted")
        return self


class CampaignProtocol(Contract):
    schema_version: Literal["active-computeference.layer-campaign-protocol.v1"] = (
        "active-computeference.layer-campaign-protocol.v1"
    )
    campaign_id: str
    profile_id: str
    target: str
    target_kind: Literal["virtual", "emulated"]
    boot_id: str
    source_sha256: str
    native_lock_sha256: str
    configuration_sha256: str
    groups: list[GroupSpec] = Field(min_length=3, max_length=64)
    queries: list[QuerySpec] = Field(min_length=1, max_length=128)
    admitted_at: str
    missingness: Literal["reject_missing"] = "reject_missing"
    overhead_method: str
    drift_triggers: list[str] = Field(min_length=1, max_length=32)
    limitations: list[str] = Field(min_length=1, max_length=32)

    @field_validator("source_sha256", "native_lock_sha256", "configuration_sha256")
    @classmethod
    def hashes(cls, value):
        return sha(value)

    @model_validator(mode="after")
    def entire_declared_query(self):
        instant(self.admitted_at)
        required = set(required_capabilities(self.profile_id))
        if any(set(query.capabilities) - required for query in self.queries):
            raise ValueError("query capabilities must belong to the selected profile")
        if {group.phase for group in self.groups} != set(PHASES):
            raise ValueError("independent fit, validation and heldout phases are required")
        if len({group.group_id for group in self.groups}) != len(self.groups):
            raise ValueError("campaign group identities must be distinct")
        if len({query.query_id for query in self.queries}) != len(self.queries):
            raise ValueError("campaign query identities must be distinct")
        if len({group.workload_configuration_sha256 for group in self.groups}) != len(self.groups):
            raise ValueError("each campaign group requires a distinct prespecified workload configuration")
        # A small query is admissible, but does not silently discharge other
        # selected capabilities. The assessor reports every uncovered obligation.
        return self


class CaseResult(Contract):
    schema_version: Literal["active-computeference.layer-case.v1"] = "active-computeference.layer-case.v1"
    case_id: str
    query_id: str
    group_id: str
    repetition: StrictInt = Field(ge=0, le=31)
    protocol_sha256: str
    workload_configuration_sha256: str
    source_sha256: str
    native_lock_sha256: str
    target: str
    boot_id: str
    started_at: str
    completed_at: str
    outcome: Literal["completed", "failed", "unavailable", "unsupported", "timed-out", "inconclusive"]
    observed: Value | None
    reference: Value | None
    measurement_role: str
    reference_role: str
    missing_reason: str | None = None
    evidence_references: ReferenceSet

    @field_validator(
        "protocol_sha256", "workload_configuration_sha256", "source_sha256", "native_lock_sha256"
    )
    @classmethod
    def hashes(cls, value):
        return sha(value)

    @model_validator(mode="after")
    def complete_native_pair(self):
        if instant(self.completed_at) < instant(self.started_at):
            raise ValueError("case completion precedes collection")
        if self.measurement_role == self.reference_role:
            raise ValueError("measurement and reference roles must differ")
        if self.outcome == "completed":
            if self.observed is None or self.reference is None or self.missing_reason is not None:
                raise ValueError("completed cases require both native and independent reference observations")
        elif self.missing_reason is None:
            raise ValueError("unsuccessful cases require an explicit reason")
        if not self.evidence_references.artifacts and not self.evidence_references.files:
            raise ValueError("a native case requires retained raw evidence references")
        return self
