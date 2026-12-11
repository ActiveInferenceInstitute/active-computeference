"""Re-admit retained native phases without executing or selecting new experiments."""

from __future__ import annotations

from collections import Counter

from ..json_codec import canonical
from ..stack.capabilities import required_capabilities
from ..store import digest
from ..trial_evidence import evaluate_fit, project_batches
from ..trial_evidence.calibration import _fit
from ..trial_evidence.contracts import EventBatch, TrialPlan, instant
from .catalogue import HARDWARE, OS_RUNTIME, profile_metadata, trial_plan
from .cohort_execution import _native, conformance_rows, missing_event_batch_reason, predicate_passed
from .trace_controls import batch_controls

PHASES = ("fit", "validation", "heldout")
BACKENDS = {"analytic", "rxinfer", "numpyro"}


def admit_fitted_result(fitted, plan, backend, configuration, training_projection):
    """Reparse original GNN authority before admitting a retained backend result."""
    data = _fit(fitted, plan)
    if (
        data["requested_backend"] != backend
        or data["backend_configuration"] != configuration
        or not data["usable"]
    ):
        raise ValueError("requested native backend/configuration did not execute an admitted usable fit")
    if data["training_projection"] != training_projection:
        raise ValueError("fit used a different native training projection")
    return data


def native_envelope_report(profile_id, raw, native, source_sha256):
    """Admit each fixed collector's actual schema without relabelling outcomes.

    Hardware returns a campaign with per-observation outcomes, OS/runtime uses
    an aggregate outcome, and network/services use status plus executed. Their
    native assessors likewise have distinct, explicit conformance envelopes.
    No absent field is interpreted as success outside its declared family.
    """
    network = {"S04", "S05", "S06", "S07", "S08", "S11", "S12", "S13", "S14", "S16"}
    if profile_id not in HARDWARE | OS_RUNTIME | network | {"S09", "S10"}:
        raise ValueError("one declared native profile required")
    family = (
        "hardware"
        if profile_id in HARDWARE
        else "os-runtime"
        if profile_id in OS_RUNTIME
        else "service"
        if profile_id in {"S09", "S10"}
        else "network"
    )
    reasons = []
    if not isinstance(raw, dict) or not isinstance(native, dict):
        return {
            "schema_family": family,
            "outcome": "failed",
            "reasons": ["native collection and assessment envelopes must be objects"],
        }
    if raw.get("profile_id") != profile_id or native.get("profile_id") != profile_id:
        reasons.append("native collection/assessment profile identity differs")
    if (
        not isinstance(raw.get("batch"), dict)
        or raw.get("group") != raw["batch"].get("group")
        or not isinstance(raw.get("group"), str)
        or not raw["group"]
    ):
        reasons.append("native collection group differs from its original event batch")
    # Contradictory optional envelope fields remain unsuccessful, including on
    # schema families that declare completion through another mandatory field.
    for value, label in ((raw, "collection"), (native, "assessment")):
        if "status" in value and value["status"] != "completed":
            reasons.append(label + " status is unsuccessful or unknown")
        if "outcome" in value and value["outcome"] not in ("passed", "completed"):
            reasons.append(label + " outcome is unsuccessful or unknown")
        if "executed" in value and value["executed"] is not True:
            reasons.append(label + " execution is not confirmed")
    source_prefix = "execution_source_" if family == "hardware" else "source_"
    before, after = raw.get(source_prefix + "before"), raw.get(source_prefix + "after")
    if not isinstance(before, dict) or before != after or before.get("sha256") != source_sha256:
        reasons.append("native collection source differs from the original admitted source")
    wanted = set(required_capabilities(profile_id))
    if family == "hardware":
        campaign = raw.get("campaign")
        if raw.get("calibratable") is not True or raw.get("execution_source_stable") is not True:
            reasons.append("hardware execution lacks its pre-admitted stable collection envelope")
        if (
            not isinstance(campaign, dict)
            or campaign.get("schema_version") != "1.0.0"
            or campaign.get("profile") != profile_id
        ):
            reasons.append("hardware campaign envelope is absent or unknown")
        else:
            observations = campaign.get("observations")
            partition = "held-out" if raw.get("group") == "heldout" else raw.get("group")
            if (
                not isinstance(observations, list)
                or not observations
                or any(
                    not isinstance(row, dict)
                    or row.get("outcome") != "completed"
                    or row.get("partition") != partition
                    for row in observations
                )
            ):
                reasons.append(
                    "hardware observation outcome/partition is incomplete, unsuccessful or unknown"
                )
        rows = native.get("selected_capabilities")
        if (
            native.get("outcome") != "passed"
            or not isinstance(rows, list)
            or any(not isinstance(row, dict) for row in rows)
        ):
            reasons.append("hardware native assessment envelope is incomplete or unsuccessful")
        elif (
            any(not isinstance(row.get("capability"), str) for row in rows)
            or len(rows) != len(wanted)
            or {row.get("capability") for row in rows} != wanted
            or any(row.get("outcome") != "passed" for row in rows)
        ):
            reasons.append("hardware selected capability outcomes are incomplete, duplicated or unsuccessful")
    else:
        rows = native.get("capabilities")
        if (
            not isinstance(rows, dict)
            or set(rows) != wanted
            or any(not isinstance(row, dict) for row in rows.values())
        ):
            reasons.append("native selected capability inventory is incomplete or malformed")
        elif family == "network":
            if (
                native.get("schema_version") != "active-computeference.native-conformance-witnesses.v1"
                or native.get("all_selected_predicates_satisfied") is not True
                or any(
                    row.get("predicate_satisfied") is not True
                    or row.get("outcome") != "completed"
                    or row.get("capability_id") != key
                    for key, row in rows.items()
                )
            ):
                reasons.append("network selected native predicate envelope is incomplete or unsuccessful")
        elif native.get("outcome") != "passed" or any(
            row.get("passed") is not True if family == "service" else row.get("outcome") != "passed"
            for row in rows.values()
        ):
            reasons.append("native assessment envelope is incomplete or unsuccessful")
        if family == "os-runtime":
            if (
                raw.get("schema_version") != "1.0.0"
                or raw.get("campaign_id") != "os-runtime-calibration-v4"
                or raw.get("outcome") != "passed"
            ):
                reasons.append("OS/runtime collection envelope is unknown or unsuccessful")
            if native.get("schema_version") != "active-computeference.native-conformance.v1" or native.get(
                "native_result_sha256"
            ) != digest(raw):
                reasons.append("OS/runtime assessment is not bound to the original native result")
        elif raw.get("status") != "completed" or raw.get("executed") is not True:
            reasons.append("network/service collection did not execute to completed status")
    return {"schema_family": family, "outcome": "passed" if not reasons else "failed", "reasons": reasons}


def records_for(store, kind: str, admission_id: str) -> list[dict]:
    """Read every retained record of this cohort, with an explicit size bound."""
    with store.connection() as connection:
        selected = connection.execute(
            "SELECT id FROM records WHERE kind=? ORDER BY created", (kind,)
        ).fetchall()
    if len(selected) > 10000:
        raise ValueError("cohort record inventory exceeds its explicit bound")
    return [
        row
        for entry in selected
        if (row := store.record(entry["id"]))["record"].get("admission_record_id") == admission_id
    ]


def artifact(store, identity, retained: set[str]):
    value = store.artifact(identity)
    retained.add(identity)
    return value


def phase_identity(phase, admission, original, *, start=None) -> list[str]:
    reasons = []
    if (
        phase.get("source_sha256") != admission["source_sha256"]
        or phase.get("boot_id") != admission["boot_id"]
    ):
        reasons.append("phase source/boot differs from original admission")
    try:
        if (
            not instant(admission["admitted_at"])
            <= instant(phase["started_at"])
            <= instant(phase["completed_at"])
            <= instant(original["created"])
        ):
            reasons.append("phase chronology differs from retained admission/completion")
        if start is not None and instant(phase["started_at"]) < instant(start):
            reasons.append("phase started before its required frozen predecessor")
    except (ValueError, KeyError, TypeError):
        reasons.append("phase chronology is missing or invalid")
    if phase.get("outcome") != "passed":
        reasons.append("retained phase outcome is unsuccessful")
    return reasons


def audit_profile(profile, admission, phases: list[dict], intents: list[dict], store) -> dict:
    """Recompute every selected native predicate, projection, control and score."""
    identity = profile.profile_id
    metadata, plan_body = admission["metadata"][identity], admission["trial_plans"][identity]
    plan = TrialPlan.model_validate(plan_body)
    wanted = required_capabilities(identity)
    retained, reasons, native_reasons, control_reasons, inference_reasons = set(), [], [], [], []
    artifact(store, admission["runtime_lock_artifact"], retained)
    for protocol_id in (profile.reference_protocol, profile.calibration_protocol):
        retained.add(store.record(protocol_id)["digest"])
    selected, projections, assessments, control_rows = {}, {}, [], []
    predicate_results, batches_by_phase, phase_reports = [], {}, {}
    current_metadata = profile_metadata(identity)
    if metadata != current_metadata:
        reasons.append("original metadata differs from current parsed GNN/collector/configuration authority")
    if profile.native_lock_sha256 != admission["runtime_lock_artifact"]:
        reasons.append("profile native dependency lock differs from the original cohort runtime lock")
    if (
        artifact(store, profile.configuration_sha256, retained)
        != current_metadata["configuration"]["configuration"]
    ):
        reasons.append("admitted native configuration differs from current fixed collector configuration")
    if (
        profile.normative_model_ref != current_metadata["normative_model_ref"]
        or profile.empirical_model_ref != current_metadata["empirical_model_ref"]
        or profile.model_sha256 != current_metadata["normative_semantic_sha256"]
        or profile.empirical_model_sha256 != current_metadata["empirical_semantic_sha256"]
    ):
        reasons.append("explicit normative/empirical GNN authority differs from original admission")
    if plan.model_dump() != trial_plan(
        current_metadata,
        cohort_id=admission["cohort_id"],
        boot_id=admission["boot_id"],
        admitted_at=plan.admitted_at,
    ):
        reasons.append(
            "original trial parameters/mapping/groups/thresholds differ from the source-defined GNN protocol"
        )
    if set(admission["backend_routes"]) != BACKENDS or len(admission["backend_routes"]) != 3:
        inference_reasons.append("all three original backend routes are required exactly once")
    if plan.model_semantic_sha256 != profile.empirical_model_sha256:
        reasons.append("empirical TrialPlan differs from the explicitly admitted GNN model")
    if plan.boot_id != admission["boot_id"]:
        reasons.append("trial boot differs from cohort admission")
    if metadata["target_id"] != profile.target or metadata["target_kind"] != profile.target_kind:
        reasons.append("native target differs from profile admission")
    for name in PHASES:
        matches = [row for row in phases if row["record"].get("phase") == name]
        matching_intents = [row for row in intents if row["record"].get("phase") == name]
        if len(matches) != 1 or len(matching_intents) != 1:
            reasons.append(
                name
                + ": exactly one original phase and intent are required; missing/duplicate attempts cannot be selected away"
            )
            continue
        original, intent = matches[0], matching_intents[0]
        body = original["record"]
        retained.update((original["digest"], intent["digest"]))
        selected[name] = body
        local = phase_identity(body, admission, original)
        if body.get("intent_record_id") != intent["id"]:
            local.append("phase does not reference its exact original intent")
        intent_body = intent["record"]
        if any(
            intent_body.get(key) != body.get(key)
            for key in ("source_sha256", "boot_id", "started_at", "profile_id", "phase")
        ):
            local.append("phase and pre-execution intent identities differ")
        if instant(intent["created"]) > instant(body["completed_at"]):
            local.append("intent was retained after native completion")
        batches, group_names = [], []
        try:
            collection = artifact(store, body["collection_artifact"], retained)
            partition = "test" if name == "heldout" else name
            expected_groups = metadata["groups"][partition]
            if (
                collection.get("source_before", {}).get("sha256") != admission["source_sha256"]
                or collection.get("source_after", {}).get("sha256") != admission["source_sha256"]
                or collection.get("source_stable") is not True
            ):
                local.append("native collection source is absent, changed or stale")
            if (
                collection.get("profile_id") != identity
                or collection.get("group") != name
                or collection.get("executed") is not True
                or collection.get("status") != "completed"
                or collection.get("calibration_plan") != plan.model_dump(mode="json")
            ):
                local.append("native collection profile/phase/execution/original protocol differs")
            repetitions = collection.get("repetitions", [])
            if len(repetitions) != len(expected_groups) or [r.get("repetition") for r in repetitions] != list(
                range(len(expected_groups))
            ):
                local.append("required native repetition inventory is incomplete or duplicated")
            assessment_refs = body.get("native_assessments", [])
            control_refs = body.get("trace_control_artifacts", [])
            if len(assessment_refs) != len(repetitions) or len(control_refs) != len(repetitions):
                local.append("every native repetition needs an independent assessment and retained controls")
            for index, row in enumerate(repetitions):
                raw = artifact(store, row["result_artifact"], retained)
                if "batch" not in raw:
                    local.append(missing_event_batch_reason(row["repetition"], raw, row["result_artifact"]))
                    continue
                batch = EventBatch.model_validate(raw["batch"]).model_dump(mode="json")
                if (
                    not instant(body["started_at"])
                    <= instant(collection["started_at"])
                    <= instant(batch["started_at"])
                    <= instant(batch["completed_at"])
                    <= instant(collection["completed_at"])
                    <= instant(body["completed_at"])
                ):
                    local.append("native collection/batch chronology is outside its original phase")
                if (
                    batch["protocol_sha256"] != digest(plan.model_dump())
                    or batch["boot_id"] != admission["boot_id"]
                    or instant(batch["started_at"]) < instant(admission["admitted_at"])
                ):
                    local.append("native batch predates or differs from original cohort protocol/boot")
                batches.append(batch)
                group_names.append(batch["group"])
                for key, sha in batch["raw_artifacts"].items():
                    child = artifact(store, sha, retained)
                    if key == "native_events" and child != batch["events"]:
                        local.append("native event body differs from its raw CAS witness")
                if identity == "S06":
                    from ..native.network_trials.contracts import S06_FRESH_TOPOLOGY_SEEDS
                    from ..native.network_trials.fixed_network import fresh_topology_identity

                    if batch["group"] in S06_FRESH_TOPOLOGY_SEEDS:
                        collection_sha = raw["raw_native_artifact"]
                        topology_collection = artifact(store, collection_sha, retained)
                        if (
                            batch["raw_artifacts"].get("raw_native_collection") != collection_sha
                            or batch["run_id"] != fresh_topology_identity(topology_collection, batch["group"])
                        ):
                            local.append("S06 event batch does not bind its native topology identity")
                actual = _native(identity, raw, store)
                rows = conformance_rows(actual)
                assessments.append(actual)
                if set(rows) != set(wanted):
                    native_reasons.append(name + ": selected capability inventory differs from admission")
                for capability in wanted:
                    predicate_results.append(
                        (
                            name,
                            batch["group"],
                            capability,
                            predicate_passed(rows[capability]) if capability in rows else None,
                        )
                    )
                envelope = native_envelope_report(identity, raw, actual, admission["source_sha256"])
                native_reasons.extend(name + ": " + reason for reason in envelope["reasons"])
                matching = [r for r in assessment_refs if r.get("result_artifact") == row["result_artifact"]]
                if (
                    len(matching) != 1
                    or canonical(artifact(store, matching[0]["assessment_artifact"], retained))
                    != canonical(actual)
                ):
                    local.append("retained independent native assessment differs from recomputation")
                recomputed_controls = batch_controls(batch, metadata["mapping"])
                control_rows.append(recomputed_controls)
                if (
                    recomputed_controls["outcome"] != "passed"
                    or index >= len(control_refs)
                    or artifact(store, control_refs[index], retained) != recomputed_controls
                ):
                    control_reasons.append(
                        name + ": native trace controls are absent, failed or differ from recomputation"
                    )
            if Counter(group_names) != Counter(expected_groups):
                local.append("actual native group inventory differs from prespecified independent groups")
            else:
                projected = project_batches(batches, metadata["mapping"])
                if artifact(store, body["projection_artifact"], retained) != projected:
                    local.append("retained projection differs from actual original native batches")
                projections[name] = projected
                batches_by_phase[name] = batches
        except (ValueError, KeyError, TypeError, OSError, IndexError, AttributeError) as error:
            local.append("native retained-data admission failed: " + type(error).__name__ + ": " + str(error))
        phase_reports[name] = {"reasons": local, "native_groups": group_names}
        reasons.extend(name + ": " + reason for reason in local)
    if set(selected) != set(PHASES):
        reasons.append("all three ordered native phases are required")
    else:
        for earlier, later in (("fit", "validation"), ("validation", "heldout")):
            if instant(selected[later]["started_at"]) < instant(selected[earlier]["completed_at"]):
                reasons.append(later + " started before " + earlier + " completion/freeze")
    fits, evaluations = {}, {"validation": {}, "heldout": {}}
    if set(projections) == set(PHASES):
        for backend in admission["backend_routes"]:
            try:
                if set(selected["fit"].get("fits", {})) != BACKENDS or any(
                    set(selected[name].get("evaluations", {})) != BACKENDS
                    for name in ("validation", "heldout")
                ):
                    raise ValueError(
                        "all three original backend fits and both evaluation inventories are required"
                    )
                fitted = artifact(store, selected["fit"]["fits"][backend], retained)
                admit_fitted_result(
                    fitted,
                    plan,
                    backend,
                    admission["backend_configuration"].get(backend, {}),
                    projections["fit"],
                )
                fits[backend] = fitted
                validation = evaluate_fit(fitted, projections["validation"], plan, partition="validation")
                retained_validation = artifact(
                    store, selected["validation"]["evaluations"][backend], retained
                )
                if retained_validation != validation or validation["status"] != "passed":
                    raise ValueError(
                        "matching validation evaluation failed or differs from exact recomputation"
                    )
                evaluations["validation"][backend] = validation
                heldout = evaluate_fit(
                    fitted, projections["heldout"], plan, partition="test", validation_receipt=validation
                )
                retained_heldout = artifact(store, selected["heldout"]["evaluations"][backend], retained)
                if retained_heldout != heldout or heldout["status"] != "passed":
                    raise ValueError(
                        "matching reserved heldout evaluation failed or differs from exact recomputation"
                    )
                evaluations["heldout"][backend] = heldout
            except (ValueError, KeyError, TypeError, OSError, IndexError, AttributeError) as error:
                inference_reasons.append(backend + ": " + type(error).__name__ + ": " + str(error))
    else:
        inference_reasons.append("complete native training/validation/heldout projections are absent")
    expected_predicates = len(wanted) * sum(len(groups) for groups in metadata["groups"].values())
    complete_predicates = len(predicate_results) == expected_predicates and all(
        row[3] is not None for row in predicate_results
    )
    reference_metric = (
        sum(row[3] is False for row in predicate_results) / expected_predicates
        if complete_predicates
        else None
    )
    heldout = list(evaluations["heldout"].values())
    all_evaluations = [item for partition in evaluations.values() for item in partition.values()]
    metrics = (
        {name: max(item["data"]["metrics"][name] for item in all_evaluations) for name in plan.thresholds}
        if len(all_evaluations) == 6
        else {}
    )
    sample_size = sum(group["observed"] for group in heldout[0]["data"]["groups"]) if heldout else 0
    failures = sorted(set(reasons + native_reasons + control_reasons + inference_reasons))
    return {
        "profile_id": identity,
        "reasons": failures,
        "phase_reports": phase_reports,
        "native_reasons": sorted(set(reasons + native_reasons)),
        "control_reasons": sorted(set(reasons + control_reasons)),
        "inference_reasons": sorted(set(reasons + native_reasons + control_reasons + inference_reasons)),
        "native_passed": not reasons and not native_reasons and complete_predicates,
        "reference_metric": reference_metric,
        "observed_predicates": len(predicate_results),
        "expected_predicates": expected_predicates,
        "passed_capabilities": [
            cap
            for cap in wanted
            if all(row[3] is True for row in predicate_results if row[2] == cap)
            and sum(row[2] == cap for row in predicate_results) == expected_predicates // len(wanted)
        ],
        "controls_passed": not reasons
        and not control_reasons
        and len(control_rows) == sum(len(groups) for groups in metadata["groups"].values()),
        "empirical_passed": not failures and len(heldout) == 3,
        "metrics": metrics,
        "sample_size": sample_size,
        "reference_groups": plan.test_groups,
        "empirical_groups": plan.validation_groups + plan.test_groups,
        "backend_fit_artifacts": selected.get("fit", {}).get("fits", {}),
        "evaluation_artifacts": {
            name: selected.get(name, {}).get("evaluations", {}) for name in ("validation", "heldout")
        },
        "artifacts": sorted(retained),
        "qualification": "separate whole-stack assurance decision required",
    }
