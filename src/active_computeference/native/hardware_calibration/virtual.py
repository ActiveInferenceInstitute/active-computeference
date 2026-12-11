"""Real firmware handoff and existing bounded device/replay/KVM witnesses."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

from .contracts import PARTITIONS, descriptor_layout, digest, envelope, firmware_descriptors


def queue_matrix(
    profile: str, path: Path, run: Callable, *, qualification: bool = False, phase: str | None = None
) -> dict:
    from active_computeference.paths import project_root

    from ..probes import _tool

    assets = project_root() / "lab/native-assets"
    observations = []
    for partition, (count, size) in zip(
        PARTITIONS, ((1, 16), (2, 32), (3, 48) if qualification else (4, 64)), strict=True
    ):
        if phase is not None and partition != phase:
            continue
        for mode, label in (
            (0, "normal"),
            (1, "malformed-head"),
            (2, "reset-race"),
            (3, "queue-overflow"),
            (4, "completed-reset"),
        ):
            name = partition + "-" + label
            binary = path / (name + ".elf")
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
                    "-DCOUNT=" + str(count),
                    "-DNBYTES=" + str(size),
                    "-DMODE=" + str(mode),
                    str(assets / "hardware-v4/virtio_irq_entry.S"),
                    str(assets / "hardware-v4/virtio_matrix.c"),
                    "-o",
                    str(binary),
                ],
                timeout=20,
            )
            item = {
                "partition": partition,
                "configuration": label,
                "descriptor_count": count,
                "buffer_bytes": size,
                "compile": compiled,
                "source_sha256": digest(assets / "hardware-v4/virtio_matrix.c"),
                "entry_sha256": digest(assets / "hardware-v4/virtio_irq_entry.S"),
                "native_clauses": [
                    {
                        "url": "https://docs.oasis-open.org/virtio/virtio/v1.2/virtio-v1.2.html",
                        "clause": "2.7 split virtqueues; 2.1 device status; 4.2 MMIO transport; 5.4 entropy device",
                    }
                ],
            }
            if compiled.get("outcome") != "passed":
                item.update({"outcome": "failed", "reason": "native GIC/Virtio fixture compile failed"})
                observations.append(item)
                continue
            item["descriptor_reference"] = descriptor_layout(binary.read_bytes(), count, size)
            target = run(
                [
                    _tool("qemu-system-aarch64"),
                    "-machine",
                    "virt-8.2,gic-version=3,dtb-randomness=off",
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
                ],
                timeout=30,
            )
            text = target.get("stdout", "")
            values = {
                key: int(value, 16)
                for key, value in re.findall(r"(?m)^(AC_[A-Z0-9_]+)=([0-9a-f]{16})\r?$", text)
            }
            expected = {
                "AC_GUARD_CORRUPTIONS": 0,
                "AC_STATUS_AFTER_RESET": 0,
                "AC_READY_AFTER_RESET": 0,
                "AC_IRQ_AFTER_RESET": 0,
            }
            if mode in (0, 4):
                expected.update(
                    {
                        "AC_USED_INDEX": count,
                        "AC_USED_BYTES": count * size,
                        "AC_USED_ID_MASK": (1 << count) - 1,
                    }
                )
            if mode == 0:
                expected.update(
                    {
                        "AC_IRQ_SOURCE_MODE": 0,
                        "AC_SVC_SOURCE_MODE": 0,
                        "AC_SVC_SYNDROME": 0x5600CAFE,
                        "AC_ABI_ARGUMENT0": 0x13579BDF,
                        "AC_ABI_ARGUMENT1": 0xFEDCBA9876543210,
                        "AC_EL0_CHECKSUM": 17000000,
                    }
                )
            elif mode in (1, 3):
                expected["AC_USED_INDEX"] = 0
            matches = all(values.get(key) == value for key, value in expected.items())
            if mode == 0:
                from .irq_handshake import audit_el0_irq_handshake

                try:
                    item["irq_handshake"] = audit_el0_irq_handshake(text, count)
                except ValueError as exc:
                    item["irq_handshake"] = {"outcome": "failed", "reason": str(exc)}
                    matches = False
                matches = (
                    matches
                    and values.get("AC_IRQ_COUNT", 0) > 0
                    and values.get("AC_IRQ_ID") == values.get("AC_EXPECTED_IRQ")
                    and 0 < values.get("AC_USED_AT_IRQ", 0) <= count
                )
            item.update(
                {
                    "target": target,
                    "elf_sha256": digest(binary),
                    "actual_observables": {key: str(value) for key, value in values.items()},
                    "reference_values": {key: str(value) for key, value in expected.items()},
                    "oracle": {
                        "role": "independent queue index/descriptor ownership arithmetic, guarded-memory and delivered GIC interrupt witness",
                        "source": "source-bound native fixture plus Virtio1.2 normative split-queue/status invariants",
                    },
                    "outcome": "completed"
                    if matches and target.get("outcome") == "passed" and "AC_MATRIX_COMPLETE=1" in text
                    else "failed",
                    "metric": {
                        "units": "exact word/guard violations",
                        "threshold": 0,
                        "observed_contract_match": matches,
                    },
                    "capabilities": (
                        [
                            "H06:virtio-split-queues",
                            "H06:feature-negotiation",
                            "H06:descriptor-ownership",
                            "H06:malformed-requests",
                            "H06:reset",
                        ]
                        if profile == "H06"
                        else [
                            "H07:virtual-interrupt-delivery",
                            "H07:dma-flow",
                            "H07:visibility",
                            "H07:completion-ordering",
                        ]
                    ),
                    "composition_witness": {
                        "campaign": "dma",
                        "transferred_state": "driver descriptor→device writable DMA buffer→used ring→delivered GICv3 handler→ownership reclamation/reset",
                        "address_domain": "identity GPA, no IOMMU translation claim",
                        "allowed_interleavings": "reset-race permits completion before reset; status/ready/interrupt must be zero after reset",
                        "logical_order": [
                            "descriptor writes",
                            "DSB",
                            "available index",
                            "DSB",
                            "notify",
                            "device DMA",
                            "used index",
                            "GIC handler",
                            "ack",
                            "reset",
                        ],
                    },
                }
            )
            observations.append(item)
    gaps = (
        []
        if profile == "H06"
        else [
            "IOMMU mapping/revocation/fault and non-identity address-domain witnesses",
            "CPU privilege and ABI transfer concurrent with DMA remain separate composition obligations",
        ]
    )
    result = envelope(profile, observations, gaps=gaps)
    result["query"] = (
        "exact split-queue bytes/index/ID ownership, guarded DMA memory, delivered IRQ and reset state"
    )
    return result


def firmware_handoff(
    path: Path, run: Callable, *, qualification: bool = False, phase: str | None = None
) -> dict:
    from active_computeference.paths import project_root

    from ..probes import _tool

    source = project_root() / "lab/native-assets/hardware-v4/uefi_handoff.c"
    firmware = Path("/usr/share/qemu-efi-aarch64/QEMU_EFI.fd")
    observations = []
    for partition, ram, cpus in zip(
        PARTITIONS, (128, 256, 512 if qualification else 384), (1, 2, 3 if qualification else 4), strict=True
    ):
        if phase is not None and partition != phase:
            continue
        root = path / partition
        image = root / "esp/EFI/BOOT/BOOTAA64.EFI"
        image.parent.mkdir(parents=True)
        obj = root / "uefi.obj"
        compiled = run(
            [
                _tool("clang"),
                "--target=aarch64-unknown-windows",
                "-ffreestanding",
                "-fno-builtin",
                "-fno-stack-protector",
                "-fshort-wchar",
                "-mgeneral-regs-only",
                "-O2",
                "-c",
                str(source),
                "-o",
                str(obj),
            ],
            timeout=20,
        )
        item = {
            "partition": partition,
            "ram_mib": ram,
            "cpus": cpus,
            "source_sha256": digest(source),
            "compile": compiled,
            "capabilities": ["H05:qemu-edk2-boot", "H05:topology", "H05:memory-map", "H05:service-lifetime"],
            "native_clauses": [
                {
                    "url": "https://uefi.org/specs/UEFI/2.11/07_Services_Boot_Services.html",
                    "clause": "7.4.6 ExitBootServices: current MapKey required; boot-service lifetime ends on success",
                }
            ],
        }
        if compiled.get("outcome") != "passed":
            item.update({"outcome": "failed", "reason": "UEFI handoff fixture failed to compile"})
            observations.append(item)
            continue
        linked = run(
            [
                _tool("lld-link"),
                "/subsystem:efi_application",
                "/entry:efi_main",
                "/nodefaultlib",
                "/machine:arm64",
                "/out:" + str(image),
                str(obj),
            ],
            timeout=20,
        )
        item["link"] = linked
        if linked.get("outcome") != "passed":
            item.update({"outcome": "failed", "reason": "UEFI handoff fixture failed to link"})
            observations.append(item)
            continue
        target = run(
            [
                _tool("qemu-system-aarch64"),
                "-machine",
                "virt-8.2,gic-version=3,dtb-randomness=off",
                "-accel",
                "tcg,thread=single",
                "-cpu",
                "cortex-a53",
                "-m",
                str(ram) + "M",
                "-smp",
                str(cpus),
                "-display",
                "none",
                "-monitor",
                "none",
                "-serial",
                "stdio",
                "-net",
                "none",
                "-bios",
                str(firmware),
                "-drive",
                "if=none,id=esp,format=raw,file=fat:rw:" + str(root / "esp"),
                "-device",
                "virtio-blk-device,drive=esp",
            ],
            timeout=70,
        )
        text = target.get("stdout", "")
        values = {
            key: int(value, 16) for key, value in re.findall(r"(?m)^(AC_[A-Z0-9_]+)=([0-9a-f]{16})\r?$", text)
        }
        expected = {
            "AC_STALE_MAP_STATUS": 0x8000000000000002,
            "AC_EXIT_BOOT_STATUS": 0,
            "AC_DESCRIPTOR_ERRORS": 0,
            "AC_BOOT_SERVICES_CALLS_AFTER_EXIT": 0,
            "AC_ACPI_ENABLED_CPUS": cpus,
            "AC_KERNEL_ACPI_ENABLED_CPUS": cpus,
        }
        descriptor_reference = None
        try:
            descriptor_reference = firmware_descriptors(text)
            expected.update(
                {
                    "AC_DESCRIPTOR_COUNT": descriptor_reference["descriptor_count"],
                    "AC_CONVENTIONAL_PAGES": descriptor_reference["conventional_pages"],
                    "AC_RUNTIME_PAGES": descriptor_reference["runtime_pages"],
                }
            )
        except ValueError as exc:
            item["descriptor_reference_error"] = str(exc)
        matches = all(values.get(key) == value for key, value in expected.items())
        matches = (
            matches
            and values.get("AC_DESCRIPTOR_COUNT", 0) > 0
            and values.get("AC_CONVENTIONAL_PAGES", 0) > 0
            and "AC_KERNEL_ENTRY=1" in text
            and bool(values.get("AC_FDT_POINTER", 0) or values.get("AC_ACPI_POINTER", 0))
        )
        item.update(
            {
                "target": target,
                "firmware_sha256": digest(firmware),
                "efi_image_sha256": digest(image),
                "actual_observables": {key: str(value) for key, value in values.items()},
                "reference_values": {key: str(value) for key, value in expected.items()},
                "oracle": {
                    "role": "independent UEFI status/lifetime contract plus source-level descriptor range/disjointness invariant",
                    "source": "UEFI2.11 section7.4.6 and declared4096-byte descriptor page units",
                },
                "outcome": "completed"
                if matches and target.get("outcome") == "passed" and descriptor_reference is not None
                else "failed",
                "independent_descriptor_reference": descriptor_reference,
                "metric": {
                    "units": "contract violations",
                    "threshold": 0,
                    "observed_contract_match": matches,
                },
                "composition_witness": {
                    "campaign": "boot",
                    "transferred_state": "exact retained EFI descriptor bytes and MapKey to minimal kernel entry",
                    "observation_points": [
                        "GetMemoryMap",
                        "invalid MapKey rejection",
                        "ExitBootServices success",
                        "kernel entry reads map checksum",
                    ],
                    "forbidden_calls": "no BootServices/console entry after successful handoff",
                    "scope": "minimal freestanding kernel entry; not a Linux loader or ACPI parser completeness claim",
                },
            }
        )
        observations.append(item)
        reset_image = root / "reset-esp/EFI/BOOT/BOOTAA64.EFI"
        reset_image.parent.mkdir(parents=True)
        reset_object = root / "reset.obj"
        reset_compile = run(
            [
                _tool("clang"),
                "--target=aarch64-unknown-windows",
                "-ffreestanding",
                "-fno-builtin",
                "-fno-stack-protector",
                "-fshort-wchar",
                "-mgeneral-regs-only",
                "-O2",
                "-DRESET_ONLY=1",
                "-c",
                str(source),
                "-o",
                str(reset_object),
            ],
            timeout=20,
        )
        reset_link = None
        if reset_compile.get("outcome") == "passed":
            reset_link = run(
                [
                    _tool("lld-link"),
                    "/subsystem:efi_application",
                    "/entry:efi_main",
                    "/nodefaultlib",
                    "/machine:arm64",
                    "/out:" + str(reset_image),
                    str(reset_object),
                ],
                timeout=20,
            )
        if reset_link is not None and reset_link.get("outcome") == "passed":
            from .migration import reset_firmware

            reset_command = list(target["argv"])
            reset_command[reset_command.index("-drive") + 1] = "if=none,id=esp,format=raw,file=fat:rw:" + str(
                root / "reset-esp"
            )
            reset_result = reset_firmware(reset_command, root)
            reset_result.update(
                {
                    "partition": partition,
                    "ram_mib": ram,
                    "compile": reset_compile,
                    "link": reset_link,
                    "efi_image_sha256": digest(reset_image),
                    "configuration": "edk2-inner-reset-reentry",
                }
            )
            observations.append(reset_result)
        else:
            observations.append(
                {
                    "partition": partition,
                    "outcome": "failed",
                    "reason": "firmware reset fixture compile/link failed",
                    "compile": reset_compile,
                    "link": reset_link,
                    "capabilities": ["H05:reset"],
                }
            )
    result = envelope("H05", observations)
    result["query"] = "UEFI descriptor count/page ownership, status integers and minimal OS handoff lifetime"
    return result


def run_virtual(
    profile: str, path: Path, run: Callable, *, qualification: bool = False, phase: str | None = None
) -> dict:
    if profile == "H05":
        return firmware_handoff(path, run, qualification=qualification, phase=phase)
    if profile == "H08":
        from .replay import run_record_replay

        return run_record_replay(path, run, qualification=qualification, phase=phase)
    if profile == "S15":
        from .migration import run_virtualization

        return run_virtualization(path, run, qualification=qualification, phase=phase)
    if profile in {"H06", "H07"}:
        result = queue_matrix(profile, path, run, qualification=qualification, phase=phase)
        if profile == "H07":
            from .iommu import collect_iommu

            result["observations"].extend(collect_iommu(path, run, qualification=qualification, phase=phase))
            result["remaining_capability_gaps"] = [
                "Bounded virtual IOMMU/IRQ/DMA witnesses require independent native assessment; physical DMA remains excluded"
            ]
        return result
    raise ValueError("unknown fixed virtual hardware profile")
