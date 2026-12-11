"""Pure source/configuration protocol factory plus observed dependency locks."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path


def composition_dependencies(campaign: str) -> dict:
    from active_computeference.paths import project_root
    from active_computeference.provenance import source_identity

    from .events import hardware_collector_identity

    if campaign not in {"boot", "dma"}:
        raise ValueError("fixed hardware composition required")
    result = {
        "source_sha256": source_identity()["sha256"],
        "collector_sha256": hardware_collector_identity()["collector_source_sha256"],
    }
    tools = (
        "clang",
        "qemu-system-aarch64",
        *(("lld-link", "cpio", "busybox", "dpkg-deb") if campaign == "boot" else ()),
    )
    for name in tools:
        path = shutil.which(name)
        result["executable/" + name] = (
            hashlib.sha256(Path(path).read_bytes()).hexdigest() if path else "unavailable"
        )
    if campaign == "boot":
        for key, path in (
            ("edk2_firmware", Path("/usr/share/qemu-efi-aarch64/QEMU_EFI.fd")),
            ("kernel_fixture_pin", project_root() / "lab/native-assets/linux-storage/manifest.json"),
        ):
            result[key] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "unavailable"
    return result


def composition_protocol(campaign: str, group: str, dependencies: dict | None = None) -> dict:
    from active_computeference.stack.capabilities import required_capabilities

    if campaign not in {"boot", "dma"} or group not in {"fit", "validation", "heldout"}:
        raise ValueError("fixed hardware composition/group required")
    index = {"fit": 0, "validation": 1, "heldout": 2}[group]
    configuration = (
        {
            "seed": (17, 93, 227)[index],
            "descriptor_count": (1, 2, 3)[index],
            "buffer_bytes": (16, 32, 48)[index],
            "machine": "virt-8.2,gic-version=3,dtb-randomness=off,iommu=smmuv3",
            "cpu": "cortex-a53/TCG-single",
            "ram_mib": 128,
            "expected_abi_state": "17000000",
            "DMA_fault_accounting": "one completed64byte request; all16 correlated4byte QEMU8.2.2 fault events, full ring/consumer/error records required",
        }
        if campaign == "dma"
        else {
            "firmware_ram_mib": (128, 256, 512)[index],
            "linux_ram_mib": (512, 640, 896)[index],
            "cpu_count": (1, 2, 3)[index],
            "machine": "virt-8.2,gic-version=3,dtb-randomness=off",
            "target_relationship": "minimal UEFI contract witness and separate actual EDK2-to-Linux EFI-stub boot; separate processes and clocks",
        }
    )
    return {
        "id": campaign + "-native-hardware-prespecified-v2",
        "group": group,
        "selected_obligations": sorted(required_capabilities(campaign)),
        "configuration": configuration,
        "dependency_identities": composition_dependencies(campaign) if dependencies is None else dependencies,
        "native_metrics": {
            "integer_and_byte_mismatches": 0,
            "clock_claim": "actual UART local receipt order only; no physical timing projection",
            "required_missingness": "missing native state remains unsuccessful",
        },
        "trace_contract": "lossless typed native UART/EFI words with distinct per-machine logical receipt clocks",
        "negative_controls": [
            "types",
            "units",
            "ordering",
            "clocks",
            "trace_completeness",
            "dependency_identities",
        ],
        "prespecified_qualification": False,
        "admission_policy": "Final qualification requires exact original NativeCohortCompositionIntent and NativeCohortAdmission before execution",
        "physical_coverage": "physical reset, silicon timing, electrical DMA and power-loss excluded",
    }
