"""Fixed QMP migration with exact stopped CPU/RAM and guest-state witnesses."""

from __future__ import annotations

import json
import os
import re
import signal
import socket
import subprocess
import time
from pathlib import Path
from typing import Callable

from .contracts import PARTITIONS, digest, envelope
from .replay import build_state, state_reference


class QMP:
    """Bounded synchronous QMP; only fixed operations are used by this module."""

    def __init__(self, path: Path):
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.socket.settimeout(3)
        deadline = time.monotonic() + 5
        while True:
            try:
                self.socket.connect(str(path))
                break
            except (FileNotFoundError, ConnectionRefusedError):
                if time.monotonic() >= deadline:
                    self.socket.close()
                    raise TimeoutError("fixed QMP endpoint did not become ready")
                time.sleep(0.01)
        self.stream = self.socket.makefile("rwb", buffering=0)
        self.transcript = []
        self.counter = 0
        greeting = self.read()
        if "QMP" not in greeting:
            raise ValueError("QMP greeting is absent")
        self.call("qmp_capabilities")

    def read(self) -> dict:
        raw = self.stream.readline(65537)
        if not raw.endswith(b"\n") or len(raw) > 65536:
            raise ValueError("QMP reply exceeds bounded complete-line contract")
        item = json.loads(raw)
        if not isinstance(item, dict):
            raise ValueError("QMP replies must be objects")
        self.transcript.append({"direction": "reply", "document": item})
        return item

    def call(self, operation: str, arguments: dict | None = None):
        allowed = {
            "qmp_capabilities",
            "query-status",
            "query-migrate",
            "query-cpus-fast",
            "human-monitor-command",
            "pmemsave",
            "stop",
            "cont",
            "migrate",
            "system_reset",
            "quit",
        }
        if operation not in allowed:
            raise ValueError("QMP operation is not in the fixed hardware campaign set")
        self.counter += 1
        request = {"execute": operation, "id": self.counter}
        if arguments is not None:
            request["arguments"] = arguments
        self.transcript.append({"direction": "request", "document": request})
        self.stream.write(json.dumps(request).encode() + b"\n")
        for _ in range(64):
            response = self.read()
            if response.get("id") == self.counter:
                if "error" in response:
                    raise RuntimeError("QMP rejected fixed operation: " + str(response["error"]))
                return response.get("return")
        raise ValueError("QMP event stream exhausted response budget")

    def close(self):
        self.stream.close()
        self.socket.close()


def _wait_marker(
    path: Path, marker: str, process: subprocess.Popen, seconds: float = 8, count: int = 1
) -> str:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if path.is_file() and path.stat().st_size <= 65536:
            text = path.read_text(errors="replace")
            if text.count(marker) >= count:
                return text
        if process.poll() is not None:
            break
        time.sleep(0.01)
    raise TimeoutError("bounded guest UART marker did not arrive: " + marker)


def reset_firmware(command: list[str], directory: Path) -> dict:
    """Reset only the disposable inner QEMU, then witness firmware app re-entry."""
    from active_computeference.lab import is_guest

    if not is_guest():
        raise RuntimeError("firmware reset requires the dedicated guest")
    import tempfile

    transcript = []
    with tempfile.TemporaryDirectory(prefix="ac-fw-qmp-") as endpoint:
        socket_path = Path(endpoint) / "monitor"
        argv = [*command, "-qmp", "unix:" + str(socket_path) + ",server=on,wait=off"]
        uart, stderr = directory / "reset.uart", directory / "reset.stderr"
        with uart.open("xb") as output, stderr.open("xb") as errors:
            process = subprocess.Popen(
                argv, stdin=subprocess.DEVNULL, stdout=output, stderr=errors, start_new_session=True
            )
            monitor = None
            try:
                monitor = QMP(socket_path)
                _wait_marker(uart, "AC_RESET_READY=1", process, seconds=30)
                monitor.call("system_reset")
                text = _wait_marker(uart, "AC_RESET_READY=1", process, seconds=30, count=2)
                observed = text.count("AC_RESET_READY=1")
                result = {
                    "outcome": "completed" if observed == 2 else "failed",
                    "actual_observables": {"firmware_application_entries": str(observed)},
                    "reference_values": {"firmware_application_entries": "2"},
                    "oracle": {
                        "role": "independent external reset receipt and counted firmware re-entry UART events",
                        "source": "one initial boot plus one fixedQMP system_reset intervention",
                    },
                    "command": argv,
                    "capabilities": ["H05:reset"],
                    "native_clauses": [
                        {
                            "url": "https://www.qemu.org/docs/master/interop/qemu-qmp-ref.html",
                            "clause": "system_reset: reset guest machine; RESET event and firmware reboot correspondence",
                        }
                    ],
                }
            except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
                result = {
                    "outcome": "failed",
                    "reason": f"{type(exc).__name__}: {exc}",
                    "capabilities": ["H05:reset"],
                }
            finally:
                if monitor is not None:
                    transcript = monitor.transcript
                    monitor.close()
                _stop(process)
        result.update(
            {
                "qmp_transcript": transcript,
                "uart_sha256": digest(uart),
                "stderr_sha256": digest(stderr),
                "raw_uart": uart.read_text(errors="replace"),
                "scope": "one actual disposable inner-machine reset and EDK2 application re-entry; no outerVM reset or physical reset-line claim",
            }
        )
        return result


def _stop(process: subprocess.Popen) -> None:
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=2)


def migration_case(directory: Path, run: Callable, *, seed: int, inputs: bytes) -> dict:
    from ..probes import _tool
    from ..references import _command

    binary, compiled = build_state(directory, run, len(inputs), seed)
    result = {
        "compile": compiled,
        "seed": seed,
        "input_hex": inputs.hex(),
        "reference_values": {"state_before": str(seed), "state_after": str(state_reference(seed, inputs))},
        "configuration": "tcg-unix-live-migration-paused-state",
        "native_clauses": [
            {
                "url": "https://www.qemu.org/docs/master/devel/migration/main.html",
                "clause": "machine RAM/device/CPU migration stream and stopped-source state correspondence",
            }
        ],
        "capabilities": [
            "S15:outer-vm-identity",
            "S15:capability-admission",
            "S15:guest-state",
            "S15:migration-checkpoint-scope",
        ],
    }
    if compiled.get("outcome") != "passed":
        return {**result, "outcome": "failed", "reason": "migration guest state fixture failed to compile"}
    symbols = run([_tool("llvm-nm"), "-n", str(binary)], timeout=5)
    matches = re.findall(r"(?m)^([0-9a-f]+) [A-Za-z] ac_state$", symbols.get("stdout", ""))
    if len(matches) != 1:
        return {
            **result,
            "outcome": "inconclusive",
            "reason": "unique exact native state symbol is unavailable",
            "symbols": symbols,
        }
    address = int(matches[0], 16)
    # Unix path lengths are bounded independently of caller's long archive path.
    import tempfile

    processes, monitors = [], []
    with tempfile.TemporaryDirectory(prefix="ac-hw-qmp-") as endpoints:
        endpoint = Path(endpoints)
        source_uart, destination_uart = directory / "source.uart", directory / "destination.uart"
        source_err, destination_err = directory / "source.stderr", directory / "destination.stderr"
        with (
            source_uart.open("xb") as so,
            source_err.open("xb") as se,
            destination_uart.open("xb") as do,
            destination_err.open("xb") as de,
        ):
            source_command = _command(binary) + [
                "-qmp",
                "unix:" + str(endpoint / "source") + ",server=on,wait=off",
            ]
            target_command = _command(binary) + [
                "-qmp",
                "unix:" + str(endpoint / "destination") + ",server=on,wait=off",
                "-incoming",
                "unix:" + str(endpoint / "migration"),
                "-S",
            ]
            result["commands"] = [source_command, target_command]
            try:
                source = subprocess.Popen(
                    source_command, stdin=subprocess.PIPE, stdout=so, stderr=se, start_new_session=True
                )
                processes.append(source)
                source_qmp = QMP(endpoint / "source")
                monitors.append(source_qmp)
                _wait_marker(source_uart, "AC_REPLAY_READY", source)
                source_qmp.call("stop")
                before_registers = source_qmp.call(
                    "human-monitor-command", {"command-line": "info registers"}
                )
                source_qmp.call(
                    "pmemsave", {"val": address, "size": 8, "filename": str(directory / "before.ram")}
                )
                destination = subprocess.Popen(
                    target_command, stdin=subprocess.PIPE, stdout=do, stderr=de, start_new_session=True
                )
                processes.append(destination)
                target_qmp = QMP(endpoint / "destination")
                monitors.append(target_qmp)
                source_qmp.call("migrate", {"uri": "unix:" + str(endpoint / "migration")})
                deadline = time.monotonic() + 12
                while True:
                    migration = source_qmp.call("query-migrate")
                    if migration.get("status") in {"completed", "failed", "cancelled"}:
                        break
                    if time.monotonic() >= deadline:
                        raise TimeoutError("fixed migration exceeded its deadline")
                    time.sleep(0.01)
                after_registers = target_qmp.call("human-monitor-command", {"command-line": "info registers"})
                target_qmp.call(
                    "pmemsave", {"val": address, "size": 8, "filename": str(directory / "after.ram")}
                )
                before_ram, after_ram = (
                    (directory / "before.ram").read_bytes(),
                    (directory / "after.ram").read_bytes(),
                )
                target_qmp.call("cont")
                assert destination.stdin is not None
                destination.stdin.write(inputs)
                destination.stdin.flush()
                final_text = _wait_marker(destination_uart, "AC_STATE_COMPLETE=1", destination)
                destination.wait(timeout=3)
                state_values = re.findall(r"(?m)^AC_STATE_AFTER=([0-9a-f]{16})$", final_text)
                observed_state = int(state_values[0], 16) if len(state_values) == 1 else None
                matched = (
                    migration.get("status") == "completed"
                    and before_registers == after_registers
                    and before_ram == after_ram == seed.to_bytes(8, "little")
                    and observed_state == state_reference(seed, inputs)
                    and destination.returncode == 0
                )
                result.update(
                    {
                        "outcome": "completed" if matched else "failed",
                        "migration": migration,
                        "actual_observables": {
                            "state_before": str(int.from_bytes(before_ram, "little")),
                            "state_after_migration": str(int.from_bytes(after_ram, "little")),
                            "state_after_input": None if observed_state is None else str(observed_state),
                        },
                        "state_address_gpa": str(address),
                        "before_registers": before_registers,
                        "after_registers": after_registers,
                        "before_ram_hex": before_ram.hex(),
                        "after_ram_hex": after_ram.hex(),
                        "oracle": {
                            "role": "independent exact RAM/register correspondence and uint32 guest-state recurrence",
                            "source": "raw pmemsave/HMP architectural state before/after migration; separate Python state_reference for final UART value",
                        },
                        "negative_control": {
                            "intervention": "flip one bit in a preserved comparison copy of the migrated RAM",
                            "detected": bytes([after_ram[0] ^ 1]) + after_ram[1:] != before_ram,
                        },
                        "elf_sha256": digest(binary),
                        "qemu_executable_sha256": digest(Path(_tool("qemu-system-aarch64"))),
                        "limitations": [
                            "same-QEMU-version TCG RAM/vCPU/UART machine; no physical isolation or arbitrary Linux/service checkpoint claim",
                            "KVM route is independently admitted and never substituted by this TCG witness",
                        ],
                    }
                )
            except (OSError, ValueError, RuntimeError, TimeoutError, subprocess.TimeoutExpired) as exc:
                result.update({"outcome": "failed", "reason": f"{type(exc).__name__}: {exc}"})
            finally:
                result["qmp_transcripts"] = [monitor.transcript for monitor in monitors]
                for process in reversed(processes):
                    _stop(process)
                for monitor in monitors:
                    monitor.close()
        result["raw_files"] = {
            file.name: {"sha256": digest(file), "bytes": file.stat().st_size}
            for file in directory.iterdir()
            if file.is_file() and file.suffix in {".uart", ".stderr", ".ram"}
        }
    return result


def run_virtualization(
    path: Path, run: Callable, *, qualification: bool = False, phase: str | None = None
) -> dict:
    observations = []
    for partition, seed, inputs in zip(
        PARTITIONS,
        (17, 93, 137 if qualification else 211),
        (b"R", b"AB", b"VM4!" if qualification else b"GNN"),
        strict=True,
    ):
        if phase is not None and partition != phase:
            continue
        directory = path / partition
        directory.mkdir()
        result = migration_case(directory, run, seed=seed, inputs=inputs)
        result["partition"] = partition
        observations.append(result)
        kvm_directory = path / (partition + "-kvm")
        kvm_directory.mkdir()
        kvm_result = kvm_native_case(kvm_directory, run, seed=seed, inputs=inputs)
        kvm_result["partition"] = partition
        observations.append(kvm_result)
    result = envelope("S15", observations)
    result["query"] = (
        "stopped vCPU registers, eight exact state RAM bytes, migrated UART input/state and independent KVM guest boot"
    )
    return result


def kvm_native_case(directory: Path, run: Callable, *, seed: int, inputs: bytes) -> dict:
    import threading

    from ..references import _command
    from .replay import state_exchange

    runtime_identity = {}
    for name, path in (
        ("udev_kvm_rule", Path("/etc/udev/rules.d/91-computeference-kvm.rules")),
        ("fixed_admission_helper", Path("/usr/local/sbin/computeference-action")),
    ):
        try:
            import stat

            observed = path.lstat()
            if not stat.S_ISREG(observed.st_mode) or observed.st_size > 1024 * 1024:
                raise ValueError("runtime lock requires a bounded regular file")
            runtime_identity[name] = {
                "path": str(path),
                "sha256": digest(path),
                "bytes": observed.st_size,
                "uid": observed.st_uid,
                "mode": oct(stat.S_IMODE(observed.st_mode)),
                "content": path.read_text(),
            }
        except (OSError, ValueError) as exc:
            runtime_identity[name] = {"path": str(path), "outcome": "unavailable", "reason": str(exc)}

    admission = run(
        ["/usr/bin/sudo", "-n", "/usr/local/sbin/computeference-action", "kvm-access"], timeout=10
    )
    acl = run(["/usr/bin/getfacl", "--absolute-names", "/dev/kvm"], timeout=5)
    binary, compiled = build_state(directory, run, len(inputs), seed)
    result = {
        "configuration": "kvm-native-state",
        "seed": seed,
        "input_hex": inputs.hex(),
        "admission": admission,
        "acl": acl,
        "runtime_identity": runtime_identity,
        "compile": compiled,
        "capabilities": ["S15:inner-qemu-kvm", "S15:capability-admission", "S15:guest-state"],
        "reference_values": {"guest_state": str(state_reference(seed, inputs))},
        "native_clauses": [
            {
                "url": "https://www.kernel.org/doc/html/latest/virt/kvm/api.html",
                "clause": "KVM_CREATE_VM/VCPU/ARM_VCPU_INIT and handled guestMMIO/PSCI execution",
            }
        ],
        "oracle": {
            "role": "independent exact guestuint32 recurrence and retained rawnativeexit",
            "source": "source-boundPython state_reference and actualQEMU/KVM exit+UART observations",
        },
    }
    if admission.get("outcome") != "passed" or compiled.get("outcome") != "passed":
        return {
            **result,
            "outcome": "unavailable",
            "reason": "fixed KVM admission or guest image compile did not complete",
        }
    with socket.socket() as endpoint:
        endpoint.bind(("127.0.0.1", 0))
        port = endpoint.getsockname()[1]
    transcripts = {}
    collector = threading.Thread(target=state_exchange, args=(port, inputs, transcripts, "kvm"), daemon=True)
    collector.start()
    command = _command(binary, acceleration="kvm", serial="chardev:uart") + [
        "-chardev",
        f"socket,id=uart,host=127.0.0.1,port={port},server=on,wait=on",
    ]
    target = run(command, timeout=25)
    collector.join(timeout=6)
    text = transcripts.get("kvm", {}).get("stdout", "")
    values = re.findall(r"(?m)^AC_STATE_AFTER=([0-9a-f]{16})$", text)
    actual = int(values[0], 16) if len(values) == 1 else None
    matched = (
        target.get("outcome") == "passed"
        and actual == state_reference(seed, inputs)
        and "AC_STATE_COMPLETE=1" in text
        and not collector.is_alive()
    )
    result.update(
        {
            "outcome": "completed" if matched else "failed",
            "target": target,
            "serial_transcript": transcripts.get("kvm", {}),
            "actual_observables": {
                "guest_state": None if actual is None else str(actual),
                "qemu_returncode": target.get("returncode"),
            },
            "elf_sha256": digest(binary),
            "scope": "actualinnerKVMguest executesdeclaredstate recurrence,handlesUART/MMIOandPSCIshutdown; noTCGfallback or physicalisolationclaim",
        }
    )
    return result
