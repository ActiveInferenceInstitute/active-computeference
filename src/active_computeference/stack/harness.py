"""VM-admitted native probes with bounded processes and retained raw receipts."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _digest(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            while chunk := stream.read(1024 * 1024):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def adapter_source_digest() -> str:
    package = Path(__file__).resolve().parents[1]
    digest = hashlib.sha256()
    for relative in ("native", "stack"):
        for file in sorted((package / relative).rglob("*.py")):
            digest.update(str(file.relative_to(package)).encode())
            digest.update(file.read_bytes())
    return digest.hexdigest()


def run_bounded(
    argv: list[str], *, timeout: int = 15, cwd: Path | None = None, output_limit: int = 1_048_576
) -> dict[str, Any]:
    """Execute fixed internal argv without a shell; terminate only its own group."""
    if not argv or any(not isinstance(argument, str) or "\x00" in argument for argument in argv):
        raise ValueError("argv must be a nonempty string list")
    if not 1 <= timeout <= 120 or not 1024 <= output_limit <= 4 * 1024 * 1024:
        raise ValueError("native process budgets are out of range")
    executable = Path(argv[0]).resolve()
    before = _digest(executable) if executable.is_file() else None
    started = time.monotonic_ns()
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        try:
            process = subprocess.Popen(
                argv,
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                start_new_session=True,
                env={
                    **os.environ,
                    "LC_ALL": "C",
                    "NO_PROXY": "127.0.0.1,localhost",
                    "no_proxy": "127.0.0.1,localhost",
                },
            )
        except OSError as error:
            return {
                "argv": argv,
                "outcome": "unavailable",
                "reason": str(error),
                "executable_sha256": before,
                "stdout": "",
                "stderr": "",
                "returncode": None,
            }
        deadline = time.monotonic() + timeout
        termination_reason = None
        while process.poll() is None:
            if stdout.tell() > output_limit or stderr.tell() > output_limit:
                termination_reason = "output-limit"
                break
            if time.monotonic() >= deadline:
                termination_reason = "timeout"
                break
            time.sleep(0.02)
        if termination_reason is not None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait(timeout=2)
        else:
            process.wait()
        out_size, err_size = stdout.tell(), stderr.tell()
        stdout.seek(0)
        stderr.seek(0)
        out = stdout.read(output_limit).decode("utf-8", "replace")
        err = stderr.read(output_limit).decode("utf-8", "replace")
    after = _digest(executable) if executable.is_file() else None
    outcome = (
        "timed-out"
        if termination_reason == "timeout"
        else "failed"
        if termination_reason or process.returncode != 0 or before != after
        else "passed"
    )
    return {
        "argv": argv,
        "outcome": outcome,
        "returncode": process.returncode,
        "stdout": out,
        "stderr": err,
        "stdout_bytes": out_size,
        "stderr_bytes": err_size,
        "output_truncated": out_size > output_limit or err_size > output_limit,
        "termination_reason": termination_reason,
        "elapsed_ns": time.monotonic_ns() - started,
        "executable_sha256": before,
        "executable_unchanged": before == after,
    }


def target_fingerprint() -> dict[str, Any]:
    result: dict[str, Any] = {
        "os": platform.system(),
        "kernel": platform.release(),
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "target_kind": "virtual",
    }
    for name, path in (
        ("kernel_version", "/proc/version"),
        ("product_name", "/sys/class/dmi/id/product_name"),
        ("device_tree_model", "/proc/device-tree/model"),
        ("guest_marker", "/etc/active-computeference-lab"),
    ):
        try:
            result[name] = Path(path).read_text()[:4096].replace("\x00", "").strip()
        except (OSError, UnicodeError):
            result[name] = None
    result["deployed_lab_files"] = {
        name: _lab_file_identity(Path(path))
        for name, path in (
            ("privileged_action", "/usr/local/sbin/computeference-action"),
            ("k3s_experiment", "/opt/computeference/k3s-experiment.py"),
            ("package_manifest", "/opt/computeference/packages.tsv"),
            ("apt_snapshot", "/opt/computeference/apt-snapshot"),
        )
    }
    snapshot = Path("/opt/computeference/apt-snapshot")
    try:
        result["apt_snapshot"] = snapshot.read_text()[:128].strip()
    except (OSError, UnicodeError):
        result["apt_snapshot"] = None
    return result


def _lab_file_identity(path: Path) -> dict[str, Any]:
    """Observe deployed bytes, without assuming they match a local helper source."""
    try:
        observed = path.lstat()
        if not stat.S_ISREG(observed.st_mode) or observed.st_size > 4 * 1024 * 1024:
            return {"path": str(path), "outcome": "unavailable", "reason": "not a bounded regular file"}
        return {
            "path": str(path),
            "outcome": "observed",
            "sha256": _digest(path),
            "bytes": observed.st_size,
            "uid": observed.st_uid,
            "mode": oct(stat.S_IMODE(observed.st_mode)),
            "source_match": "not-inferred",
        }
    except OSError as error:
        return {"path": str(path), "outcome": "unavailable", "reason": str(error)}


def _publish(record: dict[str, Any], output_dir: str | Path) -> str:
    directory = Path(output_dir).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(record, sort_keys=True, indent=2, allow_nan=False).encode()
    digest = hashlib.sha256(payload).hexdigest()
    target = directory / f"{record['profile_id']}-{digest}.json"
    temporary = directory / f".{target.name}.{uuid.uuid4().hex}.tmp"
    try:
        with temporary.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        # Content addressed publication never overwrites a different payload.
        if target.exists():
            if target.read_bytes() != payload:
                raise ValueError("content addressed result collision")
        else:
            os.link(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return str(target)


def run_profile(profile_id: str, output_dir: str | Path | None = None) -> dict[str, Any]:
    from active_computeference.lab import is_guest

    from .profiles import get_profile

    profile = get_profile(profile_id)
    identity = hashlib.sha256(json.dumps(profile, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    source_digest = adapter_source_digest()
    record: dict[str, Any] = {
        "schema_version": "1.0",
        "profile_id": profile_id,
        "profile_sha256": identity,
        "adapter_source_sha256": source_digest,
        "evidence_plane": "empirical-measurement",
        "target_kind": "virtual",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "qualification": {
            "native_conformance": "not-run",
            "empirical_calibration": "not-run",
            "composition": "not-run",
        },
        "qualified_for_scope": False,
        "regression_adoption": "not-requested",
        "unresolved": [
            "Complete selected native-contract conformance suite remains required.",
            "Independent held-out calibration and prespecified thresholds remain required where applicable.",
            "Cross-layer composition qualification is separate from this probe.",
            "A recorded executable digest is not an independently reviewed native-source pin.",
        ],
    }
    if not is_guest():
        record.update(
            {
                "status": "unavailable",
                "outcome": "unavailable",
                "executed": False,
                "reason": "Native empirical probes require Linux, /etc/active-computeference-lab and ACTIVE_COMPUTEFERENCE_GUEST=1. Host execution is refused.",
            }
        )
    else:
        with tempfile.TemporaryDirectory(prefix="computeference-probe-") as temporary:
            execution = run_bounded(
                [
                    sys.executable,
                    "-m",
                    "active_computeference.native.supervisor",
                    profile["bridge"]["probe"],
                    temporary,
                ],
                timeout=120,
                output_limit=4 * 1024 * 1024,
            )
            if execution.get("returncode") == 124:
                execution["outcome"] = "timed-out"
                execution["termination_reason"] = "native-supervisor-deadline"
            try:
                result = json.loads(execution["stdout"])
            except json.JSONDecodeError:
                result = {
                    "outcome": "timed-out" if execution["outcome"] == "timed-out" else "failed",
                    "reason": "Native worker did not return a complete JSON result.",
                }
            record.update(
                {
                    "status": "completed"
                    if result.get("outcome") in ("passed", "failed")
                    else result.get("outcome", "failed"),
                    "outcome": result.get("outcome", "failed"),
                    "executed": True,
                    "target": target_fingerprint(),
                    "result": result,
                    "worker_receipt": execution,
                    "evidence_plane": result.get("evidence_plane", "empirical-measurement"),
                    "target_kind": result.get("target_kind", "virtual"),
                }
            )
            if execution["outcome"] not in ("passed",):
                record["outcome"] = execution["outcome"]
                record["status"] = execution["outcome"]
            if adapter_source_digest() != source_digest:
                record["outcome"] = "inconclusive"
                record["status"] = "inconclusive"
                record["unresolved"].append("Native adapter source changed during this execution.")
            if record["outcome"] != "passed":
                from active_computeference.paths import state_root

                retained_root = state_root() / "native-failures"
                retained_root.mkdir(parents=True, exist_ok=True, mode=0o700)
                retained = retained_root / f"{profile_id}-{uuid.uuid4().hex}"
                shutil.move(temporary, retained)
                retained.chmod(0o700)
                record["retained_failure"] = {
                    "path": str(retained),
                    "original_scratch": temporary,
                    "credential_files_exported": False,
                    "scope": "local private forensic data; excluded from evidence artifact payloads",
                }
    record["receipt_sha256"] = hashlib.sha256(
        json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if output_dir is not None:
        record["artifact_path"] = _publish(record, output_dir)
    return record
