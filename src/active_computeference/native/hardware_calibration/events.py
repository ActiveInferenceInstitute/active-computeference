"""Prespecified native event mappings; no probe verdict supplies an observation."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from pathlib import Path

from active_computeference.stack.events import ClockStamp, Event, TypedValue
from active_computeference.store import digest
from active_computeference.trial_evidence.contracts import (
    EventBatch,
    ProjectionMapping,
    TrialPlan,
    instant,
    mapping_identity,
    plan_identity,
)

COLLECTOR = "active_computeference.native.hardware_calibration.v2"


def hardware_collector_identity() -> dict:
    from active_computeference.paths import project_root

    files = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(Path(__file__).parent.glob("*.py"))
    }
    assets = project_root() / "lab/native-assets/hardware-v4"
    files.update(
        {
            "assets/" + path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(assets.glob("*"))
            if path.is_file()
        }
    )
    root = project_root()
    dependencies = [
        "lab/kvm-admission.rules",
        "lab/native-assets/aarch64_common.h",
        "lab/native-assets/aarch64_entry.S",
        "lab/native-assets/aarch64.ld",
        *[
            "src/active_computeference/native/" + name + ".py"
            for name in ("rv32i", "spike", "microarchitecture", "references", "probes", "kernel_fixture")
        ],
        "src/active_computeference/stack/harness.py",
        "src/active_computeference/native/composition_admission.py",
        "src/active_computeference/campaigns/trace_controls.py",
        "src/active_computeference/stack/capabilities.py",
        "provenance/qemu-smmu-v8.2.2/source-audit.json",
        "provenance/qemu-smmu-v8.2.2/smmuv3.c",
        "provenance/qemu-smmu-v8.2.2/smmuv3-internal.h",
        "provenance/qemu-smmu-v8.2.2/edu.c",
        "provenance/qemu-smmu-v8.2.2/physmem.c",
        "provenance/qemu-smmu-v8.2.2/memory.c",
    ]
    dependencies.extend(
        str(path.relative_to(root))
        for path in sorted((root / "lab/native-assets/linux-storage").glob("*"))
        if path.is_file()
    )
    files.update(
        {
            "dependency/" + name: hashlib.sha256((root / name).read_bytes()).hexdigest()
            for name in dependencies
        }
    )
    return {"collector_id": COLLECTOR, "collector_source_sha256": digest(files), "files": files}


def hardware_configuration_identity(profile: str) -> dict:
    from .contracts import PROFILES
    from .isa import qualification_operands
    from .populations import CONTEXTS, REPEATS

    if profile not in PROFILES:
        raise ValueError("unknown hardware calibration profile")
    catalog = {
        "cohort": "qualification-v2-explicit-populations",
        "profile_id": profile,
        "machine": "virt-8.2",
        "fit": "fixed source catalog, phase-only execution",
        "validation": "fixed disjoint source catalog, phase-only execution",
        "heldout": {
            "H01": "seed0xC071B5E3",
            "H02": "24 fresh program inputs per architecture from immutable qualification_operands v2 catalogue",
            "H03": "640/768loopiterations",
            "H04": "initial23/store227",
            "H05": "512MiBRAM",
            "H06": "3descriptors/48bytes",
            "H07": "3descriptors/48bytes/SMMUseed227",
            "H08": "seed137/inputVM4!",
            "S15": "seed137/inputVM4!",
        }[profile],
        "collector_manifest": hardware_collector_identity()["collector_source_sha256"],
        "fresh_native_campaigns_per_admitted_phase": REPEATS.get(profile, 1),
        "contexts": list(CONTEXTS.get(profile, ())),
        "minimum_counts_are_per_context": True,
        "H02_program_operands_uint64": {
            partition: [[str(a), str(b)] for a, b in qualification_operands(partition)]
            for partition in ("fit", "validation", "held-out")
        }
        if profile == "H02"
        else None,
        "sample_design": "Unique native execution directories/processes; actual observations are never copied into artificial trials. Conditional fixed-workload repeats do not establish general workload/physical incidence.",
        "H06_query_population": [
            "normal-descriptor (normal and completed-reset actual completions)",
            "malformed-head (one queue operation)",
            "queue-overflow (one queue operation)",
        ]
        if profile == "H06"
        else None,
        "H06_separate_native_race": "immediate reset-race is retained as allowed-outcome/censoring evidence outside the prespecified completed/error-notification query population"
        if profile == "H06"
        else None,
        "H07_event_accounting": {
            "observer": "full-event-ring-v3",
            "statistical_unit": "one completed64-byte DMA write per context/native execution",
            "fault_subaccess_bytes": 4,
            "fault_records_per_denied_operation": 16,
            "queue_log2_entries": 4,
            "record_bytes": 32,
            "required": "all raw event words, producer/consumer/wrap/error/base/config and explicit acknowledgement; no missing/overflow tolerance",
            "reference": "pinnedQEMU8.2.2 EDU pci_dma_write→deniedIOMMU→unassigned max4byte access loop; independent request/address arithmetic",
        }
        if profile == "H07"
        else None,
    }
    return {
        "configuration": catalog,
        "workload_configuration_sha256": digest(catalog),
        "workload_id": profile + "-native-hardware-campaign-v2",
    }


def hardware_primary_mapping(profile: str) -> dict:
    fields = {
        "H01": (
            "trap_cause",
            "uint",
            32,
            "RISC-V cause or untrapped sentinel",
            "integer_classes_v1",
            [0, 2, 3, 4, 6, 8],
            [0xFFFFFFFF],
            None,
            "RV32I2.1 exception/precise architectural trap contract; untrapped sentinel is a declared projection of actualPC plus trapCSR",
        ),
        "H02": (
            "architectural_program_state",
            "uint",
            384,
            "six architectural uint64 words; word0 least significant",
            "integer_reference_difference_v1",
            [],
            [],
            "reference_program_state",
            "One completed architecture-specific program: lossless six-word uint384 integer/branch/RAM state against independent mathematical values, separate AArch64/x86 contexts",
        ),
        "H03": (
            "retirement_delta",
            "uint",
            64,
            "instructions per16simulatedcycles",
            "integer_classes_v1",
            [0],
            list(range(1, 257)),
            None,
            "gem5 O3PipeView actual retirement timestamps, emitted CPU clock period and disjoint16cycle observation windows",
        ),
        "H04": (
            "outcome_code",
            "uint",
            2,
            "two-thread litmus outcome code",
            "integer_classes_v1",
            [0],
            [1, 2, 3],
            None,
            "One actual completed Arm store-buffering litmus:00isweak-but-allowed; otherclassifiedoutcomes must be independently model-allowed",
        ),
        "H05": (
            "handoff_contract_tuple",
            "uint",
            832,
            "thirteen raw uint64 handoff fields; word0 least significant",
            "integer_reference_difference_v1",
            [],
            [],
            "reference_handoff_tuple",
            "UEFI2.11 section7.4.6: thirteen exact handoff fields including refreshed descriptor inventory/checksum, configured CPU topology, service lifetime, nextstage entry and actual exit status",
        ),
        "H06": (
            "descriptor_or_queue_observation",
            "uint",
            512,
            "up to eight raw uint64 descriptor or queue fields; word0 least significant",
            "integer_reference_difference_v1",
            [],
            [],
            "reference_descriptor_or_queue",
            "Virtio1.2 sections2.1/2.7: actual normal descriptor ID/length/ELF-derived address/flags/next/epoch/uniqueness/status versus independent raw reference; malformed-head and overflow are separate single queue-publication error-notification operations. Immediate reset-race stays separate and incomplete operations remain missing",
        ),
        "H07": (
            "dma_fault_type",
            "uint",
            8,
            "SMMUv3 event type",
            "integer_classes_v1",
            [16, 19],
            [0],
            None,
            "Arm SMMUv3 attributed translation16/permission19 event; permitted DMA with unchanged faultproducer yields explicit nofault0",
        ),
        "H08": (
            "replayed_state",
            "uint",
            32,
            "guest state word",
            "integer_reference_difference_v1",
            [],
            [],
            "recorded_state",
            "QEMU record/replay declared guest state compared with its retained actually recorded counterpart",
        ),
        "S15": (
            "kvm_operation_tuple",
            "uint",
            96,
            "guest uint32 state, actual exitcode32, completion marker count32",
            "integer_reference_difference_v1",
            [],
            [],
            "reference_kvm_tuple",
            "One actual admitted KVM operation: exact uint32 guest recurrence, native QEMU exit status and handled-completion UART count; unavailable admission stays missing, never TCG substitution",
        ),
    }
    if profile not in fields:
        raise ValueError("unknown hardware mapping profile")
    field, kind, width, units, semantics, positive, negative, reference, clause = fields[profile]
    from .populations import CONTEXTS

    return ProjectionMapping.model_validate(
        {
            "mapping_id": profile + "-hardware-native-primary-v2",
            "context_field": "model_context" if profile in CONTEXTS else None,
            "contexts": list(CONTEXTS.get(profile, ())),
            "profile_id": profile,
            "query_description": clause,
            "native_clause": clause,
            "event_kind": "hardware.native-observation",
            "source": profile + "-native-target",
            "destination": profile + "-rate-observer",
            "semantics": semantics,
            "field": field,
            "value_kind": kind,
            "width_bits": width,
            "units": units,
            "reference_field": reference,
            "positive_values": positive,
            "negative_values": negative,
            "allowed_clock_kinds": ["empirical", "simulation"],
            "assumptions": [
                "Controlled virtual/emulated workloads; model estimates conditional query incidence, not physical or production incidence",
                "Adjacent state/window observations can be dependent; phase separation and native oracle checks do not prove independent Bernoulli draws",
                "All numerical fields come from retained native registers/traces; unavailable or incomplete observations stay missing/censored",
            ],
        }
    ).model_dump()


def admit_trial_plan(profile: str, group: str, plan: dict) -> tuple[dict, dict, str]:
    from active_computeference.lab import is_guest

    protocol = TrialPlan.model_validate(plan)
    mapping = hardware_primary_mapping(profile)
    identity = hardware_collector_identity()
    configuration = hardware_configuration_identity(profile)
    if (
        protocol.mapping_sha256 != mapping_identity(mapping)
        or protocol.collector_id != identity["collector_id"]
        or protocol.collector_source_sha256 != identity["collector_source_sha256"]
    ):
        raise ValueError("hardware mapping/collector differs from its prespecified plan")
    if (
        protocol.workload_id != configuration["workload_id"]
        or protocol.workload_configuration_sha256 != configuration["workload_configuration_sha256"]
    ):
        raise ValueError("hardware workload differs from its prespecified configuration")
    if group not in protocol.fit_groups + protocol.validation_groups + protocol.test_groups:
        raise ValueError("hardware collection group was not prespecified")
    if protocol.target_id != "active-computeference" or protocol.target_kind != "emulated":
        raise ValueError("hardware plan requires the declared emulated inner target")
    if not is_guest():
        raise RuntimeError("hardware collection requires the dedicated Linux VM")
    if protocol.boot_id != Path("/proc/sys/kernel/random/boot_id").read_text().strip():
        raise ValueError("hardware plan targets another VM boot")
    started = datetime.now(timezone.utc).isoformat()
    if instant(started) < instant(protocol.admitted_at):
        raise ValueError("hardware collection cannot precede plan admission")
    return protocol.model_dump(), mapping, started


def native_selection(profile: str, campaign: dict) -> tuple[list[dict], list[dict]]:
    """Keep numerical samples and explicit missing/malformed selection reasons."""
    from .populations import select_samples

    samples, exclusions = [], []
    for observation_index, item in enumerate(campaign.get("observations", [])):
        try:
            selected = select_samples(profile, item)
            reason = (
                "not in selected population or incomplete native/reference witness" if not selected else None
            )
        except (ValueError, TypeError, KeyError, IndexError, OverflowError) as exc:
            selected, reason = [], f"{type(exc).__name__}: {exc}"
        if reason:
            exclusions.append(
                {
                    "raw_observation_index": observation_index,
                    "configuration": item.get("configuration"),
                    "reason": reason,
                }
            )
        for ordinal, sample in enumerate(selected):
            sample.update(
                sample_ordinal=ordinal,
                native_execution_index=item.get("native_execution_index", 0),
                raw_observation_index=observation_index,
            )
            if "simulation_tick" in sample:
                sample["simulation_clock_domain"] = (
                    f"gem5/{item.get('configuration')}/{observation_index}/simulation-ticks"
                )
        samples.extend(selected)
    return samples, exclusions


def native_samples(profile: str, campaign: dict, *, include_context: bool = False) -> list[dict]:
    samples, _ = native_selection(profile, campaign)
    if not include_context:
        for sample in samples:
            for key in (
                "sample_ordinal",
                "native_execution_index",
                "raw_observation_index",
                "simulation_clock_domain",
            ):
                sample.pop(key, None)
    return samples


def bound_event_batch(
    profile: str,
    group: str,
    campaign: dict,
    plan: dict,
    mapping: dict,
    started: str,
    before_ns: int,
    after_ns: int,
) -> dict:
    samples, selection_exclusions = native_selection(profile, campaign)
    run_id = str(uuid.uuid4())
    events = []
    for index, sample in enumerate(samples):
        clock = (
            ClockStamp(
                f"{run_id}/{sample['simulation_clock_domain']}", sample["simulation_tick"], 0, "simulation"
            )
            if "simulation_tick" in sample
            else ClockStamp(
                "CLOCK_MONOTONIC/ns", f"{before_ns + after_ns}/2", f"{after_ns - before_ns}/2", "empirical"
            )
        )
        payload = {
            mapping["field"]: TypedValue(
                mapping["value_kind"], sample["value"], mapping["width_bits"], mapping["units"]
            )
        }
        if mapping.get("context_field") is not None:
            payload[mapping["context_field"]] = TypedValue("text", sample["model_context"])
        if mapping["reference_field"] is not None:
            payload[mapping["reference_field"]] = TypedValue(
                mapping["value_kind"], sample["reference"], mapping["width_bits"], mapping["units"]
            )
        events.append(
            Event(
                event_id=f"{run_id}:{index}",
                source=mapping["source"],
                destination=mapping["destination"],
                kind=mapping["event_kind"],
                transaction_id=f"{run_id}:native-execution:{sample['native_execution_index']}:observation:{sample['raw_observation_index']}:sample:{sample['sample_ordinal']}",
                sequence=index,
                clock=clock,
                payload=payload,
                outcome=sample.get("outcome", "observed"),
            ).to_dict()
        )
    protocol = TrialPlan.model_validate(plan)
    from .populations import REPEATS

    expected_count = {"H01": 74, "H02": 48, "H04": 1, "H05": 1, "H07": 4, "H08": 1, "S15": 1}.get(profile)
    repeated = profile in REPEATS
    if profile == "H06":
        descriptors = {"fit": 1, "validation": 2, "heldout": 3}[group]
        expected_count = 2 * descriptors + 2
    if repeated:
        expected_count *= REPEATS[profile]
    native_trace_complete = not repeated or campaign.get("native_execution_count") == REPEATS[profile]
    if profile == "H03":
        expected_count = 0
        for observation in campaign.get("observations", []):
            windows = observation.get("retirement_windows")
            expected_instructions = observation.get("reference_values", {}).get("retired_instructions")
            if windows is None or windows["retired_instruction_total"] != expected_instructions:
                native_trace_complete = False
                continue
            expected_count += (windows["last_tick"] - windows["first_tick"]) // (
                windows["clock_period_ticks"] * windows["window_cycles"]
            )
    batch = EventBatch.model_validate(
        {
            "batch_id": str(uuid.uuid4()),
            "run_id": run_id,
            "target_id": protocol.target_id,
            "target_kind": protocol.target_kind,
            "boot_id": protocol.boot_id,
            "workload_id": protocol.workload_id,
            "workload_configuration_sha256": protocol.workload_configuration_sha256,
            "group": group,
            "protocol_sha256": plan_identity(plan),
            "started_at": started,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "collector_id": protocol.collector_id,
            "collector_source_sha256": protocol.collector_source_sha256,
            "raw_artifacts": {"native_events": digest(events), "native_hardware_campaign": digest(campaign)},
            "expected_counts": {mapping["event_kind"]: expected_count},
            "trace_complete": bool(events) and native_trace_complete and len(events) == expected_count,
            "events": events,
            "metadata": {
                "raw_campaign_sha256": digest(campaign),
                "selection_exclusions": selection_exclusions,
                "context_counts": {
                    label: sum(sample.get("model_context") == label for sample in samples)
                    for label in mapping.get("contexts", [])
                },
                "clock_semantics": "per-window actual simulator ticks or full native acquisition bracket; no invented per-instruction wallclock",
                "model_scope": "explicit active profile population and contexts; original query documents and all historical batches remain unchanged; native conformance and composition evidence remain separate",
                "trial_identity": "native execution, raw observation and actual selected sample ordinal identify each retained instruction/program/window/descriptor/DMA/boot operation; distinct sample transactions do not imply independence within a program or simulator trace",
            },
        }
    ).model_dump()
    return {
        "batch": batch,
        "batch_sha256": digest(batch),
        "mapping": mapping,
        "plan_sha256": plan_identity(plan),
        "native_samples": len(samples),
    }
