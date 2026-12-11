"""Public operation admission, durable client lifecycle and one ordered registry.

Request contracts and substantive adapters live in cohesive sibling modules.
Existing imports remain direct aliases; there are no forwarding handler wrappers.
"""

from __future__ import annotations

# Preserve the module's existing imported names as well as its supported API.
from dataclasses import dataclass as dataclass
from pathlib import Path
from typing import Any as Any
from typing import Callable as Callable
from typing import Literal as Literal

from pydantic import BaseModel as BaseModel
from pydantic import ConfigDict as ConfigDict
from pydantic import Field as Field

from .operation_contracts import (
    Arguments as Arguments,
)
from .operation_contracts import (
    ArtifactArgs as ArtifactArgs,
)
from .operation_contracts import (
    BundleArgs as BundleArgs,
)
from .operation_contracts import (
    CalibrateArgs as CalibrateArgs,
)
from .operation_contracts import (
    CampaignArgs as CampaignArgs,
)
from .operation_contracts import (
    CatalogValidationArgs as CatalogValidationArgs,
)
from .operation_contracts import (
    CompareArgs as CompareArgs,
)
from .operation_contracts import (
    ComposeModelsArgs as ComposeModelsArgs,
)
from .operation_contracts import (
    ControlArgs as ControlArgs,
)
from .operation_contracts import (
    CoverageRetentionArgs as CoverageRetentionArgs,
)
from .operation_contracts import (
    CPUArgs as CPUArgs,
)
from .operation_contracts import (
    DiagnoseArgs as DiagnoseArgs,
)
from .operation_contracts import (
    Empty as Empty,
)
from .operation_contracts import (
    EvidenceQualificationArgs as EvidenceQualificationArgs,
)
from .operation_contracts import (
    ExportArgs as ExportArgs,
)
from .operation_contracts import (
    IdentifierArgs as IdentifierArgs,
)
from .operation_contracts import (
    InferArgs as InferArgs,
)
from .operation_contracts import (
    LanguageTrialsArgs as LanguageTrialsArgs,
)
from .operation_contracts import (
    LayerCollectionArgs as LayerCollectionArgs,
)
from .operation_contracts import (
    ModelArgs as ModelArgs,
)
from .operation_contracts import (
    ModelExplorerArgs as ModelExplorerArgs,
)
from .operation_contracts import (
    NativeCohortArgs as NativeCohortArgs,
)
from .operation_contracts import (
    NativeCohortAssessmentArgs as NativeCohortAssessmentArgs,
)
from .operation_contracts import (
    NativeCohortLayerArgs as NativeCohortLayerArgs,
)
from .operation_contracts import (
    NativeCompositionArgs as NativeCompositionArgs,
)
from .operation_contracts import (
    NativePairArgs as NativePairArgs,
)
from .operation_contracts import (
    NativeProvisionArgs as NativeProvisionArgs,
)
from .operation_contracts import (
    NetworkProfileArgs as NetworkProfileArgs,
)
from .operation_contracts import (
    Operation as Operation,
)
from .operation_contracts import (
    PlanArgs as PlanArgs,
)
from .operation_contracts import (
    ProfileArgs as ProfileArgs,
)
from .operation_contracts import (
    QualifyArgs as QualifyArgs,
)
from .operation_contracts import (
    RecordArgs as RecordArgs,
)
from .operation_contracts import (
    RecordIdentifier as RecordIdentifier,
)
from .operation_contracts import (
    RecordsArgs as RecordsArgs,
)
from .operation_contracts import (
    ReviewArgs as ReviewArgs,
)
from .operation_contracts import (
    RuntimeProfileArgs as RuntimeProfileArgs,
)
from .operation_contracts import (
    StepArgs as StepArgs,
)
from .operation_contracts import (
    SyscallTrialsArgs as SyscallTrialsArgs,
)
from .operation_contracts import (
    TrialDriftArgs as TrialDriftArgs,
)
from .operation_contracts import (
    TrialEvaluationArgs as TrialEvaluationArgs,
)
from .operation_contracts import (
    TrialFitArgs as TrialFitArgs,
)
from .operation_contracts import (
    TrialPlan as TrialPlan,
)
from .operation_contracts import (
    TrialProjectionArgs as TrialProjectionArgs,
)
from .operation_evidence import (
    _assess_native_pairs as _assess_native_pairs,
)
from .operation_evidence import (
    _export_bundle as _export_bundle,
)
from .operation_evidence import (
    _inspect_record as _inspect_record,
)
from .operation_evidence import (
    _inspect_run as _inspect_run,
)
from .operation_evidence import (
    _qualify as _qualify,
)
from .operation_evidence import (
    _qualify_evidence as _qualify_evidence,
)
from .operation_evidence import (
    _records as _records,
)
from .operation_evidence import (
    _retain_source_coverage as _retain_source_coverage,
)
from .operation_evidence import (
    _review_discrepancy as _review_discrepancy,
)
from .operation_evidence import (
    _validate_record as _validate_record,
)
from .operation_evidence import (
    _verify_bundle as _verify_bundle,
)
from .operation_evidence import (
    _verify_provenance as _verify_provenance,
)
from .operation_generative import (
    _compose_models as _compose_models,
)
from .operation_generative import (
    _model_catalog as _model_catalog,
)
from .operation_generative import (
    _model_explorer as _model_explorer,
)
from .operation_generative import (
    _validate_model_catalog as _validate_model_catalog,
)
from .operation_models import (
    _admit as _admit,
)
from .operation_models import (
    _calibrate as _calibrate,
)
from .operation_models import (
    _compare as _compare,
)
from .operation_models import (
    _control as _control,
)
from .operation_models import (
    _diagnose as _diagnose,
)
from .operation_models import (
    _infer as _infer,
)
from .operation_models import (
    _model as _model,
)
from .operation_models import (
    _plan as _plan,
)
from .operation_models import (
    _trial_drift as _trial_drift,
)
from .operation_models import (
    _trial_evaluate as _trial_evaluate,
)
from .operation_models import (
    _trial_fit as _trial_fit,
)
from .operation_models import (
    _trial_project as _trial_project,
)
from .operation_models import (
    _validate_model as _validate_model,
)
from .operation_models import (
    _within_model_horizon as _within_model_horizon,
)
from .operation_native import (
    _assess_cohort as _assess_cohort,
)
from .operation_native import (
    _campaign as _campaign,
)
from .operation_native import (
    _collect_layer_campaign as _collect_layer_campaign,
)
from .operation_native import (
    _collect_syscall_trials as _collect_syscall_trials,
)
from .operation_native import (
    _cpu as _cpu,
)
from .operation_native import (
    _cpu_operation as _cpu_operation,
)
from .operation_native import (
    _describe as _describe,
)
from .operation_native import (
    _language_trials as _language_trials,
)
from .operation_native import (
    _native_composition as _native_composition,
)
from .operation_native import (
    _prepare_native_cohort as _prepare_native_cohort,
)
from .operation_native import (
    _profile as _profile,
)
from .operation_native import (
    _profile_network_collector as _profile_network_collector,
)
from .operation_native import (
    _profile_runtime as _profile_runtime,
)
from .operation_native import (
    _profiles as _profiles,
)
from .operation_native import (
    _provision_network as _provision_network,
)
from .operation_native import (
    _run_cohort_layer as _run_cohort_layer,
)
from .operation_native import (
    _run_suite as _run_suite,
)
from .paths import state_root
from .store import Store, canonical, digest

REGISTRY = {
    "profiles": Operation(Empty, _profiles, description="Inventory and admission status"),
    "describe": Operation(ProfileArgs, _describe),
    "validate-model": Operation(ModelArgs, _validate_model),
    "validate-record": Operation(RecordArgs, _validate_record),
    "infer": Operation(InferArgs, _infer, empirical=True),
    "diagnose": Operation(DiagnoseArgs, _diagnose, empirical=True),
    "plan": Operation(PlanArgs, _plan, empirical=True),
    "run-profile": Operation(ProfileArgs, _profile, empirical=True),
    "run-campaign": Operation(CampaignArgs, _campaign, empirical=True),
    "qualify": Operation(QualifyArgs, _qualify),
    "calibrate": Operation(CalibrateArgs, _calibrate, empirical=True),
}

def _validated_parameters(operation: str, parameters: dict | None) -> dict:
    """Admit the same finite JSON request before persistence or queue admission."""
    import math

    if operation not in REGISTRY:
        raise ValueError("unknown operation")
    validated = REGISTRY[operation].arguments.model_validate(
        {} if parameters is None else parameters
    ).model_dump()

    def check(value, depth=0):
        if depth > 64:
            raise ValueError("operation parameters exceed the JSON nesting limit")
        kind = type(value)
        if value is None or kind in (bool, int, str):
            return
        if kind is float and math.isfinite(value):
            return
        if kind is list:
            for item in value:
                check(item, depth + 1)
            return
        if kind is dict and all(type(key) is str for key in value):
            for item in value.values():
                check(item, depth + 1)
            return
        raise ValueError("operation parameters must contain only finite JSON values with string keys")

    check(validated)
    try:
        canonical(validated)
    except (TypeError, ValueError) as error:
        raise ValueError("operation parameters cannot be encoded as finite JSON") from error
    return validated

def execute_local(operation: str, parameters: dict, compiled=None) -> dict:
    validated = _validated_parameters(operation, parameters)
    spec = REGISTRY[operation]
    if spec.empirical:
        from .lab import is_guest

        if not is_guest():
            return {
                "status": "unavailable",
                "executed": False,
                "reason": "empirical execution requires dedicated lab VM",
            }
    if operation in (
        "infer",
        "plan",
        "compare",
        "control",
        "diagnose",
        "validate-model",
        "admit",
        "trial-fit",
    ):
        from .notation import admit_compiled_models

        compiled = admit_compiled_models(operation, validated, compiled)
    result = spec.handler(validated, compiled)
    result.setdefault("operation", operation)
    return result

class Client:
    def __init__(self, root: Path | str | None = None):
        self.store = Store(root or state_root())
        self.store.recover()
        from concurrent.futures import ThreadPoolExecutor
        from threading import BoundedSemaphore, Lock

        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="computeference")
        self._admission = BoundedSemaphore(16)
        self._lifecycle = Lock()
        self._closed = False

    def _require_open(self):
        if self._closed:
            raise ValueError("client is closed")

    def close(self):
        """Stop admission and drain accepted asynchronous work without cancelling it."""
        with self._lifecycle:
            self._closed = True
        self._pool.shutdown(wait=True)

    def __enter__(self):
        with self._lifecycle:
            self._require_open()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()

    def call(self, operation: str, parameters: dict | None = None) -> dict:
        validated = _validated_parameters(operation, parameters)
        with self._lifecycle:
            self._require_open()
            run = self.store.create_run(operation, validated)
        return self._perform(run, operation, validated)

    def _perform(self, run, operation, validated):
        spec = REGISTRY[operation]
        try:
            from .lab import execute, is_guest

            compiled = None
            if operation == "control":
                compiled = {
                    "agent": _model(validated),
                    "process": _model({"model": validated["process_model"]}),
                }
            elif operation in ("infer", "plan", "compare", "trial-fit"):
                compiled = _model(validated)
            elif operation == "diagnose":
                compiled = {name: _model({"model": path}) for name, path in validated["models"].items()}
            if operation == "review-discrepancy":
                compiled = self.store.record(validated["record_id"])
                if compiled["kind"] != "Discrepancy":
                    raise ValueError("review target must be a discrepancy")
            elif operation == "inspect-evidence":
                compiled = self.store.artifact(validated["artifact_id"])
            elif operation in (
                "qualify-evidence",
                "export-bundle",
                "inspect",
                "cancel",
                "inspect-record",
                "records",
                "retain-source-coverage",
            ):
                compiled = self.store
            if spec.empirical:
                request = {"operation": operation, "parameters": validated, "compiled": compiled}
                options = {"execution_id": run["id"]}
                if spec.execution_seconds is not None:
                    options["timeout"] = (
                        spec.execution_seconds[validated["campaign"]]
                        if isinstance(spec.execution_seconds, dict)
                        else spec.execution_seconds
                    )
                if is_guest():
                    from .execution import invoke_local

                    result = invoke_local(request, state_directory=self.store.root, **options)
                else:
                    result = execute(request, **options)
            else:
                result = execute_local(operation, validated, compiled)
        except Exception as error:
            result = {"status": "failed", "error": {"type": type(error).__name__, "message": str(error)}}
        failure_stage = "record-retention"
        try:
            if result.get("status") == "completed" and operation in ("record", "review-discrepancy"):
                kind = validated["record_type"] if operation == "record" else "Discrepancy"
                result["record_id"] = self.store.add_record(kind, result["record"])
            failure_stage = "request-digest"
            result["request_digest"] = digest(validated)
            failure_stage = "result-retention"
            finished = self.store.finish(run["id"], result)
        except Exception as error:
            # Read only durable state here: hydration of a corrupt cancellation
            # artifact can fail after finish has already committed a terminal row.
            with self.store.connection() as connection:
                current = connection.execute(
                    "SELECT state FROM runs WHERE id=?", (run["id"],)
                ).fetchone()
            if current is None or current["state"] != "running":
                raise
            failure = {
                "status": "failed",
                "operation": operation,
                "failure_stage": failure_stage,
                "request_digest": digest(run["request"]),
                "error": {"type": type(error).__name__, "message": str(error)},
            }
            if isinstance(result, dict) and "error" in result:
                try:
                    from .json_codec import loads

                    failure["original_error"] = loads(canonical(result["error"]))
                except Exception as encoding_error:
                    failure["original_error_unavailable"] = {
                        "type": type(encoding_error).__name__,
                        "message": str(encoding_error),
                        "scope": "Original handler error was not admitted as finite JSON; no value coercion.",
                    }
            # A second persistence failure propagates. Never report a durable
            # failure unless this actual terminal transition succeeds.
            finished = self.store.finish(run["id"], failure)
        response = {**finished["result"], "run_id": run["id"]}
        operation_run_id = finished["result"].get("run_id")
        if operation_run_id is not None and operation_run_id != run["id"]:
            response["operation_run_id"] = operation_run_id
        return response

    def submit(self, operation: str, parameters: dict | None = None) -> dict:
        from threading import Event

        validated = _validated_parameters(operation, parameters)
        publication = Event()
        accepted = False
        with self._lifecycle:
            self._require_open()
            if not self._admission.acquire(blocking=False):
                raise ValueError("job queue capacity exceeded")
            run = None
            try:
                run = self.store.create_run(operation, validated, queued=True)

                def work():
                    # The executor can enqueue before starting a new worker.
                    # An existing worker may take that item even if submit raises.
                    publication.wait()
                    if not accepted:
                        return
                    try:
                        started = self.store.start(run["id"])
                    except Exception as error:
                        # Startup can fail before the handler runs. Retain that
                        # failure without requiring the refused transition;
                        # persistence errors propagate instead of claiming success.
                        self.store.fail_queued(
                            run["id"],
                            {
                                "status": "failed",
                                "operation": operation,
                                "executed": False,
                                "failure_stage": "job-start",
                                "request_digest": digest(validated),
                                "error": {"type": type(error).__name__, "message": str(error)},
                            },
                        )
                        raise
                    if started:
                        self._perform(run, operation, validated)

                def release_accepted(completed):
                    if accepted:
                        self._admission.release()

                future = self._pool.submit(work)
                future.add_done_callback(release_accepted)
                accepted = True
            except BaseException as error:
                accepted = False
                try:
                    # Retain an unexecuted enqueue failure directly from
                    # queued; cancellation or another state winner stays intact.
                    if run is not None:
                        self.store.fail_queued(
                            run["id"],
                            {
                                "status": "failed",
                                "operation": operation,
                                "executed": False,
                                "request_digest": digest(validated),
                                "error": {
                                    "type": type(error).__name__,
                                    "message": "asynchronous execution could not be submitted",
                                },
                            },
                        )
                finally:
                    self._admission.release()
                raise
            finally:
                publication.set()
        return {"run_id": run["id"], "status": "queued"}

    def inspect(self, run_id: str) -> dict:
        parameters = REGISTRY["inspect"].arguments.model_validate({"run_id": run_id}).model_dump()
        return REGISTRY["inspect"].handler(parameters, self.store)["run"]

    def cancel(self, run_id: str) -> dict:
        parameters = REGISTRY["cancel"].arguments.model_validate({"run_id": run_id}).model_dump()
        return REGISTRY["cancel"].handler(parameters, self.store)["run"]

for _name in ("initialize", "step", "observe", "checkpoint", "restore", "replay"):
    REGISTRY[_name] = Operation(
        StepArgs if _name in ("step", "replay") else CPUArgs,
        _cpu_operation(_name),
        empirical=True,
        description="Bounded RV32I reference process; explicit checkpoint/program input",
    )

REGISTRY["record"] = Operation(
    RecordArgs, _validate_record, description="Retain a validated immutable contract/evidence record"
)

REGISTRY["review-discrepancy"] = Operation(ReviewArgs, _review_discrepancy)

REGISTRY["inspect-evidence"] = Operation(
    ArtifactArgs, lambda parameters, compiled: {"status": "completed", "record": compiled}
)

REGISTRY["admit"] = Operation(ModelArgs, _admit)

REGISTRY["run-suite"] = Operation(Empty, _run_suite, empirical=True)

REGISTRY["control"] = Operation(ControlArgs, _control, empirical=True)

REGISTRY["compare"] = Operation(CompareArgs, _compare, empirical=True)

REGISTRY["qualify-evidence"] = Operation(EvidenceQualificationArgs, _qualify_evidence)

REGISTRY["export-bundle"] = Operation(ExportArgs, _export_bundle)

REGISTRY["verify-bundle"] = Operation(BundleArgs, _verify_bundle)

REGISTRY["verify-provenance"] = Operation(Empty, _verify_provenance)

def _cancel_run(parameters, compiled=None):
    before = compiled.run(parameters["run_id"])
    run = compiled.cancel(parameters["run_id"])
    queue_confirmed = before["state"] == "queued" and run["state"] == "cancelled"
    def same_execution(value):
        return (
            isinstance(value, dict)
            and value.get("execution_id") == run["id"]
            and ("run_id" not in value or value["run_id"] == run["id"])
        )

    result = run.get("result")
    retained = result.get("execution") if isinstance(result, dict) else None
    if not (
        same_execution(retained)
        and retained.get("cancel_confirmed") is True
        and retained.get("cleanup_confirmed") is True
    ):
        retained = run.get("cancellation")
    if not same_execution(retained):
        retained = {}
    receipt = {
        "status": "completed",
        "execution_id": run["id"],
        "cancel_requested": bool(run["cancel_requested"]),
        "cancel_confirmed": queue_confirmed or retained.get("cancel_confirmed") is True,
        "cleanup_confirmed": queue_confirmed or retained.get("cleanup_confirmed") is True,
        "scope": "host admission queue"
        if queue_confirmed
        else "retained execution/cancellation evidence only",
    }
    if (
        run["state"] in ("running", "interrupted")
        and run["cancel_requested"]
        and REGISTRY[run["operation"]].empirical
    ):
        try:
            from .lab import cancel, is_guest

            if is_guest():
                from .execution import cancel as cancel_guest

                receipt = cancel_guest(run["id"])
            else:
                receipt = cancel(run["id"])
        except Exception as error:
            receipt = {
                "status": "unavailable",
                "execution_id": run["id"],
                "cancel_requested": True,
                "cancel_confirmed": False,
                "cleanup_confirmed": False,
                "reason": str(error),
            }
    return {"status": "completed", "run": compiled.note_cancellation(run["id"], receipt)}

REGISTRY["inspect"] = Operation(IdentifierArgs, _inspect_run)

REGISTRY["cancel"] = Operation(IdentifierArgs, _cancel_run)

REGISTRY["inspect-record"] = Operation(RecordIdentifier, _inspect_record)

REGISTRY["records"] = Operation(RecordsArgs, _records)

REGISTRY["run"] = Operation(ProfileArgs, _profile, empirical=True)

REGISTRY["run-language-trials"] = Operation(
    LanguageTrialsArgs,
    _language_trials,
    empirical=True,
    description="Predefined native compiler differential, Wasm/WASI trap or OpenJDK25 JFR trials",
)

REGISTRY.update(
    {
        "trial-project": Operation(TrialProjectionArgs, _trial_project, empirical=True),
        "trial-fit": Operation(TrialFitArgs, _trial_fit, empirical=True),
        "trial-evaluate": Operation(TrialEvaluationArgs, _trial_evaluate, empirical=True),
        "trial-drift": Operation(TrialDriftArgs, _trial_drift, empirical=True),
        "collect-syscall-trials": Operation(SyscallTrialsArgs, _collect_syscall_trials, empirical=True),
        "run-native-composition": Operation(
            NativeCompositionArgs,
            _native_composition,
            empirical=True,
            execution_seconds={"request": 180, "storage": 1800, "dma": 600, "boot": 1200, "retry": 240},
        ),
    }
)

REGISTRY["profile-runtime"] = Operation(
    RuntimeProfileArgs,
    _profile_runtime,
    empirical=True,
    description="Bounded Python 3.15 unprofiled/tracing/memory/wall/CPU sampling investigation",
    execution_seconds=600,
)

REGISTRY["collect-layer-campaign"] = Operation(
    LayerCollectionArgs,
    _collect_layer_campaign,
    empirical=True,
    description="Fixed VM-native layer collector with retained raw/reference observations",
    execution_seconds=1800,
)

REGISTRY["assess-native-pairs"] = Operation(
    NativePairArgs,
    _assess_native_pairs,
    description="Pure admission of retained native/reference pairs; never grants layer qualification",
)

REGISTRY["provision-network-tools"] = Operation(
    NativeProvisionArgs,
    _provision_network,
    empirical=True,
    description="Fixed pinned standalone native network/service tool build; immutable build manifests and failures retained",
    execution_seconds=1800,
)

REGISTRY["prepare-native-cohort"] = Operation(
    NativeCohortArgs,
    _prepare_native_cohort,
    empirical=True,
    description="Admit all30 distinct normative/empirical GNN models, native locks and prespecified calibration protocols",
    execution_seconds=300,
)

REGISTRY["run-cohort-layer"] = Operation(
    NativeCohortLayerArgs,
    _run_cohort_layer,
    empirical=True,
    description="Original-protocol native layer collection and three-backend fit/validation/heldout with interruption custody",
    execution_seconds=3600,
)

REGISTRY["assess-cohort"] = Operation(
    NativeCohortAssessmentArgs,
    _assess_cohort,
    empirical=True,
    description="Recompute all30 native/reference/three-backend obligations, compositions and exact source coverage from retained evidence",
    execution_seconds=900,
)

REGISTRY["retain-source-coverage"] = Operation(CoverageRetentionArgs, _retain_source_coverage)

REGISTRY["profile-network-collector"] = Operation(
    NetworkProfileArgs,
    _profile_network_collector,
    empirical=True,
    description="Separate Python3.15 development profiling of one fixed actual native collector; no scientific calibration or speedup claim",
    execution_seconds=420,
)


# Source inspection/export remain host-safe. Applied composition inference uses
# the same dedicated-VM route as the existing model inference operations.


REGISTRY.update({
    "model-catalog": Operation(Empty, _model_catalog, description="Inspect actual source-bound model laws and computing-domain connections"),
    "validate-model-catalog": Operation(CatalogValidationArgs, _validate_model_catalog, description="Reject changed sources, typed relations or model mappings"),
    "compose-models": Operation(ComposeModelsArgs, _compose_models, empirical=True, execution_seconds=300, description="Infer an explicit finite shared-regime composition through the dedicated VM"),
    "model-explorer": Operation(ModelExplorerArgs, _model_explorer, description="Export an offline source-bound model explorer without fitting or collecting data"),
})
