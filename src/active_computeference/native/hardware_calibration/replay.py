"""Disjoint external-input QEMU record/replay with independent state reference."""

from __future__ import annotations

import re
import socket
import threading
import time
from pathlib import Path
from typing import Callable

from .contracts import PARTITIONS, digest, envelope


def state_exchange(port: int, inputs: bytes, output: dict, label: str) -> None:
    """Wait for the actual initialized guest UART before injecting bytes."""
    deadline = time.monotonic() + 25
    received = bytearray()
    sent = False
    connection = None
    try:
        while time.monotonic() < deadline:
            try:
                connection = socket.create_connection(("127.0.0.1", port), timeout=0.2)
                break
            except OSError:
                time.sleep(0.01)
        if connection is None:
            raise TimeoutError("fixed QEMU serial endpoint did not become ready")
        with connection:
            connection.settimeout(0.2)
            while time.monotonic() < deadline and len(received) < 65536:
                try:
                    data = connection.recv(min(4096, 65536 - len(received)))
                except socket.timeout:
                    continue
                if not data:
                    break
                received.extend(data)
                if not sent and b"AC_REPLAY_READY\n" in received:
                    connection.sendall(inputs)
                    sent = True
            else:
                raise TimeoutError("fixed QEMU serial transcript exceeded time/byte budget")
        output[label] = {
            "stdout": received.decode("ascii", errors="replace"),
            "attempted_input_hex": inputs.hex(),
            "sent_after_ready": sent,
        }
    except (OSError, TimeoutError) as exc:
        output[label] = {
            "stdout": received.decode("ascii", errors="replace"),
            "attempted_input_hex": inputs.hex(),
            "sent_after_ready": sent,
            "error": str(exc),
        }


def state_reference(seed: int, inputs: bytes) -> int:
    if type(seed) is not int or not 0 <= seed <= 0xFFFFFFFF or not 1 <= len(inputs) <= 8:
        raise ValueError("bounded seed/input sequence required")
    state = seed
    for byte in inputs:
        state = (state * 33 + byte) & 0xFFFFFFFF
    return state


def build_state(path: Path, run: Callable, count: int, seed: int) -> tuple[Path, dict]:
    from active_computeference.paths import project_root

    from ..probes import _tool

    assets = project_root() / "lab/native-assets"
    binary = path / "replay-state.elf"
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
            "-DSEED=" + str(seed),
            str(assets / "aarch64_entry.S"),
            str(assets / "hardware-v4/replay_state.c"),
            "-o",
            str(binary),
        ],
        timeout=20,
    )
    return binary, compiled


def run_record_replay(
    path: Path, run: Callable, *, qualification: bool = False, phase: str | None = None
) -> dict:
    from ..references import _command, retained_recording

    observations = []
    for partition, seed, data in zip(
        PARTITIONS,
        (17, 93, 137 if qualification else 211),
        (b"R", b"AB", b"VM4!" if qualification else b"GNN"),
        strict=True,
    ):
        if phase is not None and partition != phase:
            continue
        directory = path / partition
        directory.mkdir()
        binary, compiled = build_state(directory, run, len(data), seed)
        item = {
            "partition": partition,
            "configuration": "qemu-tcg-record-replay-uart-state",
            "input_hex": data.hex(),
            "seed": seed,
            "compile": compiled,
            "capabilities": [
                "H08:pinned-qemu-machine",
                "H08:admitted-devices",
                "H08:recorded-external-inputs",
                "H08:deterministic-replay",
            ],
            "native_clauses": [
                {
                    "url": "https://www.qemu.org/docs/master/system/replay.html",
                    "clause": "record/replay of external inputs under icount; deterministic machine/device configuration",
                }
            ],
        }
        if compiled.get("outcome") != "passed":
            item.update({"outcome": "failed", "reason": "record/replay state fixture compile failed"})
            observations.append(item)
            continue
        recording = directory / "recording.bin"
        transcripts, receipts = {}, {}
        changed = bytes(value ^ 0x20 for value in data)
        for mode, inputs in (("record", data), ("replay", changed), ("live-control", changed)):
            with socket.socket() as endpoint:
                endpoint.bind(("127.0.0.1", 0))
                port = endpoint.getsockname()[1]
            collector = threading.Thread(
                target=state_exchange, args=(port, inputs, transcripts, mode), daemon=True
            )
            collector.start()
            command = _command(binary, serial="chardev:uart") + [
                "-chardev",
                f"socket,id=uart,host=127.0.0.1,port={port},server=on,wait=on",
            ]
            if mode != "live-control":
                command += ["-icount", f"shift=3,rr={mode},rrfile={recording}"]
            receipts[mode] = run(command, timeout=25)
            collector.join(timeout=6)
            if collector.is_alive():
                transcripts[mode] = {"error": "serial collector exceeded its fixed deadline"}
        expected = state_reference(seed, data)
        live_expected = state_reference(seed, changed)
        states = {}
        for name, transcript in transcripts.items():
            values = re.findall(r"(?m)^AC_STATE_AFTER=([0-9a-f]{16})$", transcript.get("stdout", ""))
            states[name] = int(values[0], 16) if len(values) == 1 else None
        matches = (
            states.get("record") == states.get("replay") == expected
            and states.get("live-control") == live_expected != expected
        )
        matches = (
            matches
            and transcripts.get("record", {}).get("stdout") == transcripts.get("replay", {}).get("stdout")
            and all(receipt.get("outcome") == "passed" for receipt in receipts.values())
        )
        item.update(
            {
                "elf_sha256": digest(binary),
                "raw_receipts": receipts,
                "serial_transcripts": transcripts,
                "recording": retained_recording(recording),
                "actual_observables": {
                    name: None if value is None else str(value) for name, value in states.items()
                },
                "reference_values": {
                    "record": str(expected),
                    "replay": str(expected),
                    "live-control": str(live_expected),
                },
                "oracle": {
                    "role": "independent exact integer recurrence over prespecified external input bytes",
                    "source": "state_reference: uint32(state*33+byte), distinct from native C/QEMU implementation",
                },
                "negative_control": {
                    "intervention": "attempt changed live bytes during replay and run changed bytes without replay",
                    "replay_ignores_changed_live_input": states.get("replay") == expected,
                    "unrecorded_live_control_changes_state": states.get("live-control")
                    == live_expected
                    != expected,
                },
                "outcome": "completed" if matches else "failed",
                "machine": "virt-8.2,gic-version=3,dtb-randomness=off",
                "admitted_devices": ["cortex-a53 TCG vCPU", "128MiB RAM", "PL011 UART", "GICv3", "PSCI"],
                "scope": "three bounded UART input/state workloads; arbitrary guest OS/device replay remains outside scope",
            }
        )
        observations.append(item)
    result = envelope("H08", observations)
    result["query"] = "exact recorded/replayed/live-control uint32 guest state and external UART transcript"
    return result
