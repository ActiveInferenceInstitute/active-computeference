"""Build honest whole-cohort evidence from retained original native experiments."""

from __future__ import annotations

import hashlib
import shutil
import sys
import uuid
from pathlib import Path

from ..assurance import CAMPAIGNS, NEGATIVE_CONTROLS, QualificationPlan, assess
from ..contracts import CalibrationProtocol, EvidenceRecord, Outcome
from ..evidence_references import MAX_CLOSURE_AUDIT_BYTES, evidence_closure, read_referenced_file
from ..lab import is_guest
from ..paths import project_root, state_root
from ..provenance import source_identity
from ..stack.capabilities import scope_identity
from ..store import Store, digest, now
from .cohort_compositions import audit_composition
from .cohort_coverage import audit_coverage
from .cohort_native import audit_profile, records_for


def current_boot() -> str:
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def _runtime(lock):
    errors = []
    if (
        lock.get("schema_version") != "active-computeference.native-runtime-lock.v1"
        or lock.get("outcome") != "completed"
        or lock.get("errors")
        or not lock.get("tools")
        or not lock.get("fixed_helpers")
    ):
        errors.append("original immutable native runtime lock did not pass")
    if lock.get("boot_id") != current_boot():
        errors.append("original runtime lock boot differs from the current dedicated VM")
    python = lock.get("python", {})
    executable = Path(sys.executable).resolve()
    with executable.open("rb") as stream:
        python_sha = hashlib.file_digest(stream, "sha256").hexdigest()
    if python != {"version": sys.version, "executable": str(executable), "sha256": python_sha}:
        errors.append("current Python runtime differs from original native runtime lock")
    for name, tool in lock.get("tools", {}).items():
        found = shutil.which(name)
        if tool.get("status") == "unavailable":
            if found is not None:
                errors.append(name + ": native dependency availability changed after admission")
            continue
        if found is None or str(Path(found).resolve()) != tool.get("path"):
            errors.append(name + ": native dependency path changed after admission")
        files = {tool["path"]: tool["sha256"], **tool.get("library_sha256", {})}
        for path, expected in files.items():
            with Path(path).open("rb") as stream:
                actual = hashlib.file_digest(stream, "sha256").hexdigest()
            if actual != expected:
                errors.append(name + ": native executable/library identity changed after admission")
    for name, helper in lock.get("fixed_helpers", {}).items():
        path = Path(helper["path"])
        if path.is_symlink() or not path.is_file():
            errors.append(name + ": fixed helper is unavailable or aliased")
            continue
        metadata = path.stat()
        if (
            hashlib.sha256(path.read_bytes()).hexdigest() != helper.get("sha256")
            or metadata.st_uid != helper.get("uid")
            or oct(metadata.st_mode & 0o777) != helper.get("mode")
        ):
            errors.append(name + ": fixed helper identity/ownership changed after admission")
    for name, expected in lock.get("native_libraries", {}).items():
        with Path(name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                errors.append(name + ": selected native shared-library identity changed after admission")
    for name, expected in lock.get("kernel_parameters", {}).items():
        if (Path("/proc/sys") / name).read_text().strip() != expected:
            errors.append(name + ": fixed VM kernel target parameter changed after admission")
    return errors


def _closure(store, roots):
    body = {"artifacts": sorted(set(roots))}
    sha = store.publish(body)
    return evidence_closure(
        [],
        [
            {
                "id": "cohort-retained-artifact-audit",
                "kind": "CohortArtifactSelection",
                "digest": sha,
                "record": body,
            }
        ],
        store.artifact,
        lambda ref: read_referenced_file(project_root(), ref),
        maximum_bytes=MAX_CLOSURE_AUDIT_BYTES,
        retain_payloads=False,
    )


def _identities(profile, plan):
    values = {
        key: getattr(profile, key)
        for key in (
            "profile_sha256",
            "model_sha256",
            "adapter_sha256",
            "native_lock_sha256",
            "configuration_sha256",
            "oracle",
            "measurement",
        )
    }
    values.update(
        target=profile.target,
        source_sha256=plan.source_sha256,
        lab_target=plan.target,
        native_clauses_sha256=digest(profile.native_clauses),
        selected_capabilities_sha256=scope_identity(profile.profile_id),
    )
    if profile.empirical_model_ref is not None:
        values.update(
            empirical_model_sha256=profile.empirical_model_sha256,
            comparison_relation_sha256=digest(profile.comparison_relation.model_dump(mode="json")),
        )
    return values


def _retain(
    store,
    *,
    claim,
    plane,
    target_kind,
    scope,
    identities,
    report,
    passed,
    assumptions,
    metrics=None,
    thresholds=None,
    sample_size=0,
):
    body = {
        **report,
        "evidence_references": {
            "schema_version": "1.0.0",
            "artifacts": [
                {"sha256": sha, "role": "original-native-cohort-witness"}
                for sha in report.get("artifacts", [])
            ],
            "files": [],
        },
    }
    raw = store.publish(body)
    record = EvidenceRecord.model_validate(
        {
            "evidence_id": str(uuid.uuid4()),
            "claim_id": claim,
            "assertion": "Original source/boot-bound native cohort obligation was re-admitted from retained actual observations and independently recomputed references; see retained report for failures and missing obligations",
            "plane": plane,
            "target_kind": target_kind,
            "scope": scope,
            "assumptions": assumptions,
            "identities": identities,
            "method": "Exact original cohort/phase/group/CAS admission, independent native predicates, retained-trace corruption controls and frozen-backend numerical re-evaluation; no experimental rerun or best-run selection",
            "outcome": Outcome.PASSED if passed else Outcome.FAILED,
            "artifacts": [raw],
            "metrics": {} if metrics is None else metrics,
            "thresholds": {} if thresholds is None else thresholds,
            "sample_size": sample_size,
            "uncertainty": {
                "scope": "Prespecified selected virtual/emulated workloads only; native reference failure fractions are predicate metrics, never empirical posterior observations",
                "reasons": report.get("reasons", []),
                "backend_fit_artifacts": report.get("backend_fit_artifacts", {}),
                "evaluation_artifacts": report.get("evaluation_artifacts", {}),
            },
            "independence_limitations": [
                "Shared boot/workload processes and layer dependencies remain explicit; no product of dependent layer posteriors is formed",
                "CAS identities establish byte custody, not independent authentication of an investigator",
            ],
            "invalidation_triggers": [
                "source, native dependency, target, boot, configuration, model, mapping or original protocol differs"
            ],
            "timestamp": now(),
        }
    ).model_dump(mode="json")
    return store.add_record("EvidenceRecord", record)


def assess_cohort(admission_record_id, *, composition_record_ids=None, coverage_record_id=None, store=None):
    """Assess all declared obligations, including every missing/failed one.

    Native measurements and backend requests are never executed here. Actual
    retained native predicates, projections, controls, fit identities, scoring
    metrics and coverage arcs are re-admitted under the original source/boot.
    """
    store = store or Store(state_root())
    original = store.record(admission_record_id)
    if original["kind"] != "NativeCohortAdmission":
        raise ValueError("original retained NativeCohortAdmission required")
    admission = original["record"]
    plan_record = store.record(admission["qualification_plan_record_id"])
    if plan_record["kind"] != "QualificationPlan":
        raise ValueError("cohort must reference its original whole-stack QualificationPlan")
    plan = QualificationPlan.model_validate(plan_record["record"])
    before, global_reasons = source_identity(), []
    if admission.get("qualification_plan") != plan.model_dump(mode="json"):
        global_reasons.append("cohort supplied plan differs from the exact original retained plan")
    if admission.get("source_sha256") != before["sha256"] or plan.source_sha256 != before["sha256"]:
        global_reasons.append("current source differs from original cohort admission")
    try:
        boot = current_boot()
        if not is_guest() or boot != admission["boot_id"]:
            global_reasons.append("current dedicated VM/boot differs from original cohort admission")
        global_reasons.extend(_runtime(store.artifact(admission["runtime_lock_artifact"])))
    except (ValueError, KeyError, TypeError, OSError, AttributeError) as error:
        global_reasons.append("current native dependency/boot admission failed: " + str(error))
    phase_records = records_for(store, "NativeCohortPhase", admission_record_id)
    phase_intents = records_for(store, "NativeCohortPhaseIntent", admission_record_id)
    composition_records = records_for(store, "NativeCohortComposition", admission_record_id)
    composition_intents = records_for(store, "NativeCohortCompositionIntent", admission_record_id)
    if composition_record_ids is not None:
        if len(composition_record_ids) != len(set(composition_record_ids)) or set(composition_record_ids) != {
            row["id"] for row in composition_records
        }:
            global_reasons.append("composition selection omitted or duplicated a retained original attempt")
    evidence_ids, pending_evidence, profile_reports = [], [], []
    for profile in plan.profiles:
        try:
            report = audit_profile(
                profile,
                admission,
                [r for r in phase_records if r["record"].get("profile_id") == profile.profile_id],
                [r for r in phase_intents if r["record"].get("profile_id") == profile.profile_id],
                store,
            )
            _closure(store, report["artifacts"])
        except (ValueError, KeyError, TypeError, OSError, IndexError, AttributeError) as error:
            report = {
                "profile_id": profile.profile_id,
                "reasons": [
                    "retained native/closure assessment failed: " + type(error).__name__ + ": " + str(error)
                ],
                "artifacts": [],
                "native_passed": False,
                "controls_passed": False,
                "empirical_passed": False,
                "metrics": {},
                "reference_metric": None,
                "observed_predicates": 0,
                "sample_size": 0,
                "passed_capabilities": [],
                "reference_groups": [],
                "empirical_groups": [],
            }
        report["reasons"] = sorted(set(report["reasons"] + global_reasons))
        report["artifacts"] = sorted(set(report["artifacts"] + [original["digest"], plan_record["digest"]]))
        profile_reports.append(report)
        identities = _identities(profile, plan)
        assumptions = (
            admission.get("trial_plans", {})
            .get(profile.profile_id, {})
            .get("independence_assumptions", ["Required original scientific assumptions are absent"])
        )
        for dimension, plane in (
            ("native_conformance", "semantic-test"),
            ("reference_calibration", "numerical-witness"),
            ("empirical_calibration", "empirical-calibration"),
            ("negative_controls", "semantic-test"),
        ):
            ids, metrics, thresholds, sample, scope = dict(identities), {}, {}, 0, [profile.profile_id]
            if dimension == "native_conformance":
                passed = report["native_passed"]
                scope += report["passed_capabilities"]
            elif dimension == "negative_controls":
                passed = report["controls_passed"]
                if passed:
                    scope += sorted(NEGATIVE_CONTROLS)
            else:
                protocol_id = (
                    profile.reference_protocol
                    if dimension == "reference_calibration"
                    else profile.calibration_protocol
                )
                protocol_record = store.record(protocol_id)
                if protocol_record["kind"] != "CalibrationProtocol":
                    raise ValueError("original retained calibration protocol required")
                protocol = CalibrationProtocol.model_validate(protocol_record["record"])
                ids["calibration_protocol"] = digest(protocol.model_dump(mode="json"))
                thresholds = protocol.thresholds
                if dimension == "reference_calibration":
                    metrics = (
                        {"native_reference_failure_fraction": report["reference_metric"]}
                        if report["reference_metric"] is not None
                        else {}
                    )
                    sample = report["observed_predicates"]
                    passed = report["native_passed"] and report["reference_metric"] == 0
                    scope += report["reference_groups"]
                else:
                    # A single-model (legacy) admission calibrates its one admitted model;
                    # assurance.inspect binds exactly this hash, so it is never None.
                    ids["model_sha256"] = (
                        profile.empirical_model_sha256
                        if profile.empirical_model_ref is not None
                        else profile.model_sha256
                    )
                    metrics, sample, passed = (
                        report["metrics"],
                        report["sample_size"],
                        report["empirical_passed"],
                    )
                    scope += report["empirical_groups"]
            pending_evidence.append(
                dict(
                    claim=profile.claims[dimension],
                    plane=plane,
                    target_kind=profile.target_kind,
                    scope=scope,
                    identities=ids,
                    report=report,
                    passed=passed and not global_reasons,
                    assumptions=assumptions,
                    metrics=metrics,
                    thresholds=thresholds,
                    sample_size=sample,
                )
            )
    composition_reports = []
    for campaign in CAMPAIGNS:
        report = audit_composition(campaign, composition_records, composition_intents, admission, store)
        try:
            _closure(store, report["artifacts"])
        except (ValueError, KeyError, TypeError, OSError, AttributeError) as error:
            report["outcome"] = "failed"
            report["reasons"].append("native composition raw closure is unavailable/corrupt: " + str(error))
        report["reasons"] += global_reasons
        report["artifacts"] = sorted(
            set(
                report["artifacts"]
                + [original["digest"], plan_record["digest"], admission["runtime_lock_artifact"]]
            )
        )
        composition_reports.append(report)
        passed = report["outcome"] == "passed" and not global_reasons
        ids = {
            "source_sha256": plan.source_sha256,
            "target": plan.target,
            "plan_sha256": plan_record["digest"],
            "adapter_sha256": plan.profiles[0].adapter_sha256,
            "profile_set_sha256": digest({p.profile_id: p.profile_sha256 for p in plan.profiles}),
            "selected_capabilities_sha256": scope_identity(campaign),
            "execution_kind": "native-composition",
        }
        pending_evidence.append(
            dict(
                claim=plan.compositions[campaign],
                plane="semantic-test",
                target_kind=plan.target_kind,
                scope=[
                    campaign,
                    *report["passed_capabilities"],
                    *(sorted(NEGATIVE_CONTROLS) if passed else []),
                ],
                identities=ids,
                report=report,
                passed=passed,
                assumptions=plan.limitations,
            )
        )
    coverage = audit_coverage(store, coverage_record_id, before)
    after = source_identity()
    try:
        if after != before or current_boot() != admission["boot_id"]:
            global_reasons.append("source or boot changed during cohort assessment")
    except OSError as error:
        global_reasons.append("final boot identity unavailable: " + str(error))
    # Retain claim outcomes only after the entire source/boot audit. A change
    # during the assessment cannot leave earlier claims marked successful.
    for candidate in pending_evidence:
        candidate["report"]["reasons"] = sorted(set(candidate["report"]["reasons"] + global_reasons))
        candidate["passed"] = candidate["passed"] and not global_reasons
        evidence_ids.append(_retain(store, **candidate))
    scientific = assess(store, admission["qualification_plan_record_id"], evidence_ids)
    full = scientific["full_stack_qualified"] and coverage["outcome"] == "passed" and not global_reasons
    body = {
        "schema_version": "active-computeference.native-cohort-assessment.v1",
        "admission_record_id": admission_record_id,
        "qualification_plan_record_id": admission["qualification_plan_record_id"],
        "source_before": before,
        "source_after": after,
        "boot_id": admission["boot_id"],
        "evidence_record_ids": evidence_ids,
        "profiles": profile_reports,
        "compositions": composition_reports,
        "coverage": coverage,
        "scientific_assessment": scientific,
        "global_reasons": sorted(set(global_reasons)),
        "full_stack_qualified": full,
        "physical_qualified": False,
        "outcome": "passed" if full else "failed",
        "limitations": plan.limitations,
        "evidence_references": {
            "schema_version": "1.0.0",
            "artifacts": [
                {"sha256": store.record(identity)["digest"], "role": "whole-stack-original-cohort-evidence"}
                for identity in evidence_ids
            ]
            + [{"sha256": sha, "role": "source-coverage-witness"} for sha in coverage["artifacts"]],
            "files": [],
        },
    }
    record_id = store.add_record("NativeCohortAssessment", body)
    return {
        "status": "completed",
        "outcome": body["outcome"],
        "assessment_record_id": record_id,
        "full_stack_qualified": full,
        "physical_qualified": False,
        "qualified_profiles": scientific["qualified_profiles"],
        "coverage_outcome": coverage["outcome"],
        "global_reasons": body["global_reasons"],
        "evidence_record_ids": evidence_ids,
        "assessment_artifact": store.record(record_id)["digest"],
    }
