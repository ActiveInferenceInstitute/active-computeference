"""Pure numerical native-witness assessment, separate from qualification."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .contracts import PROFILES, firmware_descriptors, integer_reference
from .dma_composition import dma_reference
from .populations import descriptor_samples, receipt_complete, select_samples
from .replay import state_reference


def _native(item: dict) -> bool:
    receipt = item.get("target", {})
    return (
        receipt.get("outcome") == "passed"
        and receipt.get("returncode") == 0
        and receipt.get("output_truncated") is False
        and receipt.get("termination_reason") is None
        and receipt.get("executable_unchanged") is True
        and isinstance(receipt.get("executable_sha256"), str)
        and len(receipt["executable_sha256"]) == 64
    )


def _words(item: dict) -> dict:
    return {key: int(value) for key, value in item.get("actual_observables", {}).items()}


def _iommu(item: dict) -> bool:
    from .populations import dma_samples

    actual = _words(item)
    expected = {
        "AC_DMA_IOVA": 0x1000000,
        "AC_DMA_GPA": 0x41000000,
        "AC_PERMISSION_FAULT_TYPE": 19,
        "AC_PERMISSION_FAULT_SID": 8,
        "AC_PERMISSION_FAULT_IOVA": 0x010000C0,
        "AC_FAULT_TYPE": 16,
        "AC_FAULT_SID": 8,
        "AC_FAULT_IOVA": 0x01000100,
        "AC_SMMU_GERROR": 0,
    }
    reference = dma_reference(item["seed"], 0)
    raw = item.get("dma_byte_observations", {})
    return (
        _native(item)
        and all(actual.get(field) == value for field, value in expected.items())
        and all(
            raw.get(field) == reference["input_bytes"]
            for field in ("AC_DMA_INPUT_BYTES", "AC_DMA_OUTPUT_BYTES", "AC_DMA_RECOVERED_BYTES")
        )
        and all(
            raw.get(field) == reference["denied_bytes"]
            for field in ("AC_DMA_PERMISSION_BYTES", "AC_DMA_REVOKED_BYTES")
        )
        and len(item.get("cpu_pending_iterations", [])) == 5
        and all(int(value) > 0 for value in item["cpu_pending_iterations"])
        and [sample["value"] for sample in dma_samples(item)] == [0, 19, 16, 0]
    )


def assess_native(profile: str, raw: dict) -> dict:
    """Recompute selected native predicates from raw values, never pass bits.

    This is one native evidence plane. Calibration, source custody, prespecified
    cohort completeness and composition gates must be assessed independently.
    """
    from active_computeference.paths import project_root

    if profile not in PROFILES:
        raise ValueError("unknown native hardware profile")
    campaign = raw.get("campaign", raw)
    observations = campaign.get("observations", [])
    required = json.loads((project_root() / "profiles/selected_capabilities.json").read_text())["profiles"][
        profile
    ]
    rows = {}

    def admit(capabilities, selected, predicate, fields):
        witnesses = []
        for index, item in selected:
            try:
                matched = bool(predicate(item))
                reason = None if matched else "raw native/reference predicate did not hold"
            except (ValueError, TypeError, KeyError, IndexError, OverflowError) as exc:
                matched, reason = False, f"missing or malformed native value: {exc}"
            witnesses.append(
                {
                    "observation_index": index,
                    "configuration": item.get("configuration"),
                    "partition": item.get("partition"),
                    "predicate_fields": fields,
                    "matched": matched,
                    "reason": reason,
                    "native_source_sha256": item.get("source_sha256"),
                    "native_executable_sha256": item.get("target", {}).get("executable_sha256"),
                    "oracle": item.get("oracle"),
                }
            )
        for capability in capabilities:
            rows[capability] = {
                "capability": capability,
                "outcome": "passed" if witnesses and all(item["matched"] for item in witnesses) else "failed",
                "witnesses": witnesses,
                "reason": None if witnesses else "required actual native observations absent",
            }

    indexed = list(enumerate(observations))
    if profile == "H01":

        def seeded(item):
            expected, observed = item["expected_states"], item["observed_scalars"]
            return (
                _native(item)
                and len(expected) == len(observed) > 0
                and all(
                    got[1:33] == want["registers"]
                    and got[33:35] == want["memory"]
                    and (
                        got[35:38] == [want["trap"]["cause"], want["trap"]["pc"], want["trap"]["value"]]
                        if want["trap"]
                        else got[0] == want["pc"]
                    )
                    for want, got in zip(expected, observed, strict=True)
                )
            )

        admit(
            required,
            indexed,
            seeded,
            ["observed_scalars.pc/GPR/RAM/trapCSRs", "expected_states.native_RV32I_transition"],
        )
        base = campaign.get("base_and_trap_differential", {})
        from ..rv32i import RV32I

        trap_cases = base.get("cases", [])
        traps_complete = len(trap_cases) == 6 and RV32I.MNEMONICS.issubset(
            set(base.get("executed_mnemonics", []))
        )
        observed_causes = set()
        for item in trap_cases:
            expected, observed = item.get("expected", []), item.get("observed_scalars", [])
            traps_complete = traps_complete and len(expected) == len(observed) > 0
            for want, got in zip(expected, observed):
                trap = want["step"]["trap"]
                if trap and len(got) == 38:
                    observed_causes.add(got[35])
                traps_complete = (
                    traps_complete
                    and got[1:33] == want["registers"]
                    and got[33] | (got[34] << 32) == int(want["scratch"])
                    and (
                        got[35:38] == [trap["cause"], trap["pc"], trap["value"]]
                        if trap
                        else got[0] == want["step"]["pc_after"]
                    )
                )
        traps_complete = traps_complete and observed_causes == {0, 2, 3, 4, 6, 8}
        rows["H01:alignment-and-traps"]["base_and_six_trap_predicate"] = traps_complete
        if not traps_complete:
            rows["H01:alignment-and-traps"].update(
                outcome="failed", reason="complete mnemonic/alignment/trap raw correspondence absent"
            )
    elif profile == "H02":

        def checkpoints(item):
            operands = [int(value) for value in item["operands_uint64"]]
            return _native(item) and [int(value) for value in item["observed_uint64"]] == integer_reference(
                *operands
            )

        for architecture in ("aarch64", "x86-64"):
            admit(
                [f"H02:{architecture}-{name}" for name in ("integer", "branch", "memory")],
                [(i, item) for i, item in indexed if item.get("configuration") == architecture],
                checkpoints,
                ["operands_uint64", "observed_uint64[0:6]", "integer_reference"],
            )
        admit(
            ["H02:declared-target-identities"],
            indexed,
            lambda item: (
                _native(item)
                and len(item["elf_sha256"]) == 64
                and len(item["compile"]["executable_sha256"]) == 64
            ),
            ["target.executable_sha256", "compile.executable_sha256", "elf_sha256"],
        )
    elif profile == "H03":
        admit(
            ["H03:pinned-gem5-cpu-configuration"],
            indexed,
            lambda item: (
                _native(item)
                and len(item["config_sha256"]) == 64
                and len(campaign["source_configuration_sha256"]) == 64
            ),
            ["config_sha256", "source_configuration_sha256", "target.executable_sha256"],
        )
        admit(
            ["H03:architectural-correspondence"],
            indexed,
            lambda item: (
                _native(item)
                and item["actual_observables"]["retired_instructions"] == 5 * item["iterations"] + 177
                and item["actual_observables"]["final_memory_word"] == item["iterations"]
            ),
            ["iterations", "final_memory_word", "retired_instructions", "independent static 5N+177"],
        )
        admit(
            ["H03:scoped-performance-projection"],
            indexed,
            lambda item: (
                _native(item)
                and item["actual_observables"]["simulated_cycles"] > 0
                and sum(item["retirement_windows"]["retirement_deltas"])
                == item["actual_observables"]["retired_instructions"]
                == 5 * item["iterations"] + 177
            ),
            [
                "simulated_cycles",
                "O3PipeView16cycle retirement_windows",
                "exact retirement conservation; GNN calibration is a separate obligation",
            ],
        )
    elif profile == "H04":
        coherence = [
            (i, item) for i, item in indexed if item.get("configuration", "").endswith("shared-line-handoff")
        ]
        ordering = [(i, item) for i, item in indexed if "fenced" in item]
        litmus = [
            (i, item)
            for i, item in indexed
            if item.get("configuration", "").endswith("store-buffering-litmus")
        ]
        admit(
            ["H04:gem5-ruby-coherence"],
            coherence,
            lambda item: (
                _native(item)
                and item["actual_observables"] == item["reference_values"]
                and item["independent_reference_run"]["outcome"] == "passed"
            ),
            ["actual shared-line6words", "independent QEMU/math6words"],
        )
        admit(
            ["H04:herd-memory-model-litmus"],
            ordering,
            lambda item: _native(item) and item["actual_observables"] == item["reference_values"],
            ["actual herd allowed_outcomes", "independent finite interleavings"],
        )
        admit(
            ["H04:separate-coherence-ordering-obligations"],
            litmus,
            lambda item: (
                bool(coherence and ordering)
                and _native(item)
                and len(select_samples("H04", item)) == 1
                and item["actual_observables"]["completed_litmus_pair"]
                in item["herd_allowed_outcomes"]
                == item["reference_values"]["allowed_outcomes"]
            ),
            ["actual completed native pair", "separate herd allowed set", "separate Ruby coherence witness"],
        )
    elif profile == "H05":
        from .populations import handoff_pair

        def complete_handoff(item):
            pair = handoff_pair(item)
            return _native(item) and pair["value"] == pair["reference"]

        handoff = [
            (i, item) for i, item in indexed if "AC_EXIT_BOOT_STATUS" in item.get("actual_observables", {})
        ]
        reset = [(i, item) for i, item in indexed if item.get("configuration") == "edk2-inner-reset-reentry"]
        admit(
            ["H05:qemu-edk2-boot", "H05:service-lifetime"],
            handoff,
            lambda item: (
                complete_handoff(item)
                and all(
                    _words(item).get(name) == value
                    for name, value in {
                        "AC_STALE_MAP_STATUS": 0x8000000000000002,
                        "AC_EXIT_BOOT_STATUS": 0,
                        "AC_BOOT_SERVICES_CALLS_AFTER_EXIT": 0,
                    }.items()
                )
            ),
            ["staleMapKey.invalidParameter", "freshMapKey.ExitBootServices0", "postexit BootServices calls0"],
        )
        admit(
            ["H05:topology"],
            handoff,
            lambda item: (
                complete_handoff(item)
                and _words(item)["AC_ACPI_ENABLED_CPUS"]
                == _words(item)["AC_KERNEL_ACPI_ENABLED_CPUS"]
                == int(item["reference_values"]["AC_ACPI_ENABLED_CPUS"])
            ),
            ["ACPI MADT enabled CPUs before/after handoff", "declared SMP"],
        )
        admit(
            ["H05:memory-map"],
            handoff,
            lambda item: (
                complete_handoff(item)
                and firmware_descriptors(item["target"]["stdout"])["descriptor_count"]
                == _words(item)["AC_DESCRIPTOR_COUNT"]
            ),
            [
                "raw EFI descriptors",
                "independent exact alignment/range/disjointness oracle",
                "retained kernel descriptor count",
            ],
        )
        admit(
            ["H05:reset"],
            reset,
            lambda item: (
                item["actual_observables"]["firmware_application_entries"] == "2"
                and item["raw_uart"].count("AC_RESET_READY=1") == 2
                and any(
                    row.get("direction") == "request"
                    and row.get("document", {}).get("execute") == "system_reset"
                    for row in item["qmp_transcript"]
                )
            ),
            ["one actual QMP reset receipt", "two actual firmware UART entries"],
        )
    elif profile in {"H06", "H07"}:
        normal = [(i, item) for i, item in indexed if item.get("configuration") == "normal"]
        queues = [
            (i, item)
            for i, item in indexed
            if item.get("configuration")
            in {"normal", "malformed-head", "reset-race", "queue-overflow", "completed-reset"}
        ]

        def queue(item):
            from .populations import descriptor_samples

            actual = _words(item)
            samples = descriptor_samples(item)
            return (
                _native(item)
                and len(samples) == item["descriptor_count"]
                and all(sample["value"] == sample["reference"] for sample in samples)
                and actual.get("AC_USED_INDEX") == item["descriptor_count"]
                and actual.get("AC_USED_BYTES") == item["descriptor_count"] * item["buffer_bytes"]
                and actual.get("AC_USED_ID_MASK") == (1 << item["descriptor_count"]) - 1
                and actual.get("AC_GUARD_CORRUPTIONS") == 0
            )

        if profile == "H06":
            admit(
                ["H06:virtio-split-queues", "H06:descriptor-ownership"],
                [
                    (i, item)
                    for i, item in indexed
                    if item.get("configuration") in {"normal", "completed-reset"}
                ],
                queue,
                ["used count/ID mask/byte length", "independent queue arithmetic", "guard corruption0"],
            )
            admit(
                ["H06:feature-negotiation"],
                queues,
                lambda item: (
                    _native(item)
                    and _words(item)["AC_DEVICE_FEATURE_HIGH"] & 1
                    and _words(item)["AC_STATUS_BEFORE_RESET"] & 8
                ),
                ["VIRTIO_F_VERSION_1", "device FEATURES_OK"],
            )
            admit(
                ["H06:malformed-requests"],
                [
                    (i, item)
                    for i, item in queues
                    if item["configuration"] in {"malformed-head", "queue-overflow"}
                ],
                lambda item: (
                    _native(item)
                    and len(descriptor_samples(item)) == 1
                    and descriptor_samples(item)[0]["value"] ^ descriptor_samples(item)[0]["reference"] == 64
                    and _words(item)["AC_STATUS_BEFORE_RESET"] & 64
                    and _words(item)["AC_USED_INDEX"] == _words(item)["AC_GUARD_CORRUPTIONS"] == 0
                ),
                ["actual DEVICE_NEEDS_RESET", "no completion", "no guard corruption"],
            )
            admit(
                ["H06:reset"],
                queues,
                lambda item: (
                    _native(item)
                    and all(
                        _words(item).get(name) == 0
                        for name in ("AC_STATUS_AFTER_RESET", "AC_READY_AFTER_RESET", "AC_IRQ_AFTER_RESET")
                    )
                ),
                ["status/ready/interrupt after reset0"],
            )
        else:

            def interrupt(item):
                from .irq_handshake import audit_el0_irq_handshake

                return (
                    queue(item)
                    and audit_el0_irq_handshake(item["target"]["stdout"], item["descriptor_count"])["outcome"]
                    == "passed"
                    and _words(item)["AC_IRQ_ID"] == _words(item)["AC_EXPECTED_IRQ"] == 79
                    and _words(item)["AC_IRQ_COUNT"] > 0
                    and 0 < _words(item)["AC_USED_AT_IRQ"] <= item["descriptor_count"]
                )

            iommu = [
                (i, item)
                for i, item in indexed
                if item.get("configuration") == "smmuv3-stage2-edu-map-revoke-recover"
            ]
            admit(
                ["H07:virtual-interrupt-delivery", "H07:completion-ordering"],
                normal,
                interrupt,
                [
                    "actual GIC IRQ79 from EL0 before SVC",
                    "bounded handler-published EL0 wait",
                    "used index already visible at handler",
                    "byte/ownership arithmetic",
                ],
            )
            admit(
                ["H07:dma-flow", "H07:address-domains", "H07:iommu-mapping-lifetime", "H07:visibility"],
                iommu,
                _iommu,
                [
                    "nonidentity IOVA/GPA",
                    "raw64byte pattern/recovery",
                    "readonly19/revoked16 SID8/fault address",
                    "positive CPU progress during DMA",
                ],
            )
    elif profile == "H08":

        def replay(item):
            from .populations import select_samples

            expected = state_reference(item["seed"], bytes.fromhex(item["input_hex"]))
            actual = item["actual_observables"]
            return (
                len(select_samples("H08", item)) == 1
                and int(actual["record"]) == int(actual["replay"]) == expected
                and actual["live-control"] != actual["record"]
                and item["serial_transcripts"]["record"]["stdout"]
                == item["serial_transcripts"]["replay"]["stdout"]
                and all(_native({"target": receipt}) for receipt in item["raw_receipts"].values())
            )

        admit(
            required,
            indexed,
            replay,
            [
                "actual recorded/replayed uint32 state",
                "byte-identical UART",
                "changed-input nonreplayed control",
                "exact recorded input log/runtime identity",
            ],
        )
    elif profile == "S15":
        kvm = [(i, item) for i, item in indexed if item.get("configuration") == "kvm-native-state"]
        migration = [
            (i, item)
            for i, item in indexed
            if item.get("configuration") == "tcg-unix-live-migration-paused-state"
        ]
        admit(
            ["S15:inner-qemu-kvm", "S15:capability-admission", "S15:guest-state"],
            kvm,
            lambda item: (
                _native(item)
                and int(item["actual_observables"]["guest_state"])
                == state_reference(item["seed"], bytes.fromhex(item["input_hex"]))
                and item["admission"]["outcome"] == "passed"
                and receipt_complete(item["admission"])
                and "AC_STATE_COMPLETE=1" in item["serial_transcript"]["stdout"]
                and "kvm" in item["target"]["argv"]
            ),
            [
                "actual KVM acceleration argv",
                "native guest state",
                "independent uint32 recurrence",
                "PSCI exit0",
            ],
        )
        admit(
            ["S15:migration-checkpoint-scope"],
            migration,
            lambda item: (
                item["before_registers"] == item["after_registers"]
                and item["before_ram_hex"]
                == item["after_ram_hex"]
                == item["seed"].to_bytes(8, "little").hex()
                and int(item["actual_observables"]["state_after_input"])
                == state_reference(item["seed"], bytes.fromhex(item["input_hex"]))
                and item["migration"]["status"] == "completed"
            ),
            [
                "actual stopped CPU registers",
                "eight exact RAM bytes",
                "migrated UART state",
                "QMP completed migration",
            ],
        )
        admit(
            ["S15:outer-vm-identity"],
            indexed,
            lambda item: bool(raw.get("boot_id") or raw.get("event_batch", {}).get("boot_id")),
            ["actual outer VM boot identity required independently of inner state"],
        )
    return {
        "profile_id": profile,
        "outcome": "passed"
        if set(rows) == set(required) and all(row["outcome"] == "passed" for row in rows.values())
        else "failed",
        "selected_capabilities": [
            rows.get(
                capability,
                {"capability": capability, "outcome": "failed", "reason": "native predicate not implemented"},
            )
            for capability in required
        ],
        "assessor_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "native_execution_source": raw.get("execution_source_before"),
        "native_execution_source_stable": raw.get("execution_source_stable"),
        "qualification": "native witness assessment only; scientific calibration, source custody, cohort completeness and whole-stack qualification remain separate",
    }
