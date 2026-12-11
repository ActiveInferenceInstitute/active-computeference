"""Non-identity SMMUv3/EDU DMA map, revoke, fault and recovery observations."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

from .contracts import PARTITIONS, digest


def collect_iommu(
    path: Path, run: Callable, *, qualification: bool = False, phase: str | None = None
) -> list[dict]:
    from active_computeference.paths import project_root

    from ..probes import _tool

    assets = project_root() / "lab/native-assets"
    source = assets / "hardware-v4/smmu_dma.c"
    observations = []
    for partition, seed in zip(PARTITIONS, (17, 93, 227 if qualification else 211), strict=True):
        if phase is not None and partition != phase:
            continue
        binary = path / ("smmu-" + partition + ".elf")
        compiled = run(
            [
                _tool("clang"),
                "--target=aarch64-none-elf",
                "-mcpu=cortex-a53",
                "-mgeneral-regs-only",
                "-ffreestanding",
                "-fno-builtin",
                "-fno-stack-protector",
                "-nostdlib",
                "-O2",
                "-fuse-ld=lld",
                "-Wl,-T," + str(assets / "aarch64.ld"),
                "-DSEED=" + str(seed),
                str(assets / "aarch64_entry.S"),
                str(source),
                "-o",
                str(binary),
            ],
            timeout=20,
        )
        item = {
            "partition": partition,
            "configuration": "smmuv3-stage2-edu-map-revoke-recover",
            "seed": seed,
            "compile": compiled,
            "source_sha256": digest(source),
            "capabilities": [
                "H07:dma-flow",
                "H07:address-domains",
                "H07:iommu-mapping-lifetime",
                "H07:visibility",
                "H07:completion-ordering",
            ],
            "native_clauses": [
                {
                    "url": "https://www.qemu.org/docs/master/specs/edu.html",
                    "clause": "EDU DMA controller0x80..0x98 and64-byte transfer; declared virtual target",
                },
                {
                    "url": "https://developer.arm.com/documentation/ihi0070/latest",
                    "clause": "SMMUv3 stream-table stage2 translation, CMD_TLBI_S12_VMALL, translation fault event",
                },
            ],
        }
        if compiled.get("outcome") != "passed":
            item.update({"outcome": "failed", "reason": "SMMU/EDU fixture failed to compile"})
            observations.append(item)
            continue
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
                "-device",
                "edu,addr=1.0,dma_mask=0xffffffffffffffff",
            ],
            timeout=30,
        )
        values = {
            key: int(value, 16)
            for key, value in re.findall(r"(?m)^(AC_[A-Z0-9_]+)=([0-9a-f]{16})\r?$", target.get("stdout", ""))
        }
        from .dma_composition import dma_reference

        byte_reference = dma_reference(seed, 0)
        byte_fields = {
            name: value
            for name, value in re.findall(
                r"(?m)^(AC_DMA_[A-Z_]+_BYTES)=([0-9a-f]{128})\r?$", target.get("stdout", "")
            )
        }
        pending = [
            int(value, 16)
            for value in re.findall(
                r"(?m)^AC_CPU_PENDING_ITERATIONS=([0-9a-f]{16})\r?$", target.get("stdout", "")
            )
        ]
        expected = {
            "AC_PCI_ID": 0x11E81234,
            "AC_SMMU_CR0ACK": 13,
            "AC_DMA_IOVA": 0x1000000,
            "AC_DMA_GPA": 0x41000000,
            "AC_TRANSLATED_BYTE_ERRORS": 0,
            "AC_REVOKED_BYTES_CHANGED": 0,
            "AC_PERMISSION_FAULT_TYPE": 19,
            "AC_PERMISSION_FAULT_SID": 8,
            "AC_PERMISSION_FAULT_IOVA": 0x010000C0,
            "AC_FAULT_TYPE": 16,
            "AC_FAULT_SID": 8,
            "AC_FAULT_IOVA": 0x01000100,
            "AC_RECOVERED_BYTE_ERRORS": 0,
            "AC_SMMU_GERROR": 0,
        }
        matches = all(values.get(key) == value for key, value in expected.items())
        matches = matches and all(
            byte_fields.get(field) == byte_reference["input_bytes"]
            for field in ("AC_DMA_INPUT_BYTES", "AC_DMA_OUTPUT_BYTES", "AC_DMA_RECOVERED_BYTES")
        )
        matches = (
            matches
            and all(
                byte_fields.get(field) == byte_reference["denied_bytes"]
                for field in ("AC_DMA_PERMISSION_BYTES", "AC_DMA_REVOKED_BYTES")
            )
            and len(pending) == 5
            and all(value > 0 for value in pending)
        )
        item.update(
            {
                "target": target,
                "elf_sha256": digest(binary),
                "actual_observables": {key: str(value) for key, value in values.items()},
                "dma_byte_observations": byte_fields,
                "independent_byte_reference": byte_reference,
                "cpu_pending_iterations": [str(value) for value in pending],
                "reference_values": {key: str(value) for key, value in expected.items()},
                "outcome": "completed"
                if matches
                and target.get("outcome") == "passed"
                and "AC_SMMU_DMA_COMPLETE=1" in target.get("stdout", "")
                else "failed",
                "oracle": {
                    "role": "independent guarded-byte and address-translation arithmetic with device fault queue witness",
                    "source": "source-bound declared GPA=IOVA+0x40000000 mapping and64-byte pattern; invalidate-before-revocation; remap recovery positive control",
                },
                "composition_witness": {
                    "campaign": "dma",
                    "transferred_state": "EL1 CPU pattern→non-identityIOVA DMA→devicebuffer→RAM→revokedmappingfault→remaprecovery",
                    "ownership": "mapping epochs valid/revoked/recovered; device completion follows command submission; CPU computes concurrently with pending DMA",
                    "interrupt_scope": "SMMU event queue and EDU completion status; delivered GIC IRQ independently exercised by companion Virtio matrix",
                    "physical_dma": False,
                },
            }
        )
        observations.append(item)
    return observations
