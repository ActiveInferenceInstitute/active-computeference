"""Actual EDK2→Linux EFI-stub handoff with native topology/ownership exports."""

from __future__ import annotations

import gzip
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable

from .contracts import PARTITIONS, digest


def linux_boot_observations(text: str) -> dict:
    if not isinstance(text, str) or len(text) > 4 * 1024 * 1024:
        raise ValueError("Linux boot transcript exceeds its complete bounded text contract")
    text = text.replace("\r\n", "\n")
    cpu_matches = re.findall(r"(?m)^AC_LINUX_CPU_ONLINE=([0-9,-]+)\r?$", text)
    if len(cpu_matches) != 1:
        raise ValueError("exact Linux CPU topology observation is absent")
    cpus = set()
    for item in cpu_matches[0].split(","):
        if "-" in item:
            first, last = map(int, item.split("-"))
            if first > last or last > 64:
                raise ValueError("Linux CPU range is invalid or unbounded")
            cpus.update(range(first, last + 1))
        else:
            number = int(item)
            if number > 64:
                raise ValueError("Linux CPU index is unbounded")
            cpus.add(number)
    if not cpus or min(cpus) != 0:
        raise ValueError("declared QEMU topology starts at CPU0")
    records = re.findall(r"(?m)^AC_LINUX_EFI_MAP_RECORD=([^\r\n]+)\r?$", text)
    if len(records) > 4096:
        raise ValueError("Linux EFI map exceeds its bounded descriptor budget")
    descriptors = []
    for record in records:
        fields = record.rstrip(":").split(":")
        if len(fields) != 4 or any(not re.fullmatch(r"(?:0x[0-9a-fA-F]+|[0-9]+)", field) for field in fields):
            raise ValueError("Linux EFI map fields are not exact integers")
        values = [int(field, 16 if field.startswith("0x") else 10) for field in fields]
        kind, address, pages, attributes = values
        if (
            kind > 15
            or any(value >= 1 << 64 for value in values)
            or address % 4096
            or pages == 0
            or address + pages * 4096 > 1 << 64
        ):
            raise ValueError("Linux EFI map violates exact uint64 page/range/type bounds")
        descriptors.append([kind, address, pages, attributes])
    ordered = sorted(descriptors, key=lambda record: record[1])
    if any(previous[1] + previous[2] * 4096 > current[1] for previous, current in zip(ordered, ordered[1:])):
        raise ValueError("Linux EFI descriptors overlap")

    def section(name: str) -> str | None:
        begin, end = f"AC_LINUX_{name}_BEGIN\n", f"AC_LINUX_{name}_END"
        if text.count(begin) != 1 or text.count(end) != 1:
            return None
        return text.split(begin, 1)[1].split(end, 1)[0]

    iomem = section("IOMEM")
    debug_map = []
    for start, end, kind, flags in re.findall(
        r"(?m)^\[\s*[0-9.]+\] efi:\s+0x([0-9a-f]{8,16})-0x([0-9a-f]{8,16}) \[([^|]+)\|([^\]]*)\]$",
        text,
    ):
        first, last = int(start, 16), int(end, 16)
        if first % 4096 or (last + 1) % 4096 or first > last:
            raise ValueError("Linux EFI debug range violates exact page boundaries")
        debug_map.append(
            {
                "start_uint64": str(first),
                "end_inclusive_uint64": str(last),
                "type_name": kind.strip(),
                "attributes_rendered": flags,
                "runtime": "RUN" in flags.split("|"),
            }
        )
    if len(debug_map) > 4096:
        raise ValueError("Linux EFI debug map exceeds descriptor budget")
    return {
        "cpu_online": sorted(cpus),
        "enabled_cpu_count": len(cpus),
        "efi_sysfs": text.count("AC_LINUX_EFI_SYSFS=1") == 1,
        "efi_map_descriptors_uint64": [[str(value) for value in record] for record in descriptors],
        "efi_map_descriptor_count": len(descriptors),
        "efi_debug_descriptors": debug_map,
        "efi_systab": section("EFI_SYSTAB"),
        "iomem_raw": iomem,
        "iomem_regions": [
            {"start_uint64": str(int(start, 16)), "end_inclusive_uint64": str(int(end, 16)), "owner": owner}
            for start, end, owner in re.findall(
                r"(?m)^\s*([0-9a-f]{8,16})-([0-9a-f]{8,16}) : ([^\n]+)$", iomem or ""
            )
        ],
        "complete": text.count("AC_LINUX_EFI_COMPLETE=1") == 1,
    }


def ownership_reference(observations: dict, ram_mib: int) -> dict:
    """Independent interval correspondence; never infer an absent EFI map."""
    if type(ram_mib) is not int or not 128 <= ram_mib <= 4096:
        raise ValueError("bounded virtual RAM configuration required")
    start, end = 0x40000000, 0x40000000 + ram_mib * 1024 * 1024
    descriptors = observations.get("efi_debug_descriptors", [])
    ram = sorted(
        (int(item["start_uint64"]), int(item["end_inclusive_uint64"]) + 1, item)
        for item in descriptors
        if start <= int(item["start_uint64"]) < end
    )
    failures = []
    if not ram or ram[0][0] != start or ram[-1][1] != end:
        failures.append("EFI descriptors do not cover declared RAM bounds")
    if any(a[1] != b[0] for a, b in zip(ram, ram[1:])):
        failures.append("EFI descriptors contain a RAM gap or overlap")
    if any(last > end for first, last, item in ram):
        failures.append("EFI RAM range exceeds declared boundary")
    system = [
        (int(item["start_uint64"]), int(item["end_inclusive_uint64"]) + 1)
        for item in observations.get("iomem_regions", [])
        if item["owner"] == "System RAM"
    ]
    reserved = [
        (int(item["start_uint64"]), int(item["end_inclusive_uint64"]) + 1)
        for item in observations.get("iomem_regions", [])
        if item["owner"] == "reserved"
    ]
    runtime = [(first, last) for first, last, item in ram if item["runtime"]]
    if not system or not runtime:
        failures.append("native System RAM or runtime ownership observations absent")
    for first, last in runtime:
        if any(first < top and base < last for base, top in system):
            failures.append("EFI runtime range overlaps Linux System RAM")
        if not any(base <= first and last <= top for base, top in reserved):
            failures.append("EFI runtime range lacks Linux reserved ownership")
    return {
        "outcome": "completed" if not failures else "failed",
        "reference_failures": failures,
        "declared_ram_start_uint64": str(start),
        "declared_ram_end_exclusive_uint64": str(end),
        "efi_ram_descriptor_count": len(ram),
        "efi_runtime_ram_bytes": str(sum(last - first for first, last in runtime)),
        "linux_system_ram_bytes": str(sum(last - first for first, last in system)),
        "oracle_role": "independent Python exact interval arithmetic over retained EFI-debug and /proc/iomem native ranges",
        "limits": "EFI-rendered attribute names remain symbolic; absent full numeric attribute masks are not reconstructed",
    }


def collect_linux_boot(
    path: Path, run: Callable, *, qualification: bool = False, phase: str | None = None
) -> list[dict]:
    from active_computeference.paths import project_root

    from ..kernel_fixture import prepare_fixture
    from ..probes import _tool

    cache = path / "kernel-cache"
    cache.mkdir(mode=0o700)
    fixture = prepare_fixture(cache)
    (path / "kernel-fixture-identity.json").write_text(json.dumps(fixture, indent=2) + "\n")
    assets = project_root() / "lab/native-assets/hardware-v4"
    tree = path / "efi-rootfs"
    (tree / "bin").mkdir(parents=True)
    for directory in ("dev", "proc", "sys", "tmp"):
        (tree / directory).mkdir()
    shutil.copyfile("/usr/bin/busybox", tree / "bin/busybox")
    (tree / "bin/busybox").chmod(0o755)
    shutil.copyfile(assets / "linux_efi_init", tree / "init")
    (tree / "init").chmod(0o755)
    names = ["."] + sorted(str(file.relative_to(tree)) for file in tree.rglob("*"))
    archive = path / "efi-initramfs.cpio"
    with archive.open("xb") as output:
        built = subprocess.run(
            [_tool("cpio"), "--null", "-o", "-H", "newc", "--owner=0:0", "--reproducible"],
            input=("\0".join(names) + "\0").encode(),
            stdout=output,
            stderr=subprocess.PIPE,
            cwd=tree,
            timeout=10,
        )
    if built.returncode:
        raise RuntimeError("minimal EFI Linux initramfs build failed")
    initramfs = path / "efi-initramfs.cpio.gz"
    with (
        archive.open("rb") as source,
        initramfs.open("xb") as target,
        gzip.GzipFile(filename="", fileobj=target, mode="wb", mtime=0) as compressed,
    ):
        shutil.copyfileobj(source, compressed)
    observations = []
    for partition, ram, cpus in zip(
        PARTITIONS, (512, 640, 896 if qualification else 768), (1, 2, 3 if qualification else 4), strict=True
    ):
        if phase is not None and partition != phase:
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
                "/usr/share/qemu-efi-aarch64/QEMU_EFI.fd",
                "-kernel",
                fixture["kernel"],
                "-initrd",
                str(initramfs),
                "-append",
                "console=ttyAMA0 earlycon=pl011,0x09000000 rdinit=/init panic=-1 nokaslr efi=debug loglevel=8",
            ],
            timeout=70,
        )
        item = {
            "partition": partition,
            "configuration": "edk2-linux-efi-stub-handoff",
            "target": target,
            "kernel_sha256": fixture["kernel_sha256"],
            "kernel_fixture_manifest": str(path / "kernel-fixture-identity.json"),
            "initramfs_sha256": digest(initramfs),
            "init_source_sha256": digest(assets / "linux_efi_init"),
            "ram_mib": ram,
            "cpu_count": cpus,
            "capabilities": ["H05:qemu-edk2-boot", "H05:topology", "H05:memory-map", "H05:service-lifetime"],
            "native_clauses": [
                {
                    "url": "https://www.kernel.org/doc/html/latest/admin-guide/efi-stub.html",
                    "clause": "Arm64 Image EFI stub entered through UEFI firmware; runtime map retained in LinuxEFI interfaces",
                }
            ],
            "oracle": {
                "role": "independent actualLinuxsysfs/proc topology andEFI-ownership reader comparedwithdeclaredQEMUconfiguration",
                "source": "LinuxEFI kernel and bootlogs versusQEMUSMP/EDK2 identity; nouseofminimalstubverdict",
            },
        }
        try:
            actual = linux_boot_observations(target.get("stdout", ""))
            ownership = ownership_reference(actual, ram)
            matched = (
                target.get("outcome") == "passed"
                and actual["complete"]
                and actual["efi_sysfs"]
                and actual["enabled_cpu_count"] == cpus
                and ownership["outcome"] == "completed"
            )
            item.update(
                {
                    "outcome": "completed" if matched else "failed",
                    "actual_observables": actual,
                    "reference_values": {"enabled_cpu_count": cpus, "efi_sysfs": True},
                    "memory_ownership_reference": ownership,
                    "composition_witness": {
                        "campaign": "boot",
                        "transferred_state": "EDK2 firmware→LinuxEFI stub→Linux kernel→PID1, nativeSMP/EFI map/sysfs retained",
                        "memory_map_availability": "full numeric sysfs descriptors"
                        if actual["efi_map_descriptor_count"]
                        else "kernel-consumed EFI debug ranges/types plus Linux iomem ownership; full numeric attributes unavailable",
                    },
                }
            )
        except ValueError as exc:
            item.update({"outcome": "inconclusive", "reason": str(exc)})
        observations.append(item)
    return observations
