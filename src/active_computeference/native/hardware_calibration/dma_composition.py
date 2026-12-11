"""One actual QEMU machine carries ABI state through IRQ and translated DMA."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

from .contracts import digest


def dma_reference(seed: int, abi_state: int = 17000000) -> dict:
    if (
        type(seed) is not int
        or not 0 <= seed < 256
        or type(abi_state) is not int
        or not 0 <= abi_state < 1 << 64
    ):
        raise ValueError("exact bounded DMA seed/ABI state required")
    pattern_seed = seed ^ (abi_state & 255)
    return {
        "abi_state": str(abi_state),
        "pattern_seed": str(pattern_seed),
        "input_bytes": bytes((index * 13 + pattern_seed) & 255 for index in range(64)).hex(),
        "denied_bytes": bytes(64).hex(),
    }


def collect_dma_composed(directory: Path, run: Callable, *, group: str, qualification: bool = False) -> dict:
    from active_computeference.paths import project_root

    from ..probes import _tool

    seeds = {"fit": 17, "validation": 93, "heldout": 227 if qualification else 211}
    counts = {"fit": (1, 16), "validation": (2, 32), "heldout": (3, 48) if qualification else (4, 64)}
    if group not in seeds:
        raise ValueError("fixed DMA composition group required")
    seed = seeds[group]
    count, size = counts[group]
    assets = project_root() / "lab/native-assets"
    source = assets / "hardware-v4"
    flags = [
        _tool("clang"),
        "--target=aarch64-none-elf",
        "-mcpu=cortex-a53",
        "-mgeneral-regs-only",
        "-ffreestanding",
        "-fno-builtin",
        "-fno-stack-protector",
        "-nostdlib",
        "-O2",
    ]
    objects = []
    builds = []
    for name, entry, extra in (
        (
            "virtio_matrix.c",
            "ac_virtio_phase",
            ["-DCOUNT=" + str(count), "-DNBYTES=" + str(size), "-DMODE=0"],
        ),
        ("smmu_dma.c", "ac_smmu_phase", ["-DSEED=" + str(seed)]),
    ):
        output = directory / (name + ".o")
        receipt = run(
            [
                *flags,
                "-DCOMPOSITION_PHASE=1",
                "-Dac_main=" + entry,
                *extra,
                "-c",
                str(source / name),
                "-o",
                str(output),
            ],
            timeout=20,
        )
        builds.append(receipt)
        objects.append(output)
    binary = directory / "dma-composition.elf"
    linked = (
        run(
            [
                *flags,
                "-fuse-ld=lld",
                "-Wl,-T," + str(assets / "aarch64.ld"),
                str(source / "virtio_irq_entry.S"),
                str(source / "dma_composition.c"),
                *[str(file) for file in objects],
                "-o",
                str(binary),
            ],
            timeout=20,
        )
        if all(item.get("outcome") == "passed" for item in builds)
        else None
    )
    result = {
        "configuration": "one-machine-EL0-SVC-Virtio-GIC-SMMU-EDU",
        "seed": seed,
        "descriptor_count": count,
        "buffer_bytes": size,
        "group": group,
        "compile": builds,
        "link": linked,
        "sources": {
            name: digest(source / name)
            for name in ("virtio_matrix.c", "smmu_dma.c", "virtio_irq_entry.S", "dma_composition.c")
        },
        "reference_values": dma_reference(seed),
        "selected_obligations": [
            "dma:cpu-memory-ordering",
            "dma:faults",
            "dma:privilege",
            "dma:interrupts",
            "dma:abi-transfer",
            "dma:concurrent-dma",
        ],
    }
    if linked is None or linked.get("outcome") != "passed":
        return {
            **result,
            "outcome": "failed",
            "reason": "composed native image compile/link did not complete",
        }
    target = run(
        [
            _tool("qemu-system-aarch64"),
            "-machine",
            "virt-8.2,gic-version=3,dtb-randomness=off,iommu=smmuv3",
            "-global",
            "arm-smmuv3.stage=2",
            "-accel",
            "tcg,thread=single",
            "-cpu",
            "cortex-a53",
            "-m",
            "128M",
            "-smp",
            "1",
            "-display",
            "none",
            "-monitor",
            "none",
            "-serial",
            "stdio",
            "-net",
            "none",
            "-kernel",
            str(binary),
            "-global",
            "virtio-mmio.force-legacy=false",
            "-object",
            "rng-random,id=entropy,filename=/dev/urandom",
            "-device",
            "virtio-rng-device,rng=entropy,max-bytes=4096,period=1000",
            "-device",
            "edu,addr=1.0,dma_mask=0xffffffffffffffff",
        ],
        timeout=40,
    )
    text = target.get("stdout", "")
    values = {
        name: int(value, 16) for name, value in re.findall(r"(?m)^(AC_[A-Z0-9_]+)=([0-9a-f]{16})\r?$", text)
    }
    byte_fields = {
        name: value for name, value in re.findall(r"(?m)^(AC_DMA_[A-Z_]+_BYTES)=([0-9a-f]{128})\r?$", text)
    }
    pending = [
        int(value, 16) for value in re.findall(r"(?m)^AC_CPU_PENDING_ITERATIONS=([0-9a-f]{16})\r?$", text)
    ]
    expected = {
        "AC_IRQ_ID": 79,
        "AC_IRQ_SOURCE_MODE": 0,
        "AC_SVC_SOURCE_MODE": 0,
        "AC_SVC_SYNDROME": 0x5600CAFE,
        "AC_ABI_ARGUMENT0": 0x13579BDF,
        "AC_ABI_ARGUMENT1": 0xFEDCBA9876543210,
        "AC_EL0_CHECKSUM": 17000000,
        "AC_ABI_BRIDGE_STATE": 17000000,
        "AC_USED_INDEX": count,
        "AC_USED_BYTES": count * size,
        "AC_GUARD_CORRUPTIONS": 0,
        "AC_STATUS_AFTER_RESET": 0,
        "AC_CPU_CURRENT_EL": 4,
        "AC_DMA_PATTERN_SEED": int(result["reference_values"]["pattern_seed"]),
        "AC_PERMISSION_FAULT_TYPE": 19,
        "AC_PERMISSION_FAULT_SID": 8,
        "AC_PERMISSION_FAULT_IOVA": 0x010000C0,
        "AC_FAULT_TYPE": 16,
        "AC_FAULT_SID": 8,
        "AC_FAULT_IOVA": 0x01000100,
        "AC_TRANSLATED_BYTE_ERRORS": 0,
        "AC_REVOKED_BYTES_CHANGED": 0,
        "AC_RECOVERED_BYTE_ERRORS": 0,
        "AC_SMMU_GERROR": 0,
    }
    failures = [name for name, value in expected.items() if values.get(name) != value]
    reference = result["reference_values"]
    for field in ("AC_DMA_INPUT_BYTES", "AC_DMA_OUTPUT_BYTES", "AC_DMA_RECOVERED_BYTES"):
        if byte_fields.get(field) != reference["input_bytes"]:
            failures.append(field)
    for field in ("AC_DMA_PERMISSION_BYTES", "AC_DMA_REVOKED_BYTES"):
        if byte_fields.get(field) != reference["denied_bytes"]:
            failures.append(field)
    if len(pending) != 5 or any(value <= 0 for value in pending):
        failures.append("actual CPU progress while DMA pending")
    from .irq_handshake import audit_el0_irq_handshake
    from .populations import records
    from .smmu_events import audit_event_transcript

    try:
        irq_handshake = audit_el0_irq_handshake(text, count)
    except ValueError as exc:
        irq_handshake = {"outcome": "failed", "reason": str(exc)}
        failures.append("bounded EL0 completion IRQ handshake: " + str(exc))

    try:
        event_accounting = audit_event_transcript(text, records(text, "AC_DMA_ATTEMPT_RECORD", 12))
    except ValueError as exc:
        event_accounting = {"outcome": "failed", "reason": str(exc)}
        failures.append("full attributed SMMU event accounting: " + str(exc))
    matched = not failures and target.get("outcome") == "passed" and "AC_COMPOSITION_COMPLETE=dma" in text
    result.update(
        {
            "outcome": "completed" if matched else "failed",
            "target": target,
            "elf_sha256": digest(binary),
            "actual_observables": {
                "words_uint64": {name: str(value) for name, value in values.items()},
                "dma_bytes": byte_fields,
                "cpu_pending_iterations": [str(value) for value in pending],
            },
            "independent_word_reference": {name: str(value) for name, value in expected.items()},
            "reference_failures": failures,
            "smmu_event_accounting": event_accounting,
            "irq_handshake": irq_handshake,
            "oracle": {
                "role": "independent Python exact-word/byte/privilege/ordering witness checker",
                "source": "dma_reference plus fixed architecturalSVC/GIC/SMMU contracts; actualABIstate is independently checked against17000000 before its DMA projection",
            },
            "causal_transfers": [
                "EL0recurrence→SVCregisterarguments→EL1retainedchecksum",
                "Virtio descriptor→DMAcompletion→GICIRQ fromEL0→descriptorreclamation/reset",
                "retainedEL0checksum→DMApatternseed→CPU/RAM→IOVA→EDU→translatedRAM",
                "mappingvalid→readonlypermissionfault→revokedtranslationfault→remappedrecovery",
            ],
            "target_scope": "oneactualinnerQEMUprocess/machine/devices and oneorderedUARTtrace; nophysicalDMAclaim",
        }
    )
    return result
