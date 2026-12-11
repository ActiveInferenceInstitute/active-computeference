"""Bounded invocation and lossless framed custody for the fixed OCI action."""

from __future__ import annotations

import hashlib
import os
import signal
import subprocess
import time
from pathlib import Path

from .container_output import STDERR_BYTES, WIRE_BYTES, decode, retain_file


def _capture(path, argv):
    started = time.monotonic_ns()
    receipt = {"argv": argv, "returncode": None, "termination": None, "death_confirmed": False}
    process = None
    with (
        (path / "container-action.stdout.raw").open("xb") as out,
        (path / "container-action.stderr.raw").open("xb") as err,
    ):
        try:
            process = subprocess.Popen(
                argv, stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True
            )
            deadline = time.monotonic() + 230
            while process.poll() is None:
                if (
                    os.fstat(out.fileno()).st_size > WIRE_BYTES
                    or os.fstat(err.fileno()).st_size > STDERR_BYTES
                ):
                    receipt["termination"] = "output-limit"
                    break
                if time.monotonic() >= deadline:
                    receipt["termination"] = "timeout"
                    break
                time.sleep(0.05)
        except OSError as error:
            receipt["termination"] = "launch-error"
            receipt["error"] = {"type": type(error).__name__, "errno": error.errno}
        finally:
            if process is not None:
                if process.poll() is None:
                    try:
                        os.killpg(process.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    try:
                        process.wait(timeout=18)
                    except subprocess.TimeoutExpired:
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        try:
                            process.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            receipt["termination"] = "death-unconfirmed"
                receipt["returncode"] = process.returncode
                receipt["death_confirmed"] = process.returncode is not None
            out.flush()
            err.flush()
            os.fsync(out.fileno())
            os.fsync(err.fileno())
            receipt["stdout_bytes"] = os.fstat(out.fileno()).st_size
            receipt["stderr_bytes"] = os.fstat(err.fileno()).st_size
            if receipt["stdout_bytes"] > WIRE_BYTES or receipt["stderr_bytes"] > STDERR_BYTES:
                receipt["termination"] = receipt["termination"] or "output-limit"
    receipt["elapsed_monotonic_ns"] = str(time.monotonic_ns() - started)
    return receipt


def collect(path, run, *, group):
    from active_computeference.lab import is_guest
    from active_computeference.native.probes import ProbeUnavailable
    from active_computeference.paths import state_root
    from active_computeference.store import Store

    from .contracts import GROUP_WORKLOADS, configuration
    from .semantics import reconciliation_observation

    del run  # Fixed helper needs its larger declared230s native transport envelope.
    action = Path("/usr/local/sbin/computeference-container-action")
    if not is_guest() or not action.is_file() or action.is_symlink():
        raise ProbeUnavailable("dedicated guest fixed container action unavailable")
    before = hashlib.sha256(action.read_bytes()).hexdigest()
    receipt = _capture(path, ["/usr/bin/sudo", "-n", str(action), group])
    receipt.update(
        action=str(action),
        group=group,
        action_sha256=before,
        action_unchanged=before == hashlib.sha256(action.read_bytes()).hexdigest(),
    )
    store = Store(state_root())
    references = []
    result = {"status": "failed", "reason": "no complete admitted framed native result"}
    custody_errors = []
    for name, role, maximum in (
        ("stdout", "fixed container exact raw framed stdout", WIRE_BYTES),
        ("stderr", "fixed container exact raw stderr", STDERR_BYTES),
    ):
        try:
            retained = retain_file(
                path / ("container-action." + name + ".raw"),
                store.publish,
                role=role,
                maximum=maximum,
                references=references,
            )
            receipt[name + "_custody"] = retained
        except Exception as error:
            custody_errors.append(
                {"stream": name, "type": type(error).__name__, "message": str(error)[:2048]}
            )
    if custody_errors:
        receipt["custody_errors"] = custody_errors
    try:
        if custody_errors:
            raise ValueError("incomplete exact byte custody; decoding was not attempted")
        admitted = configuration("S16")["fixed_helper_sha256"]
        descriptor = os.open(
            path / "container-action.stdout.raw", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        )
        with os.fdopen(descriptor, "rb") as stream:
            wire = stream.read(WIRE_BYTES + 1)
        if (
            len(wire) != receipt["stdout_custody"]["bytes"]
            or len(wire) > WIRE_BYTES
            or hashlib.sha256(wire).hexdigest() != receipt["stdout_custody"]["sha256"]
        ):
            raise ValueError("decoded container wire differs from exact immutable byte custody")
        native, manifest = decode(
            wire,
            group=group,
            boot_id=Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
            helper_sha256=admitted["k3s_container_experiment.py"],
        )
        result = native
        result["container_output_manifest"] = manifest
    except (OSError, ValueError, TypeError, KeyError) as error:
        receipt["custody_or_decode_error"] = {"type": type(error).__name__, "message": str(error)[:2048]}
        receipt["retained_raw_files"] = [
            str(path / "container-action.stdout.raw"),
            str(path / "container-action.stderr.raw"),
        ]
    result["action_receipt"] = receipt
    result["evidence_references"] = {"schema_version": "1.0.0", "artifacts": references, "files": []}
    result["native_measurement_complete"] = (
        result.get("status") == "completed"
        and type(receipt["returncode"]) is int
        and receipt["returncode"] == 0
        and receipt["termination"] is None
        and receipt["death_confirmed"] is True
        and receipt["action_unchanged"] is True
        and "custody_or_decode_error" not in receipt
    )
    admitted = configuration("S16")["fixed_helper_sha256"]
    if (
        before != admitted["container-action.py"]
        or result.get("helper_sha256") != admitted["k3s_container_experiment.py"]
    ):
        result["native_measurement_complete"] = False
        result["identity_error"] = "fixed helper/wrapper differs from prespecified source"
    (path / "container-action-receipt.json").write_bytes(
        __import__("json").dumps(receipt, sort_keys=True, allow_nan=False).encode()
    )
    rows = result.get("reconciliation_trials", [])
    expected = GROUP_WORKLOADS[group]["reconciliation_cycles"]
    result["expected_primary_observations"] = expected
    try:
        result["observations"] = [reconciliation_observation(row) for row in rows]
        result["primary_trace_complete"] = [row["attempt"] for row in rows] == list(range(expected))
    except (KeyError, ValueError, TypeError, OverflowError) as error:
        result["native_measurement_complete"] = False
        result["primary_trace_complete"] = False
        result["projection_error"] = {"type": type(error).__name__, "message": str(error)[:2048]}
        result["observations"] = []
    if result["primary_trace_complete"] is not True:
        result["native_measurement_complete"] = False
    return result
