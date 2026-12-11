"""Pure thirty-profile calibration metadata and GNN-bound protocol construction."""

from __future__ import annotations

import json

from ..notation import load_model
from ..paths import project_root
from ..stack.profiles import list_profiles
from ..store import digest
from ..trial_evidence.contracts import TrialPlan, mapping_identity
from .query_models import empirical_model_ref, load_empirical_model

HARDWARE = {f"H{x:02}" for x in range(1, 9)} | {"S15"}
OS_RUNTIME = {f"H{x:02}" for x in range(9, 15)} | {"S01", "S02", "S03"}


def profile_metadata(profile: str) -> dict:
    selected = {p["profile_id"]: p for p in list_profiles()}
    if profile not in selected:
        raise ValueError("one of all30 selected profiles required")
    root = project_root()
    empirical_ref = empirical_model_ref(profile, root=root)
    normative_ref = "models/layers/" + profile + ".gnn.md"
    normative, empirical = load_model(root / normative_ref), load_empirical_model(profile, root=root)
    if (
        normative["metadata"].get("role") != "normative"
        or empirical["metadata"].get("role") != "empirical"
        or any(m["metadata"].get("layer_id") != profile for m in (normative, empirical))
    ):
        raise ValueError("distinct native GNN normative/empirical roles and selected layer required")
    if profile in HARDWARE:
        from ..native.hardware_calibration.events import (
            hardware_collector_identity,
            hardware_configuration_identity,
            hardware_primary_mapping,
        )

        collector = hardware_collector_identity()
        config = hardware_configuration_identity(profile)
        mapping = hardware_primary_mapping(profile)
        target, kind = "active-computeference", "emulated"
        groups = {"fit": ["fit"], "validation": ["validation"], "test": ["heldout"]}
    elif profile in OS_RUNTIME:
        from ..native.os_runtime.calibration import (
            calibration_configuration,
            calibration_identity,
            calibration_mapping,
        )

        collector = calibration_identity(profile)
        config = calibration_configuration(profile)
        config["workload_id"] = collector["workload_id"]
        mapping = calibration_mapping(profile)
        target, kind = "lima:active-computeference", collector["target_kind"]
        groups = {"fit": ["fit"], "validation": ["validation"], "test": ["heldout"]}
    elif profile in ("S09", "S10"):
        from ..native.service_trials.contracts import collector_identity, configuration, observation_mapping

        collector, body, mapping = collector_identity(), configuration(profile), observation_mapping(profile)
        config = {
            "configuration": body,
            "workload_id": body["workload_id"],
            "workload_configuration_sha256": digest(body),
        }
        target, kind = "lima:active-computeference", "virtual"
        groups = {phase: [phase + "-01", phase + "-02"] for phase in ("fit", "validation")}
        groups["test"] = ["heldout-01", "heldout-02"]
    else:
        from ..native.network_trials.contracts import collector_identity, configuration, observation_mapping

        collector, body, mapping = collector_identity(), configuration(profile), observation_mapping(profile)
        config = {
            "configuration": body,
            "workload_id": body["workload_id"],
            "workload_configuration_sha256": digest(body),
        }
        target, kind = "lima:active-computeference", "virtual"
        groups = {
            phase: ["qual-" + phase + "-01", "qual-" + phase + "-02"] for phase in ("fit", "validation")
        }
        groups["test"] = ["qual-heldout-01", "qual-heldout-02"]
        if profile == "S06":
            from ..native.network_trials.contracts import (
                S06_TOPOLOGY_CONNECTIONS,
                S06_TOPOLOGY_PARTITIONS,
                S06_V1_PRECISION_CONNECTIONS,
                S06_V1_PRECISION_KEY,
                S06_V1_PRECISION_PARTITIONS,
                S06_V1_PRECISION_SEEDS,
                S06_V2_PROFILE_KEY,
                S06_V2_TOPOLOGY_PARTITIONS,
                S06_V2_TOPOLOGY_SEEDS,
            )

            protocols = json.loads((root / "profiles/qualification_protocols.json").read_text())
            historical = protocols["s06_topology_recalibration"]
            v1_groups = {phase: list(names) for phase, names in S06_TOPOLOGY_PARTITIONS.items()}
            if (
                historical["schema_version"] != "active-computeference.s06-topology-design.v1"
                or historical["partitions"] != v1_groups
                or historical["connections_per_topology"] != S06_TOPOLOGY_CONNECTIONS
                or any(len(names) != historical["topologies_per_partition"] for names in v1_groups.values())
            ):
                raise ValueError("S06 topology calibration contract differs from the frozen collector design")
            precision = protocols[S06_V1_PRECISION_KEY]
            groups = {phase: list(names) for phase, names in S06_V1_PRECISION_PARTITIONS.items()}
            if (
                precision["schema_version"] != "active-computeference.s06-topology-precision-design.v1"
                or precision["partitions"] != groups
                or precision["seeds"] != S06_V1_PRECISION_SEEDS
                or precision["connections_per_topology"] != S06_V1_PRECISION_CONNECTIONS
                or any(len(names) != precision["topologies_per_partition"] for names in groups.values())
            ):
                raise ValueError("S06 precision calibration contract differs from the frozen collector design")
            # The scalar v1 schedule remains distinct from the dedicated hierarchical v2 driver.
            preregistered = protocols[S06_V2_PROFILE_KEY]
            v2_groups = {phase: list(names) for phase, names in S06_V2_TOPOLOGY_PARTITIONS.items()}
            native = {"fit": v2_groups["fit"], "validation": v2_groups["validation"], "heldout": v2_groups["test"]}
            allocation = preregistered["allocation"]
            if (
                preregistered["schema_version"] != "active-computeference.s06-hierarchical-protocol.v2"
                or preregistered["partitions"] != native
                or preregistered["seeds"] != S06_V2_TOPOLOGY_SEEDS
                or allocation["connections_per_topology"] != S06_TOPOLOGY_CONNECTIONS
                or any(len(names) != allocation["topologies_per_partition"] for names in v2_groups.values())
            ):
                raise ValueError("S06 hierarchical v2 protocol differs from the preregistered collector schedule")
    return {
        "profile_id": profile,
        "profile": selected[profile],
        "normative_model_ref": normative_ref,
        "normative_semantic_sha256": normative["semantic_sha256"],
        "empirical_model_ref": empirical_ref,
        "empirical_semantic_sha256": empirical["semantic_sha256"],
        "collector": collector,
        "configuration": config,
        "mapping": mapping,
        "target_id": target,
        "target_kind": kind,
        "groups": groups,
    }


def trial_plan(metadata: dict, *, cohort_id: str, boot_id: str, admitted_at: str) -> dict:
    design = json.loads((project_root() / "profiles/qualification_protocols.json").read_text())
    profile = metadata["profile_id"]
    from .s06_v2_assessment import refuse_v1_metric_scoring

    refuse_v1_metric_scoring(metadata["groups"], context="trial plan")
    minimum = design.get("prospective_minimum_observed_per_group", {}).get(
        profile, design["minimum_observed_per_group"][profile]
    )
    if profile == "S06":
        from ..native.network_trials.contracts import S06_V1_PRECISION_KEY, S06_V1_PRECISION_PARTITIONS

        groups = {phase: tuple(names) for phase, names in metadata["groups"].items()}
        if groups == S06_V1_PRECISION_PARTITIONS:
            minimum = design[S06_V1_PRECISION_KEY]["connections_per_topology"]
    protocol = {
        "plan_id": cohort_id + "/" + profile,
        "admitted_at": admitted_at,
        "model_semantic_sha256": metadata["empirical_semantic_sha256"],
        "mapping_sha256": mapping_identity(metadata["mapping"]),
        "target_id": metadata["target_id"],
        "target_kind": metadata["target_kind"],
        "boot_id": boot_id,
        "workload_id": metadata["configuration"]["workload_id"],
        "workload_configuration_sha256": metadata["configuration"]["workload_configuration_sha256"],
        "collector_id": metadata["collector"]["collector_id"],
        "collector_source_sha256": metadata["collector"]["collector_source_sha256"],
        "fit_groups": metadata["groups"]["fit"],
        "validation_groups": metadata["groups"]["validation"],
        "test_groups": metadata["groups"]["test"],
        "minimum_observed_per_group": minimum,
        "maximum_excluded_fraction": 0.0,
        "predictive_interval_mass": 0.95,
        "thresholds": design["metrics"],
        "measurement_role": metadata["collector"]["collector_id"] + "/" + profile,
        "oracle_role": profile + "/independent-native-and-mathematical-reference",
        "independence_assumptions": metadata["mapping"]["assumptions"]
        + [
            "Groups have distinct prespecified workloads; repeated processes within a fixed topology/clock/target remain dependent.",
            "This query is fitted separately per profile; no product of dependent layer posteriors is used.",
            "For contextual GNN queries each parameter-axis context is fitted and evaluated separately; the unchanged minimum and each error threshold apply to every context, with no pooled-rate acceptance.",
            design["uncertainty"],
        ],
        "observation_overhead": "Native traces and collector observation are included; timing thresholds remain workload/observer-conditioned. Separate instrumented development coverage never supplies this scientific cohort.",
        "drift": {**design["drift"], "minimum_observed_per_group": minimum, "maximum_excluded_fraction": 0.0},
    }
    if profile == "S06":
        protocol["independence_assumptions"].append(
            "Each scored group rebuilds one namespace pair and veth. Connections within that group share "
            "one topology. All topology-level replicates share the same VM and boot."
        )
    return TrialPlan.model_validate(protocol).model_dump()
