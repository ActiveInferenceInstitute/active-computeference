"""Native boot/DMA witnesses with selected obligations and explicit gaps."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from .composition_protocol import composition_dependencies, composition_protocol
from .composition_trace import composition_controls


def collect_composition(
    campaign: str,
    directory: Path,
    run: Callable,
    group: str,
    repetition: int = 0,
    *,
    qualification: bool = False,
) -> dict:
    from active_computeference.lab import is_guest

    if (
        campaign not in {"boot", "dma"}
        or group not in {"fit", "validation", "heldout"}
        or type(repetition) is not int
        or not 0 <= repetition < 16
    ):
        raise ValueError("fixed native hardware composition/group/repetition required")
    if not is_guest():
        raise RuntimeError("native hardware compositions require the dedicated guest")
    phase = "held-out" if group == "heldout" else group
    if campaign == "boot":
        from .linux_boot import collect_linux_boot
        from .virtual import firmware_handoff

        minimal = directory / "firmware"
        minimal.mkdir()
        linux = directory / "linux"
        linux.mkdir()
        firmware = firmware_handoff(minimal, run, qualification=qualification, phase=phase)
        operating_system = collect_linux_boot(linux, run, qualification=qualification, phase=phase)
        return {
            "campaign_id": "boot-native-hardware-v1",
            "group": group,
            "repetition": repetition,
            "native_observations": {"firmware": firmware, "linux": operating_system},
            "obligation_witnesses": {
                "boot:firmware-topology": ["firmware.MADT.enabled_cpus", "Linux.cpu_online"],
                "boot:memory-ownership": [
                    "firmware.rawEFI.descriptors",
                    "ExitBootServices.MapKey",
                    "Linux.EFI.map/sysfs/iomem",
                ],
                "boot:os-handoff": ["EDK2→LinuxEFI stub→Linuxkernel→PID1", "Linux.EFI.sysfs"],
            },
            "acceptance_predicates": [
                "exactconfiguredSMPequalsMADTandkernelonlineCPUcount",
                "descriptoralignment/ranges/ownershipretainexactuint64values",
                "invalidMapKeyrejected; freshMapKeyExitBootServicessucceeds",
                "actualLinuxEFIbootreachesPID1andpowersoffnormally",
            ],
            "assumptions": [
                "virtualEDK2/Arm64LinuximageanddeclaredQEMUvirtmachineonly",
                "minimal-loaderconformanceandactualLinuxbootareseparateindependentwitnesses; noinventedsharedtracebetweenthem",
            ],
            "qualification": "not-assigned-by-composition-collector",
        }
    from .dma_composition import collect_dma_composed

    composed = collect_dma_composed(directory, run, group=group, qualification=qualification)
    return {
        "campaign_id": "dma-native-hardware-v1",
        "group": group,
        "repetition": repetition,
        "native_observations": {"composed_machine": composed},
        "obligation_witnesses": {
            "dma:cpu-memory-ordering": [
                "descriptorstores→DSB→availindex→DSB→notify→usedring→GICIRQ",
                "SMMUPTEstores→DSB→TLBI/SYNC→deviceDMA",
            ],
            "dma:faults": [
                "SMMUreadonlyevent19",
                "SMMUrevokedevent16",
            ],
            "dma:privilege": ["EL1→EL0usercompute→SVCsyndrome/sourceEL→EL1"],
            "dma:interrupts": ["actualGICv3IRQ79handler", "usedindexatIRQ", "IRQsourceEL0"],
            "dma:abi-transfer": [
                "exactuint32/uint64SVCargument0/argument1",
                "EL0checksum17000000",
                "AAPCS64registerpreservation",
            ],
            "dma:concurrent-dma": [
                "CPUloopiterationswhileEDUDMA.RUNis1",
                "DMArecurrencechecksum",
                "IOMMUmap/revoke/recoverepochs",
            ],
        },
        "acceptance_predicates": [
            "allnativefieldsagreewithindependentexactreferences",
            "SVCclass21/immCAFE/fromEL0andABIargumentsmatch",
            "GICIRQobservescompletedusedindexbeforeownershipreclamation",
            "permittedDMAmatch64bytes; readonly/revokedwriteschange0bytesandattributedfaultaddress/SIDmatch; remaprecovers",
            "CPUhaspositiveprogressduringpendingDMA; do notinferoverlapfromwallclockcloseness",
        ],
        "assumptions": [
            "One actual QEMU machine and UART trace carries observed EL0 ABI state into the subsequent nonidentity IOMMU/DMA phases",
            "innerTCGvirtualdevicesonly; physicalDMAisoutsidecoverage",
        ],
        "qualification": "not-assigned-by-composition-collector",
    }


def assess_composition(campaign: str, raw: dict) -> dict:
    """Pure numerical obligation predicates; no registry existence shortcut."""
    if campaign not in {"dma", "boot"}:
        raise ValueError("unknown fixed hardware composition")
    witnesses = raw.get("native_observations", {})
    failures = []
    if campaign == "dma":
        from .assessment import _native
        from .dma_composition import dma_reference
        from .irq_handshake import audit_el0_irq_handshake
        from .populations import records
        from .smmu_events import audit_event_transcript

        machine = witnesses.get("composed_machine", {})
        try:
            actual = machine["actual_observables"]
            words = {key: int(value) for key, value in actual["words_uint64"].items()}
            reference = dma_reference(machine["seed"])
            text = machine["target"]["stdout"]
            audit_el0_irq_handshake(text, machine["descriptor_count"])
            audit_event_transcript(text, records(text, "AC_DMA_ATTEMPT_RECORD", 12))
            expected = {
                "AC_SVC_SYNDROME": 0x5600CAFE,
                "AC_SVC_SOURCE_MODE": 0,
                "AC_IRQ_SOURCE_MODE": 0,
                "AC_ABI_ARGUMENT0": 0x13579BDF,
                "AC_ABI_ARGUMENT1": 0xFEDCBA9876543210,
                "AC_EL0_CHECKSUM": 17000000,
                "AC_ABI_BRIDGE_STATE": 17000000,
                "AC_DMA_PATTERN_SEED": int(reference["pattern_seed"]),
                "AC_USED_INDEX": machine["descriptor_count"],
                "AC_USED_BYTES": machine["descriptor_count"] * machine["buffer_bytes"],
                "AC_GUARD_CORRUPTIONS": 0,
                "AC_STATUS_AFTER_RESET": 0,
                "AC_CPU_CURRENT_EL": 4,
                "AC_IRQ_ID": 79,
                "AC_PERMISSION_FAULT_TYPE": 19,
                "AC_PERMISSION_FAULT_SID": 8,
                "AC_PERMISSION_FAULT_IOVA": 0x010000C0,
                "AC_FAULT_TYPE": 16,
                "AC_FAULT_SID": 8,
                "AC_FAULT_IOVA": 0x01000100,
                "AC_SMMU_GERROR": 0,
            }
            failures.extend(name for name, value in expected.items() if words.get(name) != value)
            failures.extend(
                field
                for field in ("AC_DMA_INPUT_BYTES", "AC_DMA_OUTPUT_BYTES", "AC_DMA_RECOVERED_BYTES")
                if actual["dma_bytes"].get(field) != reference["input_bytes"]
            )
            failures.extend(
                field
                for field in ("AC_DMA_PERMISSION_BYTES", "AC_DMA_REVOKED_BYTES")
                if actual["dma_bytes"].get(field) != reference["denied_bytes"]
            )
            if len(actual["cpu_pending_iterations"]) != 5 or any(
                int(value) <= 0 for value in actual["cpu_pending_iterations"]
            ):
                failures.append("positive actual CPU progress during every pending DMA")
            if not 0 < words.get("AC_USED_AT_IRQ", 0) <= machine["descriptor_count"]:
                failures.append("used descriptor visibility before actual IRQ")
            if not _native(machine):
                failures.append("complete actual source-bound native process receipt")
        except (KeyError, ValueError, TypeError) as exc:
            failures.append("missing or malformed composed native state: " + str(exc))
    else:
        from .assessment import assess_native
        from .linux_boot import linux_boot_observations, ownership_reference

        firmware = witnesses.get("firmware", {})
        checked = assess_native("H05", firmware)
        failures.extend(
            row["capability"] for row in checked["selected_capabilities"] if row["outcome"] != "passed"
        )
        operating_system = witnesses.get("linux", [])
        if not operating_system:
            failures.append("actual EDK2-to-Linux boot absent")
        for item in operating_system:
            try:
                actual = linux_boot_observations(item["target"]["stdout"])
                ownership = ownership_reference(actual, item["ram_mib"])
                if (
                    not actual["efi_sysfs"]
                    or not actual["complete"]
                    or actual["enabled_cpu_count"] != item["cpu_count"]
                ):
                    failures.append("Linux actual EFI boot/topology/PID1")
                failures.extend(ownership["reference_failures"])
                if item["target"].get("outcome") != "passed":
                    failures.append("Linux native boot receipt")
            except (KeyError, ValueError, TypeError) as exc:
                failures.append("missing or malformed Linux ownership state: " + str(exc))
    return {
        "campaign": campaign,
        "outcome": "passed" if not failures else "failed",
        "reference_failures": failures,
        "selected_obligations": {
            name: {"outcome": "passed" if not failures else "failed", "raw_witness_fields": fields}
            for name, fields in raw.get("obligation_witnesses", {}).items()
        },
        "qualification": "native composition witnesses only; prespecified protocol, source custody, negatives and strict whole-stack evidence remain separate",
    }


def run_composition(
    campaign: str,
    *,
    group: str = "fit",
    output_dir: Path | None = None,
    trial_plan: dict | None = None,
    cohort_intent_id: str | None = None,
) -> dict:
    """Fixed registry facade; a single-profile inference plan cannot admit it."""
    import json
    import uuid
    from datetime import datetime, timezone

    from active_computeference.lab import is_guest
    from active_computeference.paths import state_root
    from active_computeference.provenance import source_identity
    from active_computeference.stack.harness import run_bounded, target_fingerprint
    from active_computeference.store import Store, digest

    from ..composition_admission import admit_original_intent
    from .composition_artifacts import retain_composition_files

    if campaign not in {"boot", "dma"} or group not in {"fit", "validation", "heldout"}:
        raise ValueError("fixed hardware composition/group required")
    if trial_plan is not None:
        raise ValueError(
            "native hardware composition protocol admission is not implemented; profile inference TrialPlan is insufficient"
        )
    if group == "heldout" and cohort_intent_id is None:
        raise ValueError("reserved final composition heldout requires explicit composition prespecification")
    if not is_guest():
        return {
            "status": "unavailable",
            "reason": "hardware native composition requires dedicated VM",
            "executed": False,
        }
    before = source_identity()
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    dependencies = composition_dependencies(campaign)
    protocol = composition_protocol(campaign, group, dependencies)
    store = Store(state_root())
    admission = (
        admit_original_intent(
            store,
            cohort_intent_id,
            campaign=campaign,
            group=group,
            protocol=protocol,
            source_sha256=before["sha256"],
            boot_id=boot,
        )
        if cohort_intent_id is not None
        else None
    )
    started = datetime.now(timezone.utc).isoformat()
    directory = (
        Path(output_dir) if output_dir is not None else state_root() / "native-hardware-compositions"
    ) / str(uuid.uuid4())
    directory.mkdir(parents=True, exist_ok=False)
    commands = []

    def run(argv, *, timeout=15):
        receipt = run_bounded(argv, timeout=timeout, cwd=directory)
        commands.append(receipt)
        return receipt

    try:
        raw = collect_composition(campaign, directory, run, group, qualification=admission is not None)
    except Exception as exc:
        raw = {
            "campaign_id": campaign + "-native-hardware-v1",
            "group": group,
            "native_observations": {},
            "reason": f"{type(exc).__name__}: {exc}",
            "outcome": "failed",
        }
    after = source_identity()
    after_dependencies = composition_dependencies(campaign)
    raw.update(
        commands=commands,
        execution_source_before=before,
        execution_source_after=after,
        execution_source_stable=before == after,
        dependency_identities=dependencies,
        dependency_identities_after=after_dependencies,
        dependencies_stable=dependencies == after_dependencies,
    )
    assessment = assess_composition(campaign, raw)
    trace_controls = composition_controls(campaign, raw, dependencies)
    # Publish actual native observations before custody, so failed file capture
    # cannot erase the process/adapter evidence or manufacture a successful run.
    raw_artifact = store.publish(raw)
    file_custody = retain_composition_files(store, directory)
    artifacts = [
        {"sha256": store.publish(document), "role": role}
        for document, role in (
            (raw, "native-hardware-composition"),
            (assessment, "native-hardware-assessment"),
            (protocol, "native-hardware-development-protocol"),
            (file_custody, "native-hardware-portable-file-custody"),
            (trace_controls, "native-hardware-retained-trace-controls"),
        )
    ]
    result = {
        "schema_version": "1.0.0",
        "status": "completed",
        "executed": True,
        "execution_kind": "native-composition",
        "campaign": campaign,
        "group": group,
        "outcome": "passed"
        if before == after
        and dependencies == after_dependencies
        and assessment["outcome"] == trace_controls["outcome"] == "passed"
        and file_custody["outcome"] == "passed"
        else "failed",
        "started_at": started,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "source_before": before,
        "source_after": after,
        "source_stable": before == after,
        "boot_id": boot,
        "target": target_fingerprint(),
        "protocol": protocol,
        "protocol_sha256": digest(protocol),
        "raw_collection": raw,
        "raw_collection_artifact": raw_artifact,
        "dependency_identities": dependencies,
        "dependency_identities_after": after_dependencies,
        "trace_controls": trace_controls,
        "cohort_admission": admission,
        "assessment": assessment,
        "portable_file_custody": file_custody,
        "retained_directory": str(directory),
        "evidence_references": {"schema_version": "1.0.0", "artifacts": artifacts, "files": []},
        "qualification": "Native composition under original retained cohort intent; strict evidence qualification remains separate"
        if admission
        else "development native composition only; no final heldout or scientific qualification",
    }
    (directory / "composition-result.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    return result
