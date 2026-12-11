"""Ordered scientific collection/fitting with retained intents and no best-run selection."""

from __future__ import annotations

import re
from pathlib import Path

from ..lab import is_guest
from ..notation import load_model
from ..paths import project_root, state_root
from ..provenance import source_identity
from ..store import Store, now
from ..trial_evidence import evaluate_fit, fit_query, project_batches
from .catalogue import HARDWARE, OS_RUNTIME
from .runner import collect_layer
from .trace_controls import batch_controls


def _records(store, kind, admission_id, profile):
    return [
        r
        for r in store.records(kind, limit=1000)
        if r["record"].get("admission_record_id") == admission_id and r["record"].get("profile_id") == profile
    ]


def _admission(store, identity):
    value = store.record(identity)
    if value["kind"] != "NativeCohortAdmission":
        raise ValueError("original retained native cohort admission required")
    admission = value["record"]
    if source_identity()["sha256"] != admission["source_sha256"]:
        raise ValueError("scientific source changed after original cohort admission")
    if Path("/proc/sys/kernel/random/boot_id").read_text().strip() != admission["boot_id"]:
        raise ValueError("outer VM boot changed after original cohort admission")
    return admission


def _native(profile, result, store):
    if profile in HARDWARE:
        from ..native.hardware_calibration import assess_native

        raw = result
        if "campaign" in result:
            store.publish(result["campaign"])
    elif profile in OS_RUNTIME:
        from ..native.os_runtime.conformance import assess_native

        raw = result
    elif profile in ("S09", "S10"):
        from ..native.service_trials.conformance import assess_native

        raw = store.artifact(result["raw_native_artifact"])
    else:
        from ..native.network_trials.conformance import assess_native

        raw = store.artifact(result["raw_native_artifact"])
    return assess_native(profile, raw)


def conformance_rows(value):
    rows = value.get("capabilities")
    if isinstance(rows, dict):
        return rows
    return {row["capability"]: row for row in value.get("selected_capabilities", [])}


def predicate_passed(row):
    if "predicate_satisfied" in row:
        return row["predicate_satisfied"] is True
    if "passed" in row:
        return row["passed"] is True
    return row.get("outcome") == "passed"


def missing_event_batch_reason(repetition, raw, result_artifact):
    """Describe the actual failed collector envelope and point to its retained bytes."""
    reason = f"native repetition {repetition} lacks an original-plan-bound event batch"
    outcome = raw.get("outcome", raw.get("status"))
    error = raw.get("error")
    if outcome in ("failed", "unavailable", "unsupported", "inconclusive"):
        reason += f" (collector outcome: {outcome})"
    error_type = error.get("type") if isinstance(error, dict) else None
    if isinstance(error_type, str) and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,79}", error_type):
        reason += f" (collector error: {error_type})"
    return reason + f" (result artifact: {result_artifact})"


def run_profile_phase(*, admission_record_id, profile_id, phase, store=None):
    if not is_guest():
        return {
            "status": "unavailable",
            "executed": False,
            "reason": "native scientific cohort runs only in dedicated VM",
        }
    if phase not in ("fit", "validation", "heldout"):
        raise ValueError("one declared scientific phase required")
    store = store or Store(state_root())
    admission = _admission(store, admission_record_id)
    if profile_id not in admission["metadata"]:
        raise ValueError("selected profile absent from admitted whole-stack cohort")
    existing = _records(store, "NativeCohortPhase", admission_record_id, profile_id)
    if any(r["record"]["phase"] == phase for r in existing):
        raise ValueError("phase already retained; best-run selection or silent replacement is forbidden")
    intents = _records(store, "NativeCohortPhaseIntent", admission_record_id, profile_id)
    if any(r["record"]["phase"] == phase for r in intents):
        raise ValueError(
            "phase intent already exists; preserve interrupted/failed attempt and admit a reviewed fresh cohort"
        )
    previous = {r["record"]["phase"]: r["record"] for r in existing}
    routes = admission["backend_routes"]
    if phase != "fit":
        fit = previous.get("fit")
        if (
            fit is None
            or set(fit.get("fits", {})) != set(routes)
            or not all(store.artifact(sha)["data"]["usable"] for sha in fit["fits"].values())
        ):
            raise ValueError(
                "all originally selected native/backend fits must be usable before new observations"
            )
    if phase == "heldout":
        validation = previous.get("validation")
        if (
            validation is None
            or set(validation.get("evaluations", {})) != set(routes)
            or not all(
                store.artifact(sha)["status"] == "passed" for sha in validation["evaluations"].values()
            )
        ):
            raise ValueError("heldout remains reserved until all original fits and validation receipts pass")
    intent = {
        "admission_record_id": admission_record_id,
        "profile_id": profile_id,
        "phase": phase,
        "started_at": now(),
        "source_sha256": admission["source_sha256"],
        "boot_id": admission["boot_id"],
        "outcome": "admitted-not-completed",
        "interruption_policy": "retained intent never becomes manufactured success",
    }
    intent_id = store.add_record("NativeCohortPhaseIntent", intent)
    data, plan = admission["metadata"][profile_id], admission["trial_plans"][profile_id]
    native_phase = "test" if phase == "heldout" else phase
    parameters = {
        "profile_id": profile_id,
        "group": phase,
        "repetitions": len(data["groups"][native_phase]),
        "calibration_plan": plan,
    }
    from ..native.os_runtime.readiness import LANGUAGE_TOOLS

    if profile_id in LANGUAGE_TOOLS:
        lock = store.artifact(admission["runtime_lock_artifact"])
        parameters["admitted_language_readiness"] = lock["language_readiness"][profile_id]
    collection = collect_layer(
        parameters,
        store,
    )
    collection_sha = store.publish(collection)
    batches, assessments, controls, reasons = [], [], [], []
    for row in collection["repetitions"]:
        result = store.artifact(row["result_artifact"])
        if "batch" not in result:
            reasons.append(
                missing_event_batch_reason(row["repetition"], result, row["result_artifact"])
            )
            continue
        batch = result["batch"]
        # Actual supplied bodies are published under their content hashes. This
        # repairs no missing data and never rebinds a protocol post hoc.
        if store.publish(batch["events"]) != batch["raw_artifacts"].get("native_events"):
            raise ValueError("native event body differs from declared raw identity")
        if isinstance(result.get("campaign"), dict):
            store.publish(result["campaign"])
        for name, sha in batch["raw_artifacts"].items():
            store.artifact(sha)  # every declared raw child must already exist
        batches.append(batch)
        try:
            native = _native(profile_id, result, store)
            rows = conformance_rows(native)
            if not rows or not all(predicate_passed(w) for w in rows.values()):
                reasons.append("one or more native selected-capability predicates failed")
            assessments.append(
                {"result_artifact": row["result_artifact"], "assessment_artifact": store.publish(native)}
            )
        except (ValueError, KeyError, TypeError, OSError) as error:
            reasons.append("native assessment failed: " + type(error).__name__ + ": " + str(error))
        control = batch_controls(batch, data["mapping"])
        controls.append(store.publish(control))
        if control["outcome"] != "passed":
            reasons.append("retained native trace corruption controls did not establish sensitivity")
    fits, evaluations, projected_sha = {}, {}, None
    if len(batches) == len(data["groups"][native_phase]):
        try:
            projected = project_batches(batches, data["mapping"])
            projected_sha = store.publish(projected)
            model = load_model(project_root() / data["empirical_model_ref"])
            for index, backend in enumerate(routes):
                if phase == "fit":
                    config = admission.get("backend_configuration", {}).get(backend, {})
                    fitted = fit_query(
                        model,
                        projected,
                        plan,
                        backend=backend,
                        seed=21000
                        + int(profile_id[1:]) * 100
                        + index
                        + (10000 if profile_id[0] == "S" else 0),
                        configuration=config,
                    )
                    fits[backend] = store.publish(fitted)
                    if not fitted["data"]["usable"]:
                        reasons.append(backend + ": fit unusable: " + "; ".join(fitted["data"]["reasons"]))
                else:
                    fitted = store.artifact(previous["fit"]["fits"][backend])
                    validation_receipt = (
                        store.artifact(previous["validation"]["evaluations"][backend])
                        if phase == "heldout"
                        else None
                    )
                    evaluation = evaluate_fit(
                        fitted,
                        projected,
                        plan,
                        partition="test" if phase == "heldout" else "validation",
                        validation_receipt=validation_receipt,
                    )
                    evaluations[backend] = store.publish(evaluation)
                    if evaluation["status"] != "passed":
                        reasons.append(backend + ": " + phase + " " + evaluation["status"])
        except (ValueError, KeyError, TypeError, OSError) as error:
            reasons.append(
                "projection/inference/evaluation failure: " + type(error).__name__ + ": " + str(error)
            )
    else:
        reasons.append("one or more required original native groups are absent")
    if _admission(store, admission_record_id)["source_sha256"] != admission["source_sha256"]:
        reasons.append("source admission changed")
    body = {
        "schema_version": "active-computeference.native-cohort-phase.v1",
        "admission_record_id": admission_record_id,
        "intent_record_id": intent_id,
        "profile_id": profile_id,
        "phase": phase,
        "source_sha256": admission["source_sha256"],
        "boot_id": admission["boot_id"],
        "started_at": intent["started_at"],
        "completed_at": now(),
        "collection_artifact": collection_sha,
        "projection_artifact": projected_sha,
        "native_assessments": assessments,
        "trace_control_artifacts": controls,
        "fits": fits,
        "evaluations": evaluations,
        "outcome": "passed" if not reasons else "inconclusive",
        "reasons": reasons,
        "profile_qualified": False,
    }
    record_id = store.add_record("NativeCohortPhase", body)
    return {
        "status": "completed" if not reasons else "inconclusive",
        "executed": True,
        "outcome": body["outcome"],
        "phase_record_id": record_id,
        "profile_id": profile_id,
        "phase": phase,
        "reasons": reasons,
        "fits": fits,
        "evaluations": evaluations,
        "full_stack_qualified": False,
    }
