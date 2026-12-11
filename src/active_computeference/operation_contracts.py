"""Strict request contracts shared by the public operation registry and adapters.

Legacy imports from active_computeference.operations remain direct aliases to
these canonical classes. Their schemas and defaults retain the characterized cut.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field

from .generative.composition import CompositionSpec
from .native.network_profile import NetworkProfileArgs as NetworkProfileArgs
from .performance.contracts import RuntimeProfileArgs as RuntimeProfileArgs
from .trial_evidence.contracts import TrialPlan


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

class Empty(Arguments):
    pass

class ModelArgs(Arguments):
    model: str

class InferArgs(ModelArgs):
    data: list[Any]
    backend: str = "analytic"
    seed: int = Field(default=0, ge=0, le=2**32 - 1)
    configuration: dict[str, Any] = Field(default_factory=dict)

class DiagnoseArgs(Arguments):
    models: dict[str, str]
    data: list[Any]
    priors: dict[str, float] | None = None
    unknown_hypotheses: list[str] = Field(default_factory=list, max_length=64)

class PlanArgs(ModelArgs):
    preferences: list[float] | None = None
    horizon: int = Field(default=2, ge=1, le=8)
    initial_belief: list[float] | None = Field(default=None, min_length=1)
    allowed_actions: list[int] | None = Field(default=None, min_length=1, max_length=16)
    precision: float = Field(default=1.0, gt=0, le=1e6, allow_inf_nan=False)
    max_policies: int = Field(default=65536, ge=1, le=100000)

class ProfileArgs(Arguments):
    profile_id: str

class CampaignArgs(Arguments):
    campaign: str

class IdentifierArgs(Arguments):
    run_id: str

class ArtifactArgs(Arguments):
    artifact_id: str

class RecordArgs(Arguments):
    record_type: str
    record: dict[str, Any]

class CalibrateArgs(Arguments):
    protocol: dict[str, Any]
    observations: list[dict[str, Any]]

class QualifyArgs(Arguments):
    results: list[dict[str, Any]]

@dataclass(frozen=True)
class Operation:
    arguments: type[Arguments]
    handler: Callable
    empirical: bool = False
    description: str = ""
    execution_seconds: int | dict[str, int] | None = None

class CPUArgs(Arguments):
    checkpoint: dict[str, Any] | None = None
    program_hex: str = ""
    memory_size: int = Field(default=4096, ge=4, le=1048576)
    steps: int = Field(default=0, ge=0, le=10000)

class StepArgs(CPUArgs):
    steps: int = Field(default=1, ge=1, le=10000)
    expected_trace_sha256: str | None = None

class ReviewArgs(Arguments):
    record_id: str
    adoption: Literal["adopt", "decline", "defer"]
    reviewer: str
    rationale: str

class ControlArgs(ModelArgs):
    process_model: str
    backend: Literal["analytic", "numpyro", "rxinfer"] = "analytic"
    steps: int = Field(default=4, ge=1, le=32)
    horizon: int = Field(default=2, ge=1, le=8)
    seed: int = Field(default=0, ge=0, le=2**32 - 33)
    allowed_actions: list[int] | None = Field(default=None, min_length=1, max_length=16)

class CompareArgs(ModelArgs):
    data: list[Any]
    backends: list[Literal["analytic", "numpyro", "rxinfer"]] = Field(
        default_factory=lambda: ["analytic", "rxinfer", "numpyro"], min_length=2, max_length=3
    )
    seed: int = Field(default=0, ge=0, le=2**32 - 1)
    configuration: dict[str, Any] = Field(default_factory=dict)

class EvidenceQualificationArgs(Arguments):
    plan_record_id: str
    evidence_record_ids: list[str] = Field(min_length=1, max_length=1000)

class ExportArgs(Arguments):
    destination: str
    run_ids: list[str] = Field(default_factory=list, max_length=1000)
    record_ids: list[str] | None = Field(default=None, max_length=1000)
    include_source: bool = True

class BundleArgs(Arguments):
    path: str

class RecordIdentifier(Arguments):
    record_id: str

class RecordsArgs(Arguments):
    kind: str | None = None
    limit: int = Field(default=100, ge=1, le=1000)

class LanguageTrialsArgs(Arguments):
    family: Literal["compiler", "wasm", "jvm", "csmith", "alive2"]

class TrialProjectionArgs(Arguments):
    batches: list[dict[str, Any]] = Field(min_length=1, max_length=256)
    mapping: dict[str, Any]

class TrialFitArgs(ModelArgs):
    projected: dict[str, Any]
    plan: dict[str, Any]
    backend: Literal["analytic", "rxinfer", "numpyro"] = "analytic"
    seed: int = Field(default=0, ge=0, le=2**32 - 1)
    configuration: dict[str, Any] = Field(default_factory=dict)

class TrialEvaluationArgs(Arguments):
    fit: dict[str, Any]
    projected: dict[str, Any]
    plan: dict[str, Any]
    partition: Literal["validation", "test"] = "validation"
    validation_receipt: dict[str, Any] | None = None

class TrialDriftArgs(Arguments):
    fit: dict[str, Any]
    projected: dict[str, Any]
    plan: dict[str, Any]

class SyscallTrialsArgs(Arguments):
    plan: dict[str, Any]
    mapping: dict[str, Any]
    group: str = Field(min_length=1, max_length=128)
    trials: int = Field(default=64, ge=1, le=4096)
    seed: int = Field(default=0, ge=0, le=2**32 - 1)
    configuration: dict[str, Any] = Field(default_factory=dict)

class NativeCompositionArgs(Arguments):
    admission_record_id: str | None = None
    calibration_plan: TrialPlan | None = None
    campaign: Literal["request", "storage", "dma", "boot", "retry"]
    group: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")

class LayerCollectionArgs(Arguments):
    profile_id: str = Field(pattern=r"^(H(0[1-9]|1[0-4])|S(0[1-9]|1[0-6]))$")
    group: Literal["fit", "validation", "heldout"]
    repetitions: int = Field(default=1, ge=1, le=4)
    calibration_plan: TrialPlan | None = None

class NativePairArgs(Arguments):
    protocol: dict[str, Any]
    cases: list[dict[str, Any]] = Field(max_length=4096)

class NativeProvisionArgs(Arguments):
    jobs: int = Field(default=2, ge=1, le=4)

class NativeCohortArgs(Arguments):
    cohort_id: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
    )

class NativeCohortLayerArgs(Arguments):
    admission_record_id: str
    profile_id: str = Field(pattern=r"^(H(0[1-9]|1[0-4])|S(0[1-9]|1[0-6]))$")
    phase: Literal["fit", "validation", "heldout"]

class NativeCohortAssessmentArgs(Arguments):
    admission_record_id: str
    composition_record_ids: dict[Literal["request", "storage", "dma", "boot", "retry"], str] | None = None
    coverage_record_id: str | None = None

class CoverageRetentionArgs(Arguments):
    receipts: list[str] = Field(min_length=1, max_length=64)


class CatalogValidationArgs(Arguments):
    catalog: dict[str, Any]


class ComposeModelsArgs(Arguments):
    specification: CompositionSpec


class ModelExplorerArgs(Arguments):
    destination: str = Field(min_length=1, max_length=4096)
    composition: dict[str, Any] | None = None
