"""Versioned evidence contracts; schema validity is not semantic qualification."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Outcome(StrEnum):
    NOT_RUN = "not-run"
    PASSED = "passed"
    FAILED = "failed"
    UNSUPPORTED = "unsupported"
    UNAVAILABLE = "unavailable"
    SKIPPED = "skipped"
    TIMED_OUT = "timed-out"
    INCONCLUSIVE = "inconclusive"
    COMPLETED = "completed"


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, strict=True)
    schema_version: Literal["1.0.0"] = "1.0.0"


class KnowledgeValue(Record):
    kind: Literal["known", "unknown", "not-modeled", "not-applicable"]
    value: Any = None

    @model_validator(mode="after")
    def distinguish_missing(self):
        if self.kind == "known" and self.value is None:
            raise ValueError("known requires a value; zero is allowed")
        if self.kind != "known" and self.value is not None:
            raise ValueError("missingness categories cannot carry a numeric value")
        return self


class ExactInteger(Record):
    decimal: str = Field(max_length=1235)
    width: int = Field(ge=1, le=4096)
    signed: bool = False

    @model_validator(mode="after")
    def check_range(self):
        import re

        if not re.fullmatch(r"-?(0|[1-9][0-9]*)", self.decimal):
            raise ValueError("exact integer must be a canonical decimal string")
        if self.decimal == "-0":
            raise ValueError("negative zero is not a canonical integer")
        value = int(self.decimal)
        low = -(1 << (self.width - 1)) if self.signed else 0
        high = (1 << (self.width - int(self.signed))) - 1
        if not low <= value <= high:
            raise ValueError("integer exceeds declared width/signedness")
        return self


class NativeSource(Record):
    url: str
    revision: str = Field(min_length=1)
    clause: str = Field(min_length=1)
    digest: str | None = None
    retrieved_at: str | None = None


class FieldType(Record):
    name: str
    kind: Literal["integer", "float", "boolean", "bytes", "enum", "record"]
    width: int | None = Field(default=None, ge=1, le=4096)
    signed: bool | None = None
    unit: str | None = None
    address_space: str | None = None
    endian: Literal["little", "big", "not-applicable"]
    alignment: int | None = Field(default=None, ge=1)
    optional: bool = False

    @model_validator(mode="after")
    def numeric_type(self):
        if self.kind == "integer" and (self.width is None or self.signed is None):
            raise ValueError("integer types require width and signedness")
        if self.alignment is not None and self.alignment & (self.alignment - 1):
            raise ValueError("alignment must be a power of two")
        return self


class BoundaryContract(Record):
    boundary_id: str
    owner: str
    peer_role: str
    protocol_revision: str
    fields: list[FieldType]
    direction: Literal["send", "receive", "bidirectional"]
    acceptance_point: str
    capacity: int = Field(ge=0)
    ordering: str
    ownership: str
    reset_behavior: str
    fault_behavior: str
    clock_domain: str
    assumptions: list[str]
    guarantees: list[str]
    sources: list[NativeSource]


class AdapterContract(Record):
    adapter_id: str
    version: str
    source_digest: str
    domain: list[str]
    capabilities: list[str]
    input_map: dict[str, str]
    state_map: dict[str, str]
    output_map: dict[str, str]
    lossy_conversions: list[str]
    unsupported_policy: Literal["reject", "explicit-approximation"] = "reject"
    operations: list[str]
    references: list[str]


class ComponentManifest(Record):
    component_id: str
    version: str
    owner: str
    license: str
    status: Literal["proposed", "implemented-unqualified", "qualified-for-scope", "deprecated"]
    native_sources: list[NativeSource]
    included: list[str]
    excluded: list[str]
    fidelity: str
    state: list[FieldType]
    ports: list[str]
    shared_resources: list[str]
    semantics: Literal["deterministic", "nondeterministic", "stochastic", "continuous", "hybrid"]
    gnn_projection: str
    discarded_information: list[str]
    dependencies: list[str]
    acceptance_profile: str


class EvidenceRecord(Record):
    evidence_id: str
    claim_id: str
    assertion: str
    plane: Literal[
        "source-inspection",
        "formal-proof",
        "bounded-model-check",
        "semantic-test",
        "numerical-witness",
        "simulator-comparison",
        "empirical-calibration",
        "timing-measurement",
        "security-assessment",
        "execution-receipt",
    ]
    target_kind: Literal["physical", "virtual", "emulated", "reference"]
    scope: list[str]
    assumptions: list[str]
    identities: dict[str, str]
    method: str
    outcome: Outcome
    artifacts: list[str]
    metrics: dict[str, Any] = Field(default_factory=dict)
    thresholds: dict[str, Any] = Field(default_factory=dict)
    sample_size: int | None = Field(default=None, ge=0)
    uncertainty: dict[str, Any] = Field(default_factory=dict)
    independence_limitations: list[str] = Field(default_factory=list)
    invalidation_triggers: list[str] = Field(default_factory=list)
    timestamp: str

    @field_validator("metrics", "thresholds", "uncertainty")
    @classmethod
    def finite_evidence_numbers(cls, values):
        import math

        def visit(value):
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("evidence numeric values must be finite")
            if isinstance(value, dict):
                for nested in value.values():
                    visit(nested)
            elif isinstance(value, list):
                for nested in value:
                    visit(nested)

        visit(values)
        return values

    @model_validator(mode="after")
    def calibration_claim(self):
        if self.outcome == Outcome.PASSED and self.plane in ("empirical-calibration", "timing-measurement"):
            if not self.thresholds or not self.sample_size or not self.identities.get("target"):
                raise ValueError("passed empirical claims need target identity, thresholds, and sample size")
        return self


class CompositionContract(Record):
    composition_id: str
    instances: dict[str, str]
    wiring: list[dict[str, str]]
    shared_resources: dict[str, str]
    clocks: dict[str, str]
    scheduler: str
    fairness: str
    capacities: dict[str, int]
    initial_state: dict[str, Any]
    invariants: list[str]
    fault_model: list[str]
    allowed_outcomes: list[str]
    discharged_assumptions: list[str]
    external_assumptions: list[str]
    evidence: list[str]


class CalibrationProtocol(Record):
    protocol_id: str
    target: str
    target_kind: Literal["physical", "virtual", "emulated", "reference"]
    model_digest: str
    fit_groups: list[str]
    validation_groups: list[str]
    test_groups: list[str]
    metrics: list[str]
    thresholds: dict[str, float]
    observation_contract: str
    overhead_method: str
    missingness_method: str
    drift_triggers: list[str] = Field(min_length=1)

    @field_validator("protocol_id", "target", "observation_contract", "overhead_method", "missingness_method")
    @classmethod
    def substantive_methods(cls, value):
        if not value.strip():
            raise ValueError("calibration identities and methods require substantive strings")
        return value

    @field_validator("model_digest")
    @classmethod
    def exact_model_identity(cls, value):
        import re

        if not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError("calibration model_digest requires an exact lowercase SHA-256")
        return value

    @field_validator("fit_groups", "validation_groups", "test_groups", "metrics", "drift_triggers")
    @classmethod
    def substantive_workload_names(cls, values):
        if any(not value.strip() for value in values):
            raise ValueError("calibration groups, metrics and drift triggers require substantive names")
        return values

    @field_validator("thresholds")
    @classmethod
    def finite_error_thresholds(cls, thresholds):
        import math

        if any(not math.isfinite(value) or value < 0 for value in thresholds.values()):
            raise ValueError("maximum error thresholds must be finite and nonnegative")
        return thresholds

    @model_validator(mode="after")
    def independent_groups(self):
        groups = [set(self.fit_groups), set(self.validation_groups), set(self.test_groups)]
        if any(
            len(group) != len(original)
            for group, original in zip(
                groups, (self.fit_groups, self.validation_groups, self.test_groups), strict=True
            )
        ) or len(set(self.metrics)) != len(self.metrics):
            raise ValueError("workload groups and metrics must be unique")
        if any(groups[i] & groups[j] for i in range(3) for j in range(i + 1, 3)):
            raise ValueError("fit/validation/test groups must not overlap")
        if not all(groups) or not self.metrics or not self.thresholds:
            raise ValueError("all partitions and prespecified acceptance metrics are required")
        if set(self.metrics) != set(self.thresholds):
            raise ValueError("each metric requires exactly one maximum-error threshold")
        return self


class Discrepancy(Record):
    discrepancy_id: str
    normative_model: str
    empirical_model: str
    native_clause: str
    target_identity: str
    observation_artifacts: list[str]
    uncertainty: str
    measurement_review: Literal["pending", "excluded", "possible-error"] = "pending"
    adapter_review: Literal["pending", "excluded", "possible-error"] = "pending"
    adoption: Literal["unreviewed", "adopt", "decline", "defer"] = "unreviewed"
    reviewer: str | None = None
    rationale: str | None = None

    @model_validator(mode="after")
    def review_is_explicit(self):
        if self.normative_model == self.empirical_model:
            raise ValueError("normative and empirical model identities must remain separate")
        if self.adoption != "unreviewed" and (not self.reviewer or not self.rationale):
            raise ValueError("test adoption decisions require reviewer and rationale")
        if self.adoption == "adopt" and (
            self.measurement_review != "excluded" or self.adapter_review != "excluded"
        ):
            raise ValueError("adoption requires measurement and adapter error review")
        if self.adoption == "adopt" and not self.observation_artifacts:
            raise ValueError("adoption requires retained observation artifacts")
        return self


RECORD_TYPES = {
    c.__name__: c
    for c in (
        KnowledgeValue,
        ExactInteger,
        NativeSource,
        FieldType,
        BoundaryContract,
        AdapterContract,
        ComponentManifest,
        EvidenceRecord,
        CompositionContract,
        CalibrationProtocol,
        Discrepancy,
    )
}
