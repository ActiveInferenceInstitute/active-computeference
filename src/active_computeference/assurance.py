"""Evidence-backed qualification; probe passes never discharge scientific obligations."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Literal

from pydantic import Field, field_validator, model_validator

from .contracts import CalibrationProtocol, EvidenceRecord, Outcome, Record
from .stack.capabilities import required_capabilities, scope_identity
from .store import Store, canonical, digest

DIMENSIONS = ("native_conformance", "reference_calibration", "empirical_calibration", "negative_controls")
CAMPAIGNS = ("storage", "request", "dma", "boot", "retry")
NEGATIVE_CONTROLS = {"types", "units", "ordering", "clocks", "trace_completeness", "dependency_identities"}
MAX_WITNESS_ARTIFACTS = 65536
_WITNESS_FIELDS = {
    "composition": {"campaign": str, "outcome": str, "reasons": list, "passed_capabilities": list},
    "profile": {
        "profile_id": str,
        "native_passed": bool,
        "controls_passed": bool,
        "empirical_passed": bool,
        "metrics": dict,
        "observed_predicates": int,
        "sample_size": int,
        "reasons": list,
        "passed_capabilities": list,
        "reference_groups": list,
        "empirical_groups": list,
    },
}


def _sha(value: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("identities require exact SHA-256 digests")
    return value


def _instant(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("evidence timestamps require an explicit timezone")
    return parsed.astimezone(timezone.utc)


def derive_obligation(report: dict, dimension: str):
    """Recompute one claim exactly as cohort_evidence.assess_cohort derives it from a witness report.

    Returns (passed, metrics, sample_size, supported_scope). ``dimension`` is a profile
    dimension or "composition".
    """
    if dimension == "composition":
        passed = report["outcome"] == "passed" and not report["reasons"]
        controls = sorted(NEGATIVE_CONTROLS) if passed else []
        return passed, {}, 0, [report["campaign"], *report["passed_capabilities"], *controls]
    scope, metrics, sample = [report["profile_id"]], {}, 0
    if dimension == "native_conformance":
        passed = report["native_passed"]
        scope += report["passed_capabilities"]
    elif dimension == "negative_controls":
        passed = report["controls_passed"]
        scope += sorted(NEGATIVE_CONTROLS) if passed else []
    elif dimension == "reference_calibration":
        value = report["reference_metric"]
        metrics = {} if value is None else {"native_reference_failure_fraction": value}
        sample, passed = report["observed_predicates"], report["native_passed"] and value == 0
        scope += report["reference_groups"]
    else:
        metrics, sample, passed = report["metrics"], report["sample_size"], report["empirical_passed"]
        scope += report["empirical_groups"]
    return passed, metrics, sample, scope


def _witness_shape(payload, kind) -> bool:
    """A recomputable witness has exactly typed derivation inputs; bool never passes for int."""
    if any(type(payload.get(name)) is not expected for name, expected in _WITNESS_FIELDS[kind].items()):
        return False
    names = ("passed_capabilities",) + (("reference_groups", "empirical_groups") if kind == "profile" else ())
    if any(type(item) is not str for name in names for item in payload[name]):
        return False
    value = payload.get("reference_metric", 0)
    return kind == "composition" or (
        "reference_metric" in payload and (value is None or type(value) in (int, float))
    )


def _admit_witness(store, key: str, plan_digest: str):
    """Read one cited witness payload and its declared closure; unavailable bytes are reported elsewhere."""
    try:
        payload = store.artifact(key)
    except (ValueError, OSError):
        return None, []
    artifacts = payload.get("artifacts") if isinstance(payload, dict) else None
    if (
        not isinstance(artifacts, list)
        or not 1 <= len(artifacts) <= MAX_WITNESS_ARTIFACTS
        or any(type(sha) is not str or not re.fullmatch(r"[0-9a-f]{64}", sha) for sha in artifacts)
    ):
        return None, ["retained artifact is not a recomputable cohort witness payload"]
    reasons = []
    if plan_digest not in artifacts:
        reasons.append("witness payload is not bound to this qualification plan")
    expected = [{"sha256": sha, "role": "original-native-cohort-witness"} for sha in artifacts]
    references = payload.get("evidence_references")
    if not isinstance(references, dict) or references.get("artifacts") != expected:
        reasons.append("witness evidence references differ from its declared artifact closure")
    for sha in artifacts:
        try:
            store.artifact(sha)
        except (ValueError, OSError):
            reasons.append("witness closure artifact is unavailable or corrupt")
            break
    return payload, reasons


class NormativeEmpiricalRelation(Record):
    """A scoped comparison agreement; it never equates observation and specification."""

    kind: Literal["normative_empirical_comparison"] = "normative_empirical_comparison"
    normative_model_sha256: str
    empirical_model_sha256: str
    observation_contract: str = Field(min_length=1)
    comparison_method: str = Field(min_length=1)
    limitations: list[str] = Field(min_length=1)

    @field_validator("normative_model_sha256", "empirical_model_sha256")
    @classmethod
    def model_identities(cls, value):
        return _sha(value)

    @field_validator("observation_contract", "comparison_method")
    @classmethod
    def substantive_methods(cls, value):
        if not value.strip():
            raise ValueError("model comparison requires substantive methods and observation contracts")
        return value

    @field_validator("limitations")
    @classmethod
    def substantive_limitations(cls, values):
        if any(not value.strip() for value in values):
            raise ValueError("model comparison limitations cannot be blank")
        return values


class ProfileAdmission(Record):
    profile_id: str
    target: str
    target_kind: Literal["virtual", "emulated"]
    profile_sha256: str
    model_sha256: str
    normative_model_ref: str | None = None
    empirical_model_ref: str | None = None
    empirical_model_sha256: str | None = None
    comparison_relation: NormativeEmpiricalRelation | None = None
    adapter_sha256: str
    native_lock_sha256: str
    configuration_sha256: str
    native_clauses: list[str] = Field(min_length=1)
    oracle: str = Field(min_length=1)
    measurement: str = Field(min_length=1)
    calibration_protocol: str
    reference_protocol: str
    # Values are the claim IDs expected in retained EvidenceRecord objects.
    claims: dict[str, str]

    @field_validator(
        "profile_id", "target", "oracle", "measurement", "calibration_protocol", "reference_protocol"
    )
    @classmethod
    def substantive_identities(cls, value):
        if not value.strip():
            raise ValueError("profile admission requires substantive identities")
        return value

    @field_validator("claims")
    @classmethod
    def substantive_claims(cls, values):
        if any(not value.strip() for value in values.values()):
            raise ValueError("profile claim identities cannot be blank")
        return values

    @field_validator("normative_model_ref", "empirical_model_ref")
    @classmethod
    def project_model_reference(cls, value):
        if value is not None:
            path = PurePosixPath(value)
            if (
                not value.strip()
                or path.is_absolute()
                or ".." in path.parts
                or "\\" in value
                or not value.endswith(".gnn.md")
            ):
                raise ValueError("model reference must name a project-relative GNN document")
        return value

    @model_validator(mode="after")
    def complete(self):
        for key in (
            "profile_sha256",
            "model_sha256",
            "adapter_sha256",
            "native_lock_sha256",
            "configuration_sha256",
        ):
            _sha(getattr(self, key))
        separate_model = (
            self.normative_model_ref,
            self.empirical_model_ref,
            self.empirical_model_sha256,
            self.comparison_relation,
        )
        if any(value is not None for value in separate_model):
            if any(value is None for value in separate_model):
                raise ValueError(
                    "separate model admission requires normative/empirical references, empirical hash and comparison relation"
                )
            _sha(self.empirical_model_sha256)
            if (
                self.comparison_relation.normative_model_sha256 != self.model_sha256
                or self.comparison_relation.empirical_model_sha256 != self.empirical_model_sha256
            ):
                raise ValueError(
                    "comparison relation must bind the admitted normative and empirical model hashes"
                )
        if set(self.claims) != set(DIMENSIONS) or len(set(self.claims.values())) != len(DIMENSIONS):
            raise ValueError("all independent profile obligations require distinct claims")
        if self.oracle == self.measurement:
            raise ValueError("measurement and independent oracle roles must differ")
        if self.reference_protocol == self.calibration_protocol:
            raise ValueError("reference and empirical calibration require separate protocols")
        if any(not clause.strip() or "pending" in clause.lower() for clause in self.native_clauses):
            raise ValueError("unresolved native clauses cannot be admitted")
        return self


class QualificationPlan(Record):
    plan_id: str
    source_sha256: str
    target: str
    target_kind: Literal["virtual", "emulated"]
    profiles: list[ProfileAdmission]
    compositions: dict[str, str]
    limitations: list[str] = Field(min_length=1)

    @field_validator("plan_id", "target")
    @classmethod
    def substantive_target(cls, value):
        if not value.strip():
            raise ValueError("qualification plan and target identities cannot be blank")
        return value

    @field_validator("compositions")
    @classmethod
    def substantive_composition_claims(cls, values):
        if any(not value.strip() for value in values.values()):
            raise ValueError("composition claim identities cannot be blank")
        return values

    @field_validator("limitations")
    @classmethod
    def substantive_limitations(cls, values):
        if any(not value.strip() for value in values):
            raise ValueError("qualification limitations cannot be blank")
        return values

    @model_validator(mode="after")
    def whole_stack(self):
        _sha(self.source_sha256)
        expected = {f"H{x:02}" for x in range(1, 15)} | {f"S{x:02}" for x in range(1, 17)}
        if len(self.profiles) != 30 or {p.profile_id for p in self.profiles} != expected:
            raise ValueError("whole-stack plans require all30 distinct selected profiles")
        if set(self.compositions) != set(CAMPAIGNS) or len(set(self.compositions.values())) != 5:
            raise ValueError("all five composition campaigns require distinct claims")
        claims = [claim for profile in self.profiles for claim in profile.claims.values()]
        claims += list(self.compositions.values())
        if len(claims) != len(set(claims)):
            raise ValueError("claims must be distinct across profiles and compositions")
        return self


def assess(store: Store, plan_record_id: str, evidence_record_ids: list[str]) -> dict:
    """Evaluate immutable, prespecified claims against current sources and artifacts.

    A passed assessment means the recorded evidence obligations were discharged.
    It does not independently authenticate an investigator's assertions or establish
    untested behavior. Scientific review and physical coverage remain explicit.
    """
    from .notation import load_model
    from .paths import project_root
    from .provenance import source_identity
    from .stack.harness import adapter_source_digest
    from .stack.profiles import list_profiles

    retained = store.record(plan_record_id)
    before = source_identity()
    if retained["kind"] != "QualificationPlan":
        raise ValueError("qualification requires a retained QualificationPlan")
    plan = QualificationPlan.model_validate(retained["record"])
    admitted_at = _instant(retained["created"])
    if not 1 <= len(evidence_record_ids) <= 1000 or len(set(evidence_record_ids)) != len(evidence_record_ids):
        raise ValueError("evidence IDs must be unique and bounded")
    evidence = {}
    for record_id in evidence_record_ids:
        item = store.record(record_id)
        if item["kind"] != "EvidenceRecord":
            raise ValueError("qualification inputs must be retained EvidenceRecord objects")
        record = EvidenceRecord.model_validate_json(canonical(item["record"]))
        if record.claim_id in evidence:
            raise ValueError("ambiguous evidence for a claim; select a single retained record")
        evidence[record.claim_id] = (item, record)

    witnesses = {}

    def recompute(witness, subject, dimension, calibration):
        """HIGH-2: re-derive outcome, metrics, sample and scope from the cited witness bytes."""
        if not witness.artifacts:
            return []
        if len(witness.artifacts) != 1:
            return ["evidence must cite exactly one retained cohort witness payload"]
        key = witness.artifacts[0]
        if key not in witnesses:
            witnesses[key] = _admit_witness(store, key, retained["digest"])
        payload, reasons = witnesses[key]
        if payload is None:
            return list(reasons)
        kind = "composition" if dimension == "composition" else "profile"
        if not _witness_shape(payload, kind):
            return reasons + ["retained artifact is not a recomputable cohort witness payload"]
        reasons = list(reasons)
        if payload["campaign" if kind == "composition" else "profile_id"] != subject:
            reasons.append("witness payload is bound to a different profile or campaign")
        passed, metrics, sample, supported = derive_obligation(payload, dimension)
        if witness.outcome == Outcome.PASSED and not passed:
            reasons.append("retained witness payload recomputes this obligation as failed")
        if witness.metrics != metrics or (calibration is None and witness.thresholds):
            reasons.append("evidence metrics or thresholds differ from the retained witness recomputation")
        if witness.sample_size != sample:
            reasons.append("evidence sample size differs from the retained witness recomputation")
        if not set(witness.scope) <= set(supported):
            reasons.append("evidence scope claims more than the retained witness payload supports")
        return reasons

    def inspect(
        claim,
        scope,
        identities,
        planes,
        *,
        calibration=None,
        negative=False,
        target=None,
        target_kind=None,
        capabilities=False,
        dimension="composition",
    ):
        reasons = []
        pair = evidence.get(claim)
        if pair is None:
            return ["required evidence is absent"]
        item, witness = pair
        stamp = _instant(witness.timestamp)
        if stamp < admitted_at or stamp > _instant(item["created"]):
            reasons.append("evidence was not collected after plan admission and before retention")
        if witness.outcome != Outcome.PASSED:
            reasons.append(f"evidence outcome is {witness.outcome}")
        if witness.target_kind != (target_kind or plan.target_kind) or witness.identities.get("target") != (
            target or plan.target
        ):
            reasons.append("target identity or kind differs from admission")
        if scope not in witness.scope or witness.plane not in planes:
            reasons.append("evidence scope or plane does not discharge this obligation")
        if capabilities and not set(required_capabilities(scope)) <= set(witness.scope):
            reasons.append("one or more selected executable capabilities are absent from evidence scope")
        if any(witness.identities.get(key) != value for key, value in identities.items()):
            reasons.append("source/model/configuration/dependency identity differs from admission")
        if not witness.artifacts:
            reasons.append("raw artifacts are absent")
        for artifact_id in witness.artifacts:
            try:
                store.artifact(artifact_id)
            except (ValueError, OSError):
                reasons.append("raw artifact is unavailable or corrupt")
        reasons += recompute(witness, scope, dimension, calibration)
        if calibration is not None:
            if witness.identities.get("calibration_protocol") != digest(calibration.model_dump(mode="json")):
                reasons.append("calibration protocol identity differs")
            if witness.thresholds != calibration.thresholds or not witness.sample_size:
                reasons.append("held-out calibration requires the prespecified thresholds and samples")
            if set(witness.metrics) != set(calibration.metrics):
                reasons.append("calibration metrics differ from the protocol")
            elif any(
                not isinstance(witness.metrics[k], (int, float))
                or isinstance(witness.metrics[k], bool)
                or witness.metrics[k] < 0
                or witness.metrics[k] > calibration.thresholds[k]
                for k in calibration.metrics
            ):
                reasons.append("calibration metric exceeds its prespecified threshold")
            if not set(calibration.test_groups) <= set(witness.scope):
                reasons.append("held-out workload groups are absent")
        if negative and not NEGATIVE_CONTROLS <= set(witness.scope):
            reasons.append("one or more required negative controls are absent")
        return reasons

    current = {p["profile_id"]: p for p in list_profiles()}
    adapter = adapter_source_digest()
    assessments = []
    for admission in plan.profiles:
        profile = current[admission.profile_id]
        common = []
        if plan.source_sha256 != before["sha256"]:
            common.append("source differs from the prespecified plan admission")
        if admission.profile_sha256 != digest(profile) or admission.adapter_sha256 != adapter:
            common.append("admitted profile or adapter source is stale")
        for key in (admission.native_lock_sha256, admission.configuration_sha256):
            try:
                store.artifact(key)
            except (ValueError, OSError):
                common.append("admitted dependency lock or configuration artifact is unavailable/corrupt")
        # Legacy admissions retain their historical registry model binding.
        normative_ref = admission.normative_model_ref or profile["model_ref"]
        try:
            root = project_root().resolve()
            normative_path = (root / normative_ref).resolve()
            if not normative_path.is_relative_to(root):
                raise ValueError("normative GNN reference escapes project")
            model = load_model(normative_path)
            if admission.model_sha256 != model["semantic_sha256"]:
                common.append("admitted GNN semantic model is stale")
            if admission.normative_model_ref is not None and (
                model["metadata"].get("role") != "normative"
                or model["metadata"].get("layer_id") != admission.profile_id
            ):
                common.append("admitted normative GNN role or layer differs")
        except (OSError, ValueError) as error:
            common.append("admitted normative GNN model is unavailable/invalid: " + str(error))
        empirical_hash = admission.model_sha256
        if admission.empirical_model_ref is not None:
            empirical_hash = admission.empirical_model_sha256
            try:
                root = project_root().resolve()
                empirical_path = (root / admission.empirical_model_ref).resolve()
                if not empirical_path.is_relative_to(root):
                    raise ValueError("empirical GNN reference escapes project")
                empirical = load_model(empirical_path)
                if empirical_path == (root / normative_ref).resolve():
                    common.append("normative and empirical GNN documents must remain separate")
                if empirical["semantic_sha256"] != empirical_hash:
                    common.append("admitted empirical GNN semantic model is stale")
                if (
                    empirical["metadata"].get("role") != "empirical"
                    or empirical["metadata"].get("layer_id") != admission.profile_id
                ):
                    common.append("admitted empirical GNN role or layer differs")
            except (OSError, ValueError) as error:
                common.append("admitted empirical GNN model is unavailable/invalid: " + str(error))
        protocols = {}
        for dimension, protocol_id in (
            ("reference_calibration", admission.reference_protocol),
            ("empirical_calibration", admission.calibration_protocol),
        ):
            protocol_record = store.record(protocol_id)
            if protocol_record["kind"] != "CalibrationProtocol":
                raise ValueError("admission must reference a retained CalibrationProtocol")
            protocol = CalibrationProtocol.model_validate(protocol_record["record"])
            protocols[dimension] = protocol
            if (
                _instant(protocol_record["created"]) > admitted_at
                or protocol.target != admission.target
                or protocol.target_kind != admission.target_kind
                or protocol.model_digest
                != (empirical_hash if dimension == "empirical_calibration" else admission.model_sha256)
            ):
                common.append(dimension + " was not prespecified for the admitted model and target")
        identities = {
            key: getattr(admission, key)
            for key in (
                "profile_sha256",
                "model_sha256",
                "adapter_sha256",
                "native_lock_sha256",
                "configuration_sha256",
            )
        }
        identities.update(oracle=admission.oracle, measurement=admission.measurement)
        identities["source_sha256"] = plan.source_sha256
        identities["lab_target"] = plan.target
        identities["native_clauses_sha256"] = digest(admission.native_clauses)
        identities["selected_capabilities_sha256"] = scope_identity(admission.profile_id)
        if admission.empirical_model_ref is not None:
            identities["empirical_model_sha256"] = empirical_hash
            identities["comparison_relation_sha256"] = digest(
                admission.comparison_relation.model_dump(mode="json")
            )
        planes = {
            "native_conformance": {"semantic-test", "simulator-comparison"},
            "reference_calibration": {"numerical-witness", "simulator-comparison"},
            "empirical_calibration": {"empirical-calibration"},
            "negative_controls": {"semantic-test"},
        }
        dimensions = {
            dimension: inspect(
                admission.claims[dimension],
                admission.profile_id,
                {
                    **identities,
                    "model_sha256": (
                        empirical_hash if dimension == "empirical_calibration" else admission.model_sha256
                    ),
                },
                planes[dimension],
                calibration=protocols.get(dimension),
                negative=dimension == "negative_controls",
                capabilities=dimension == "native_conformance",
                target=admission.target,
                target_kind=admission.target_kind,
                dimension=dimension,
            )
            for dimension in DIMENSIONS
        }
        assessments.append(
            {
                "profile_id": admission.profile_id,
                "target": admission.target,
                "target_kind": admission.target_kind,
                "qualified": not common and not any(dimensions.values()),
                "reasons": common,
                "obligations": dimensions,
                "required_capabilities": required_capabilities(admission.profile_id),
            }
        )
    composition_identities = {
        "source_sha256": plan.source_sha256,
        "plan_sha256": retained["digest"],
        "adapter_sha256": adapter,
        "profile_set_sha256": digest({p.profile_id: p.profile_sha256 for p in plan.profiles}),
    }
    compositions = {
        campaign: inspect(
            claim,
            campaign,
            {
                **composition_identities,
                "selected_capabilities_sha256": scope_identity(campaign),
                "execution_kind": "native-composition",
            },
            {"semantic-test", "simulator-comparison"},
            negative=True,
            capabilities=True,
        )
        for campaign, claim in plan.compositions.items()
    }
    after = source_identity()
    stable = before == after
    passed = stable and all(row["qualified"] for row in assessments) and not any(compositions.values())
    return {
        "status": "completed" if stable else "inconclusive",
        "outcome": "passed" if passed else "failed",
        "full_stack_qualified": passed,
        "plan_record_id": plan_record_id,
        "plan_sha256": retained["digest"],
        "required_profiles": 30,
        "qualified_profiles": sum(row["qualified"] for row in assessments),
        "profiles": assessments,
        "compositions": compositions,
        "target": plan.target,
        "target_kind": plan.target_kind,
        "source_stable": stable,
        "source_before": before,
        "source_after": after,
        "physical_qualified": False,
        "limitations": plan.limitations
        + [
            "Assessment checks retained assertions and integrity; it does not authenticate investigator claims.",
            "Only the exact admitted virtual/emulated scope is assessed; physical behavior remains unqualified.",
        ],
    }
