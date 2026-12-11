"""Versioned service measurement identities and GNN-bound observable contracts."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from active_computeference.store import digest
from active_computeference.trial_evidence.contracts import ProjectionMapping

GROUP_SEEDS = {
    "fit-01": 140101,
    "fit-02": 140102,
    "validation-01": 140201,
    "validation-02": 140202,
    "heldout-01": 140301,
    "heldout-02": 140302,
}


def collector_identity():
    files = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path(__file__).parent.glob("*.py"))
    }
    bootstrap = Path(__file__).parent.parent / "network_bootstrap.py"
    files["../network_bootstrap.py"] = hashlib.sha256(bootstrap.read_bytes()).hexdigest()
    return {
        "collector_id": "active_computeference.native.service_trials.v1",
        "collector_source_sha256": digest(files),
        "source_files": files,
    }


def configuration(profile):
    if profile not in ("S09", "S10"):
        raise ValueError("declared S09/S10 profile required")
    from active_computeference.paths import project_root

    admission = project_root() / "profiles/network-native-build-admission.json"
    build_admission = json.loads(admission.read_text()) if admission.is_file() else None
    return {
        "network_build_admission": build_admission,
        "workload_id": profile + "-native-service-v1",
        "trials": 128,
        "groups": dict(GROUP_SEEDS),
        "tls": "native OpenSSL TLS1.3; EC P256 SHA256 test PKI; invalid credential classes balanced",
        "service": "bounded exact integer idempotent counter; local HTTP1.1 and gRPC C-core Struct",
        "native_tools": {"grpcio": "1.84.0", "schemathesis": "4.32.0", "k6": "1.8.2"},
        "selection": "S09 invalid credentials only; S10 controlled expected-error/success request mixture",
        "scope": "workload-conditioned virtual profile; no production error-rate or physical claims",
    }


def observation_mapping(profile):
    if profile == "S09":
        fields = {
            "event_kind": "tls.credential-verification",
            "source": "OpenSSL",
            "field": "verify_code",
            "value_kind": "sint",
            "width_bits": 32,
            "units": "X509 verify code",
            "positive_values": [0],
            "negative_values": [10, 18, 19, 20, 21, 62],
            "native_clause": "TLS1.3 RFC8446 section4.4.2 peer certificate validation; X509 verification codes preserve native rejection class",
        }
    elif profile == "S10":
        fields = {
            "event_kind": "http.response-observation",
            "source": "HTTP-client",
            "field": "http_status",
            "value_kind": "uint",
            "width_bits": 16,
            "units": "HTTP status code",
            "positive_values": [400, 404, 409, 422, 429, 503],
            "negative_values": [200, 201, 204],
            "native_clause": "RFC9110 status classes and declared OpenAPI idempotency contract; expected error responses retain their workload context",
        }
    else:
        raise ValueError("declared S09/S10 observable required")
    return ProjectionMapping.model_validate(
        {
            "mapping_id": profile + "-native-service-v1",
            "profile_id": profile,
            "query_description": "Controlled native response class under the explicitly selected workload",
            "destination": profile + "-rate-observer",
            "semantics": "integer_classes_v1",
            **fields,
            "assumptions": [
                "Native rejection/error rate is descriptive, not a conformance verdict or production incidence estimate",
                "TLS/socket/policy, schema, gRPC, cancellation and history obligations are checked separately",
                "Unclassified native failures remain missing; no substitute posterior or reference",
            ],
        }
    ).model_dump()


def validate_trial_plan(profile, group, trial_plan):
    from active_computeference.notation import load_model
    from active_computeference.paths import project_root
    from active_computeference.store import now
    from active_computeference.trial_evidence.contracts import TrialPlan, instant, mapping_identity

    plan = TrialPlan.model_validate(trial_plan)
    model_name = {"S09": "S09_invalid_credential_accept", "S10": "S10_api_error"}[profile]
    model = load_model(project_root() / "models/queries" / (model_name + ".gnn.md"))
    identity = collector_identity()
    exact = {
        "mapping_sha256": mapping_identity(observation_mapping(profile)),
        "collector_id": identity["collector_id"],
        "collector_source_sha256": identity["collector_source_sha256"],
        "workload_id": configuration(profile)["workload_id"],
        "workload_configuration_sha256": digest(configuration(profile)),
        "target_id": "lima:active-computeference",
        "target_kind": "virtual",
        "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        "model_semantic_sha256": model["semantic_sha256"],
    }
    if any(getattr(plan, key) != value for key, value in exact.items()):
        raise ValueError("predeclared service model/mapping/collector/target identity differs")
    if group not in plan.fit_groups + plan.validation_groups + plan.test_groups or instant(
        plan.admitted_at
    ) > instant(now()):
        raise ValueError("native service group outside admitted plan or admission is in the future")
    return plan.model_dump()
