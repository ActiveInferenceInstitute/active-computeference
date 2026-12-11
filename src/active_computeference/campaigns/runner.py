"""VM-only fixed collector dispatch with immutable result and raw receipt custody."""

from __future__ import annotations

import importlib
import tempfile
import uuid
from pathlib import Path

from ..lab import is_guest
from ..paths import state_root
from ..provenance import source_identity
from ..stack.harness import run_bounded, target_fingerprint
from ..store import Store, now

HARDWARE = {f"H{i:02}" for i in range(1, 9)} | {"S15"}
OS_RUNTIME = {f"H{i:02}" for i in range(9, 15)} | {"S01", "S02", "S03"}
NETWORK = {f"S{i:02}" for i in range(4, 15)} | {"S16"}


def collector_module(profile_id: str) -> str:
    for profiles, module in (
        (HARDWARE, "hardware_calibration"),
        (OS_RUNTIME, "os_runtime_campaign"),
        (NETWORK, "network_trials"),
    ):
        if profile_id in profiles:
            return "active_computeference.native." + module
    raise ValueError("native calibration requires one of the thirty selected profiles")


def collect_layer(parameters: dict, store: Store | None = None) -> dict:
    """Collect observations only; a collector result cannot discharge a gate."""
    module_name = collector_module(parameters["profile_id"])
    if not is_guest():
        return {
            "status": "unavailable",
            "executed": False,
            "reason": "native campaigns require the dedicated VM",
        }
    try:
        collector = importlib.import_module(module_name).collect
    except (ModuleNotFoundError, AttributeError) as error:
        return {"status": "unavailable", "executed": False, "reason": str(error), "collector": module_name}
    store = store or Store(state_root())
    before = source_identity()
    target = target_fingerprint()
    directory = Path(tempfile.mkdtemp(prefix="computeference-layer-campaign-"))
    started = now()
    calibration_plan = parameters.get("calibration_plan")
    if calibration_plan is not None:
        from ..trial_evidence.contracts import TrialPlan, instant

        calibration_plan = TrialPlan.model_validate(calibration_plan).model_dump(mode="json")
        if instant(calibration_plan["admitted_at"]) > instant(started):
            raise ValueError("native calibration protocol cannot be admitted in the future")
    language_refusal = None
    if calibration_plan is not None and "admitted_language_readiness" in parameters:
        from ..native.os_runtime.readiness import language_readiness

        original = parameters["admitted_language_readiness"]
        actual = language_readiness(parameters["profile_id"])
        if original != actual or actual["status"] != "ready":
            language_refusal = {
                "status": "unavailable",
                "outcome": "unavailable",
                "executed": False,
                "profile_id": parameters["profile_id"],
                "group": parameters["group"],
                "reason": "language prerequisites differ from original admission"
                if original != actual else "language prerequisites unavailable at original admission",
                "admitted_language_readiness": original,
                "observed_language_readiness": actual,
            }
    repetitions = []
    for repetition in range(parameters["repetitions"]):
        scratch = directory / str(repetition)
        scratch.mkdir(mode=0o700)
        try:
            arguments = (parameters["profile_id"], scratch, run_bounded, parameters["group"], repetition)
            if language_refusal is not None:
                result = language_refusal
            elif calibration_plan is None:
                result = collector(*arguments)
            else:
                result = collector(*arguments, trial_plan=calibration_plan)
            if not isinstance(result, dict):
                raise ValueError("native collector must return a structured record")
        except Exception as error:
            result = {
                "status": "failed",
                "outcome": "failed",
                "error": {"type": type(error).__name__, "message": str(error)},
            }
        artifact = store.publish(result)
        summary = {
            key: result[key]
            for key in ("status", "outcome", "profile_id", "group", "trace_complete", "error")
            if key in result
        }
        repetitions.append({"repetition": repetition, "result_artifact": artifact, "result": summary})
    after = source_identity()
    stable = before == after
    body = {
        "schema_version": "active-computeference.native-campaign-collection.v1",
        "collection_id": str(uuid.uuid4()),
        "profile_id": parameters["profile_id"],
        "group": parameters["group"],
        "status": "completed" if stable else "inconclusive",
        "executed": language_refusal is None,
        "collector": module_name,
        "started_at": started,
        "completed_at": now(),
        "target": target,
        "source_before": before,
        "source_after": after,
        "source_stable": stable,
        "calibration_plan": calibration_plan,
        "repetitions": repetitions,
        "retained_guest_directory": str(directory),
        "evidence_references": {
            "schema_version": "1.0.0",
            "artifacts": [
                {"sha256": row["result_artifact"], "role": "native-collector-result"} for row in repetitions
            ],
            "files": [],
        },
        "profile_qualified": False,
        "limitations": [
            "Collection completion does not imply native conformance or empirical calibration.",
            "Guest scratch remains retained; only explicitly referenced raw payloads are portable evidence.",
            "Qualification requires a prespecified independent protocol, complete selected capabilities and compositions.",
        ],
    }
    store.add_record("NativeCampaignCollection", body)
    return body
