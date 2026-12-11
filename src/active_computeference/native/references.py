"""Source-bound native QEMU firmware, Virtio, replay and KVM reference probes.

Every execution requires the dedicated lab guest. Runtime QEMU/compiler/firmware
identities and raw command observations accompany the narrow checked properties.
These assets do not turn a successful smoke fixture into layer qualification.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
import socket
import threading
import time
from pathlib import Path
from typing import Any, Callable

from active_computeference.paths import project_root

MACHINE = "virt-8.2"
_ASSETS = frozenset(
    {
        "aarch64_entry.S",
        "aarch64.ld",
        "aarch64_common.h",
        "virtio_rng.c",
        "replay_uart.c",
        "kvm_boot.c",
        "uefi_memory_map.c",
    }
)


def _unavailable(reason: str) -> None:
    # Late import avoids a cycle when probes.py registers these implementations.
    from .probes import ProbeUnavailable

    raise ProbeUnavailable(reason)


def _guest() -> None:
    from active_computeference.lab import is_guest

    if not is_guest():
        _unavailable("native reference execution requires the dedicated Linux lab VM")


def reference_asset_manifest() -> dict[str, Any]:
    """Validate the exact local source set without running a compiler or guest."""
    root = project_root() / "lab/native-assets"
    try:
        raw = (root / "manifest.json").read_bytes()
        document = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("native reference asset manifest is unavailable or malformed") from exc
    entries = document.get("files")
    if not isinstance(entries, dict) or set(entries) != _ASSETS or document.get("machine") != MACHINE:
        raise ValueError("native reference asset set/machine differs from the admitted configuration")
    for name, expected in entries.items():
        path = root / name
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise ValueError("invalid native source SHA-256")
        if (
            path.is_symlink()
            or not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != expected
        ):
            raise ValueError(f"native source asset hash/identity mismatch: {name}")
    return {**document, "manifest_sha256": hashlib.sha256(raw).hexdigest(), "asset_root": str(root)}


def _tool(name: str) -> str:
    value = shutil.which(name)
    if value is None:
        _unavailable(f"required native reference tool is unavailable: {name}")
    return value  # type: ignore[return-value]


def _check(label: str, passed: bool) -> dict[str, Any]:
    return {"assertion": label, "passed": bool(passed)}


def _identity(run: Callable, manifest: dict) -> dict:
    qemu = _tool("qemu-system-aarch64")
    identity = run([qemu, "--version"], timeout=5)
    compiler = run([_tool("clang"), "--version"], timeout=5)
    return {
        "machine": MACHINE,
        "qemu_version": identity.get("stdout", "").strip(),
        "compiler_version": compiler.get("stdout", "").strip(),
        "asset_manifest_sha256": manifest["manifest_sha256"],
        "source_assets": manifest["files"],
        "configuration_limit": "versioned virtual machine; runtime binary identity is recorded, not physical silicon",
    }


def _build(path: Path, run: Callable, filename: str) -> tuple[Path, dict, dict]:
    _guest()
    if filename not in {"virtio_rng.c", "replay_uart.c", "kvm_boot.c"}:
        raise ValueError("unknown bare-metal reference workload")
    manifest = reference_asset_manifest()
    assets = Path(manifest["asset_root"])
    image = path / (Path(filename).stem + ".elf")
    result = run(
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
            str(assets / "aarch64_entry.S"),
            str(assets / filename),
            "-o",
            str(image),
        ],
        timeout=20,
    )
    return image, manifest, result


def _command(image: Path, *, acceleration: str = "tcg", serial: str = "stdio") -> list[str]:
    if acceleration not in {"tcg", "kvm"}:
        raise ValueError("only explicit TCG or KVM acceleration is admitted")
    return [
        _tool("qemu-system-aarch64"),
        "-machine",
        MACHINE + ",gic-version=3,dtb-randomness=off",
        "-accel",
        "tcg,thread=single" if acceleration == "tcg" else "kvm",
        "-cpu",
        "cortex-a53" if acceleration == "tcg" else "host",
        "-m",
        "128M",
        "-smp",
        "1",
        "-display",
        "none",
        "-monitor",
        "none",
        "-net",
        "none",
        "-serial",
        serial,
        "-kernel",
        str(image),
    ]


def probe_virtio_mmio(path: Path, run: Callable) -> dict[str, Any]:
    """Submit one modern Virtio entropy DMA descriptor and observe reset/ACK."""
    _guest()
    image, manifest, compiled = _build(path, run, "virtio_rng.c")
    if compiled.get("outcome") != "passed":
        return {
            "assertions": [_check("independent Virtio bare-metal workload compiles", False)],
            "scope": "native toolchain admission",
        }
    command = _command(image) + [
        "-global",
        "virtio-mmio.force-legacy=false",
        "-object",
        "rng-random,id=entropy,filename=/dev/urandom",
        "-device",
        "virtio-rng-device,rng=entropy,max-bytes=64,period=1000",
    ]
    result = run(command, timeout=25)
    output = result.get("stdout", "")
    return {
        "assertions": [
            _check(
                "native modern Virtio MMIO feature negotiation and queue submission complete",
                result.get("outcome") == "passed" and "AC_NATIVE_PASS=virtio_rng" in output,
            ),
            _check(
                "device writes one exact 16-byte used descriptor into guest memory",
                "AC_VIRTIO_DMA_LENGTH=00000010" in output
                and re.search(r"AC_VIRTIO_ENTROPY=[0-9a-f]{32}", output) is not None,
            ),
            _check(
                "used-buffer interrupt status is observed and acknowledged", "AC_VIRTIO_IRQ_ACK=1" in output
            ),
            _check(
                "whole-device reset clears status, queue-ready and interrupt state",
                "AC_VIRTIO_RESET=1" in output,
            ),
        ],
        "measurements": {
            "raw_guest_output": output,
            "workload_sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
        },
        "reference_identity": _identity(run, manifest),
        "scope": "one actual QEMU modern Virtio-MMIO entropy queue lifecycle; polling observes interrupt status, not GIC handler delivery, physical DMA timing, coherency or IOMMU isolation",
        "target_kind": "emulated",
        "evidence_plane": "semantic-test",
    }


def probe_firmware(path: Path, run: Callable) -> dict[str, Any]:
    """Boot an actual PE32+ UEFI application and call firmware GetMemoryMap."""
    _guest()
    manifest = reference_asset_manifest()
    assets = Path(manifest["asset_root"])
    firmware = Path("/usr/share/qemu-efi-aarch64/QEMU_EFI.fd")
    if not firmware.is_file() or firmware.is_symlink():
        _unavailable("the admitted qemu-efi-aarch64/QEMU_EFI.fd firmware is unavailable")
    esp = path / "esp/EFI/BOOT"
    esp.mkdir(parents=True, exist_ok=False)
    object_file = path / "uefi_memory_map.obj"
    image = esp / "BOOTAA64.EFI"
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
            str(assets / "uefi_memory_map.c"),
            "-o",
            str(object_file),
        ],
        timeout=20,
    )
    if compiled.get("outcome") != "passed":
        return {
            "assertions": [_check("native UEFI application compiles", False)],
            "scope": "firmware application toolchain admission",
        }
    linked = run(
        [
            _tool("lld-link"),
            "/subsystem:efi_application",
            "/entry:efi_main",
            "/nodefaultlib",
            "/machine:arm64",
            "/out:" + str(image),
            str(object_file),
        ],
        timeout=20,
    )
    if linked.get("outcome") != "passed":
        return {
            "assertions": [_check("native PE32+ UEFI image links", False)],
            "scope": "firmware PE toolchain admission",
        }
    command = [
        _tool("qemu-system-aarch64"),
        "-machine",
        MACHINE + ",gic-version=3",
        "-accel",
        "tcg,thread=single",
        "-cpu",
        "cortex-a53",
        "-m",
        "256M",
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
        "-bios",
        str(firmware),
        "-drive",
        "if=none,id=esp,format=raw,file=fat:rw:" + str(path / "esp"),
        "-device",
        "virtio-blk-device,drive=esp",
    ]
    result = run(command, timeout=60)
    output = result.get("stdout", "")
    return {
        "assertions": [
            _check(
                "selected EDK2 firmware boots the independent UEFI application",
                "AC_UEFI_APPLICATION_BOOT=1" in output,
            ),
            _check(
                "UEFI GetMemoryMap returns aligned version-1 memory descriptors",
                "AC_UEFI_MEMORY_MAP=1" in output,
            ),
            _check(
                "firmware memory-map observation reports descriptor count and conventional pages",
                re.search(r"AC_UEFI_DESCRIPTOR_COUNT=0x[0-9a-f]{16}", output) is not None
                and re.search(r"AC_UEFI_CONVENTIONAL_PAGES=0x[0-9a-f]{16}", output) is not None,
            ),
            _check(
                "UEFI shutdown completes through actual Runtime Services", result.get("outcome") == "passed"
            ),
        ],
        "measurements": {
            "raw_guest_output": output,
            "firmware_sha256": hashlib.sha256(firmware.read_bytes()).hexdigest(),
            "efi_application_sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
        },
        "reference_identity": _identity(run, manifest),
        "scope": "selected EDK2 virtual firmware application load, system-table signature, GetMemoryMap and shutdown; no secure boot, ExitBootServices handoff, ACPI/Devicetree completeness or physical firmware claim",
        "target_kind": "emulated",
        "evidence_plane": "semantic-test",
    }


def _serial_exchange(port: int, byte: bytes, output: dict, label: str) -> None:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        try:
            connection = socket.create_connection(("127.0.0.1", port), timeout=0.2)
            break
        except OSError:
            time.sleep(0.02)
    else:
        output[label] = {"error": "QEMU serial endpoint did not become available", "stdout": ""}
        return
    body = bytearray()
    try:
        with connection:
            connection.settimeout(5)
            connection.sendall(byte)
            while len(body) < 65536:
                chunk = connection.recv(min(4096, 65536 - len(body)))
                if not chunk:
                    break
                body.extend(chunk)
        output[label] = {"stdout": body.decode("ascii", errors="replace"), "attempted_input_hex": byte.hex()}
    except OSError as exc:
        output[label] = {
            "error": str(exc),
            "stdout": body.decode("ascii", errors="replace"),
            "attempted_input_hex": byte.hex(),
        }


def retained_recording(path: Path, limit: int = 1024 * 1024) -> dict:
    """Carry exact bounded recording bytes through successful scratch cleanup."""
    if path.is_symlink() or not path.is_file():
        return {"status": "unavailable", "reason": "recording is not a regular file", "bytes": 0}
    size = path.stat().st_size
    if size > limit:
        return {
            "status": "unavailable",
            "reason": "recording exceeds the retained-payload budget",
            "bytes": size,
        }
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        return {
            "status": "unavailable",
            "reason": "recording grew beyond its retained-payload budget",
            "bytes": len(raw),
        }
    return {
        "status": "retained",
        "encoding": "base64",
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "payload": base64.b64encode(raw).decode("ascii"),
    }


def probe_replay(path: Path, run: Callable) -> dict[str, Any]:
    """Replay one recorded serial byte while attempting a different live byte."""
    _guest()
    image, manifest, compiled = _build(path, run, "replay_uart.c")
    if compiled.get("outcome") != "passed":
        return {
            "assertions": [_check("record/replay bare-metal workload compiles", False)],
            "scope": "native toolchain admission",
        }
    replay_log = path / "qemu-recording.bin"
    transcripts: dict[str, dict] = {}
    outcomes = {}
    for mode, input_byte in (("record", b"R"), ("replay", b"X")):
        if mode == "replay" and (not replay_log.is_file() or replay_log.stat().st_size == 0):
            outcomes[mode] = "unavailable"
            break
        with socket.socket() as selected:
            selected.bind(("127.0.0.1", 0))
            port = selected.getsockname()[1]
        collector = threading.Thread(
            target=_serial_exchange, args=(port, input_byte, transcripts, mode), daemon=True
        )
        collector.start()
        command = _command(image, serial="chardev:uart") + [
            "-chardev",
            f"socket,id=uart,host=127.0.0.1,port={port},server=on,wait=on",
            "-icount",
            f"shift=3,rr={mode},rrfile={replay_log}",
        ]
        result = run(command, timeout=25)
        outcomes[mode] = result.get("outcome")
        collector.join(timeout=6)
        if collector.is_alive():
            transcripts[mode] = {"stdout": "", "error": "serial collector exceeded its budget"}
        (path / f"{mode}-serial.json").write_text(json.dumps(transcripts.get(mode, {}), sort_keys=True))
    recorded = transcripts.get("record", {}).get("stdout", "")
    replayed = transcripts.get("replay", {}).get("stdout", "")
    recording = retained_recording(replay_log)
    return {
        "assertions": [
            _check(
                "QEMU recording produces a nonempty retained nondeterminism log",
                recording["status"] == "retained"
                and recording["bytes"] > 0
                and outcomes.get("record") == "passed",
            ),
            _check(
                "recorded guest consumes live byte 0x52",
                "AC_REPLAY_BYTE=52" in recorded and "AC_NATIVE_PASS=replay_uart" in recorded,
            ),
            _check(
                "QEMU replay consumes recorded byte 0x52 despite attempted live byte 0x58",
                outcomes.get("replay") == "passed"
                and "AC_REPLAY_BYTE=52" in replayed
                and "AC_REPLAY_BYTE=58" not in replayed,
            ),
            _check(
                "record and replay produce identical actual guest UART transcripts",
                bool(recorded) and recorded == replayed,
            ),
        ],
        "measurements": {
            "serial_transcripts": transcripts,
            "outcomes": outcomes,
            "replay_log_sha256": recording.get("sha256"),
            "replay_log_bytes": recording["bytes"],
            "retained_recording": recording,
        },
        "reference_identity": _identity(run, manifest),
        "scope": "one real AArch64 QEMU TCG record/replay external-UART-input fixture; does not establish replay of arbitrary devices, guest OS workloads or cycle accuracy",
        "target_kind": "emulated",
        "evidence_plane": "semantic-test",
    }


def probe_nested_kvm(path: Path, run: Callable) -> dict[str, Any]:
    """Require an actual nested KVM vCPU/guest boot, rather than device presence."""
    _guest()
    import fcntl
    import os
    import platform

    if platform.machine() not in {"aarch64", "arm64"}:
        _unavailable("the pinned nested KVM reference workload requires an AArch64 lab guest")
    try:
        descriptor = os.open("/dev/kvm", os.O_RDWR | os.O_CLOEXEC)
    except OSError as exc:
        _unavailable(f"dedicated guest cannot open KVM: {exc.strerror}")
    try:
        api_version = fcntl.ioctl(descriptor, 0xAE00, 0)
    finally:
        os.close(descriptor)
    if api_version != 12:
        _unavailable(f"unsupported KVM API version: {api_version}")
    image, manifest, compiled = _build(path, run, "kvm_boot.c")
    if compiled.get("outcome") != "passed":
        return {
            "assertions": [_check("nested KVM guest workload compiles", False)],
            "scope": "native toolchain admission",
        }
    result = run(_command(image, acceleration="kvm"), timeout=20)
    output = result.get("stdout", "")
    return {
        "assertions": [
            _check("nested KVM API reports supported version 12", api_version == 12),
            _check(
                "a real KVM vCPU executes the inner guest arithmetic/UART fixture and shuts down",
                result.get("outcome") == "passed"
                and "AC_KVM_GUEST_BOOT=1" in output
                and "AC_NATIVE_PASS=kvm_boot" in output,
            ),
        ],
        "measurements": {
            "kvm_api_version": api_version,
            "raw_guest_output": output,
            "workload_sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
        },
        "reference_identity": _identity(run, manifest),
        "scope": "one actual nested AArch64 KVM vCPU boot, integer wrap, UART and PSCI exit; no migration, isolation proof, guest Linux or performance calibration claim",
        "target_kind": "virtual",
        "evidence_plane": "semantic-test",
    }
