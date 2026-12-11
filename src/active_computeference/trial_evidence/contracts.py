"""Prespecified contracts for observable native trials and bounded rate models."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator, model_validator

from ..stack.events import Event
from ..store import canonical, digest

SCHEMA = "active-computeference.native-trials.v1"
METRICS = {
    "group_rate_mae",
    "group_rate_max_error",
    "brier_score",
    "log_loss",
    "predictive_interval_miscoverage",
    "excluded_fraction",
}


def instant(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamps require an explicit timezone")
    return parsed.astimezone(timezone.utc)


def sha(value: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("an exact lowercase SHA-256 is required")
    return value


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    @field_validator("*", mode="before")
    @classmethod
    def bounded_strings(cls, value):
        if isinstance(value, str) and (not value.strip() or len(value) > 4096):
            raise ValueError("contract strings must be substantive and bounded")
        return value


class EventBatch(Contract):
    schema_version: Literal[SCHEMA] = SCHEMA
    batch_id: str
    run_id: str
    target_id: str
    target_kind: Literal["virtual", "emulated"]
    boot_id: str
    workload_id: str
    workload_configuration_sha256: str
    group: str
    protocol_sha256: str
    started_at: str
    completed_at: str
    collector_id: str
    collector_source_sha256: str
    raw_artifacts: dict[str, str] = Field(min_length=1, max_length=128)
    expected_counts: dict[str, StrictInt] = Field(min_length=1, max_length=128)
    trace_complete: StrictBool
    events: list[dict[str, Any]] = Field(max_length=100000)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("workload_configuration_sha256", "protocol_sha256", "collector_source_sha256")
    @classmethod
    def hashes(cls, value):
        return sha(value)

    @model_validator(mode="after")
    def complete(self):
        if instant(self.completed_at) < instant(self.started_at):
            raise ValueError("batch completion precedes collection")
        for name, value in self.raw_artifacts.items():
            if not name.strip():
                raise ValueError("raw artifact names must be substantive")
            sha(value)
        if "native_events" in self.raw_artifacts and self.raw_artifacts["native_events"] != digest(
            self.events
        ):
            raise ValueError("retained native event artifact digest differs from its supplied body")
        if "source_level_references" in self.raw_artifacts:
            references = self.metadata.get("source_level_references")
            if references is None or digest(references) != self.raw_artifacts["source_level_references"]:
                raise ValueError("retained reference artifact digest differs from its supplied body")
        if any(not name.strip() or not 0 <= count <= 100000 for name, count in self.expected_counts.items()):
            raise ValueError("expected event counts must be named and bounded")
        if len(canonical(self.model_dump())) > 32 * 1024 * 1024:
            raise ValueError("native event batch exceeds its resource budget")
        identities = set()
        for record in self.events:
            event = Event.from_dict(record)
            if event.event_id in identities:
                raise ValueError("duplicate event identity in batch")
            identities.add(event.event_id)
        return self


class ProjectionMapping(Contract):
    schema_version: Literal["active-computeference.trial-mapping.v1"] = (
        "active-computeference.trial-mapping.v1"
    )
    mapping_id: str
    profile_id: str
    query_description: str
    native_clause: str
    event_kind: str
    source: str
    destination: str
    semantics: Literal[
        "syscall_errno_v1", "integer_classes_v1", "text_classes_v1", "integer_reference_difference_v1"
    ]
    field: str
    value_kind: Literal["uint", "sint", "text"]
    width_bits: StrictInt | None = Field(default=None, ge=1, le=4096)
    units: str | None = None
    address_space: str | None = None
    endianness: Literal["little", "big"] | None = None
    reference_field: str | None = None
    context_field: str | None = None
    contexts: list[str] = Field(default_factory=list, max_length=32)
    return_field: str | None = None
    return_width_bits: StrictInt | None = Field(default=None, ge=1, le=4096)
    return_units: str | None = None
    selected_errnos: list[StrictInt] = Field(default_factory=list, max_length=128)
    positive_values: list[StrictInt | str] = Field(default_factory=list, max_length=256)
    negative_values: list[StrictInt | str] = Field(default_factory=list, max_length=256)
    allowed_clock_kinds: list[Literal["empirical", "simulation"]] = Field(
        default_factory=lambda: ["empirical"], min_length=1, max_length=2
    )
    missing_outcomes: list[str] = Field(default_factory=lambda: ["missing", "censored"], max_length=16)
    assumptions: list[str] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def explicit_semantics(self):
        if bool(self.context_field) != bool(self.contexts) or (self.contexts and len(self.contexts) < 2):
            raise ValueError(
                "context field and two or more explicit ordered contexts must be declared together"
            )
        if len(set(self.contexts)) != len(self.contexts) or any(
            not name.strip() or len(name) > 128 for name in self.contexts
        ):
            raise ValueError("model contexts must have unique bounded names")
        if (
            self.context_field in {self.field, self.reference_field, self.return_field}
            and self.context_field is not None
        ):
            raise ValueError("context labels cannot replace a measured/reference value")
        if not re.fullmatch(r"[HS]\d{2}", self.profile_id):
            raise ValueError("mapping requires a selected layer profile")
        forbidden = {"passed", "pass", "success", "probe_passed", "assertions"}
        if any(
            name is not None and name.lower() in forbidden
            for name in (self.field, self.return_field, self.reference_field)
        ) or self.event_kind.lower().startswith("probe"):
            raise ValueError("probe verdicts cannot be statistical observations")
        if (self.value_kind == "text") != (self.width_bits is None):
            raise ValueError("native integer mappings require an exact width; text mappings have no width")
        if self.semantics == "text_classes_v1" and self.value_kind != "text":
            raise ValueError("text classification requires the text payload contract")
        if self.semantics != "text_classes_v1" and self.value_kind == "text":
            raise ValueError("integer semantics require an exact signed or unsigned payload contract")
        if len(set(self.allowed_clock_kinds)) != len(self.allowed_clock_kinds) or len(
            set(self.missing_outcomes)
        ) != len(self.missing_outcomes):
            raise ValueError("clock and missingness declarations must be unique")
        if self.semantics == "syscall_errno_v1":
            if (
                not self.return_field
                or self.return_width_bits is None
                or self.return_units is None
                or not self.selected_errnos
                or self.reference_field
                or self.positive_values
                or self.negative_values
            ):
                raise ValueError("syscall mapping requires only a return field and explicit selected errnos")
            if len(set(self.selected_errnos)) != len(self.selected_errnos) or any(
                not 1 <= item <= 4095 for item in self.selected_errnos
            ):
                raise ValueError("selected errno values must be unique positive native codes")
        elif self.semantics == "integer_reference_difference_v1":
            if (
                not self.reference_field
                or self.return_field
                or self.selected_errnos
                or self.positive_values
                or self.negative_values
                or self.return_width_bits is not None
                or self.return_units is not None
            ):
                raise ValueError("reference comparison requires exactly two typed integer fields")
        else:
            if (
                self.reference_field
                or self.return_field
                or self.selected_errnos
                or not self.positive_values
                or not self.negative_values
                or self.return_width_bits is not None
                or self.return_units is not None
            ):
                raise ValueError("classification requires explicit positive and negative native values")
            values = self.positive_values + self.negative_values
            expected = int if self.semantics == "integer_classes_v1" else str
            if any(type(value) is not expected for value in values) or len(set(values)) != len(values):
                raise ValueError("classification values must be disjoint, unique and have the declared type")
            if expected is str and any(
                value.lower() in {"passed", "failed", "pass", "fail"} for value in values
            ):
                raise ValueError("overall pass/fail labels cannot supply event observations")
        return self


class DriftRule(Contract):
    family_wise_alpha: float = Field(gt=0, lt=1)
    minimum_observed_per_group: StrictInt = Field(
        ge=1,
        le=4096,
        description="Minimum independently for every group and, for contextual GNN queries, every declared context; samples in another context never compensate",
    )
    maximum_excluded_fraction: float = Field(ge=0, le=1)
    maximum_age_seconds: float = Field(gt=0)
    action_on_drift: Literal["mark_stale_refit_required"] = "mark_stale_refit_required"


class TrialPlan(Contract):
    schema_version: Literal["active-computeference.trial-calibration.v1"] = (
        "active-computeference.trial-calibration.v1"
    )
    plan_id: str
    admitted_at: str
    model_semantic_sha256: str
    mapping_sha256: str
    target_id: str
    target_kind: Literal["virtual", "emulated"]
    boot_id: str
    workload_id: str
    workload_configuration_sha256: str
    collector_id: str
    collector_source_sha256: str
    fit_groups: list[str] = Field(min_length=1, max_length=32)
    validation_groups: list[str] = Field(min_length=1, max_length=32)
    test_groups: list[str] = Field(min_length=1, max_length=32)
    minimum_observed_per_group: StrictInt = Field(
        ge=1,
        le=4096,
        description="Minimum independently for every group and every GNN-declared context; samples in another context never compensate",
    )
    maximum_excluded_fraction: float = Field(ge=0, le=1)
    predictive_interval_mass: float = Field(gt=0, lt=1)
    thresholds: dict[str, float] = Field(min_length=1, max_length=6)
    measurement_role: str
    oracle_role: str
    independence_assumptions: list[str] = Field(min_length=1, max_length=32)
    observation_overhead: str
    drift: DriftRule

    @field_validator(
        "model_semantic_sha256", "mapping_sha256", "workload_configuration_sha256", "collector_source_sha256"
    )
    @classmethod
    def hashes(cls, value):
        return sha(value)

    @model_validator(mode="after")
    def prespecified(self):
        instant(self.admitted_at)
        groups = self.fit_groups + self.validation_groups + self.test_groups
        if any(not name.strip() for name in groups) or len(set(groups)) != len(groups):
            raise ValueError("fit, validation and held-out groups must be named, unique and disjoint")
        if set(self.thresholds) - METRICS or any(value < 0 for value in self.thresholds.values()):
            raise ValueError("only supported, nonnegative prespecified maximum-error thresholds are allowed")
        if self.measurement_role == self.oracle_role:
            raise ValueError(
                "measurement and oracle roles must be distinct; names alone do not establish independence"
            )
        return self


def mapping_identity(value: dict) -> str:
    return digest(ProjectionMapping.model_validate(value).model_dump())


def plan_identity(value: dict) -> str:
    return digest(TrialPlan.model_validate(value).model_dump())
