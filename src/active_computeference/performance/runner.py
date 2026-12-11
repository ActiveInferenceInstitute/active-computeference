"""Project-owned Python 3.15 profiling protocol with retained failed attempts."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import signal
import subprocess
import uuid
from pathlib import Path

from ..evidence_references import ArtifactReference, ReferenceSet
from ..lab import is_guest
from ..paths import state_root
from ..provenance import source_identity
from ..store import Store, digest
from .analysis import sampling_summary, summarize_timings
from .contracts import RuntimeProfileArgs


def _run(argv: list[str], timeout: int = 90) -> dict:
    try:
        with subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        ) as process:
            try:
                stdout, stderr = process.communicate(timeout=timeout)
                result = {
                    "status": "completed" if process.returncode == 0 else "failed",
                    "returncode": process.returncode,
                    "stdout": stdout,
                    "stderr": stderr,
                }
            except subprocess.TimeoutExpired:
                # The sampler owns a target child. Stop its entire private process group.
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    stdout, stderr = process.communicate(timeout=5)
                except subprocess.TimeoutExpired as error:

                    def decoded(value):
                        return value.decode(errors="replace") if isinstance(value, bytes) else value or ""

                    result = {
                        "status": "inconclusive",
                        "returncode": process.returncode,
                        "stdout": decoded(error.stdout),
                        "stderr": decoded(error.stderr),
                        "group_kill_requested": True,
                        "cleanup_confirmed": False,
                    }
                    # Close pipes so Popen.__exit__ cannot block draining inherited handles.
                    process.stdout.close()
                    process.stderr.close()
                    if process.poll() is None:
                        process.kill()
                    process.wait(timeout=2)
                    result["argv"] = argv
                    return result
                result = {
                    "status": "timed-out",
                    "returncode": process.returncode,
                    "stdout": stdout,
                    "stderr": stderr,
                    "group_kill_requested": True,
                }
    except OSError as error:
        result = {"status": "unavailable", "returncode": None, "stdout": "", "stderr": str(error)}
    result["argv"] = argv
    return result


def run_profile(parameters: dict, _compiled=None) -> dict:
    args = RuntimeProfileArgs.model_validate(parameters)
    if not is_guest():
        return {"status": "unavailable", "executed": False, "reason": "profiling requires dedicated VM"}
    python = Path.home() / ".local/share/computeference/runtime315/venv/bin/python"
    if not python.is_file():
        return {
            "status": "unavailable",
            "executed": False,
            "reason": "isolated Python 3.15 environment absent",
        }
    before = source_identity()
    run_id = str(uuid.uuid4())
    directory = state_root() / "performance" / run_id
    directory.mkdir(parents=True, mode=0o700)
    store = Store(state_root())
    references = []

    def retain(role: str, value):
        key = store.publish(value)
        references.append(ArtifactReference(sha256=key, role=role))
        return key

    probes = []
    for mode in ("baseline", "trace", "memory", "wall", "cpu", "flamegraph"):
        output = directory / (mode + ".json")
        target = [
            "-m",
            "active_computeference.performance.worker",
            "sampling" if mode in ("wall", "cpu", "flamegraph") else mode,
            "--workload",
            args.workload,
            "--iterations",
            str(args.iterations),
            "--repetitions",
            str(args.repetitions),
            "--sample-seconds",
            str(args.sample_seconds),
            "--result",
            str(output),
        ]
        argv = [str(python)]
        raw = None
        if mode in ("wall", "cpu", "flamegraph"):
            raw = directory / (mode + (".html" if mode == "flamegraph" else ".jsonl"))
            argv += [
                "-m",
                "profiling.sampling",
                "run",
                "--mode",
                "cpu" if mode == "cpu" else "wall",
                "--all-threads",
                "--native",
                "--realtime-stats",
                "-r",
                str(args.sampling_rate),
                "--flamegraph" if mode == "flamegraph" else "--jsonl",
                "-o",
                str(raw),
            ]
            consistency = args.cpu_sampling_consistency if mode == "cpu" else args.sampling_consistency
            if consistency == "blocking":
                argv.append("--blocking")
        receipt = _run(argv + target)
        probe = {
            "mode": mode,
            "status": receipt["status"],
            "process_receipt_artifact": retain(mode + "-process", receipt),
        }
        if output.is_file() and not output.is_symlink() and output.stat().st_size <= 16_000_000:
            text = output.read_text(errors="replace")
            retain(mode + "-measurement-raw", {"text": text, "media_type": "application/json"})
            try:
                value = json.loads(text)
                if not isinstance(value, dict):
                    raise ValueError("target measurement must be a JSON object")
                if value.get("mode") != ("sampling" if mode in ("wall", "cpu", "flamegraph") else mode):
                    raise ValueError("target measurement mode mismatch")
                if value.get("workload_identity", {}).get("name") != args.workload:
                    raise ValueError("target measurement workload mismatch")
                summarize_timings(value.get("samples", []))
                probe["measurement"] = value
                retain(mode + "-measurement", value)
                if value.get("status") != "completed" or value.get("semantic_repeat_check") is not True:
                    probe["status"] = "inconclusive"
            except (ValueError, AttributeError, TypeError) as error:
                probe["status"] = "inconclusive"
                probe["reason"] = "invalid retained target measurement: " + str(error)
        else:
            probe["status"] = receipt["status"] if receipt["status"] != "completed" else "failed"
            probe["reason"] = "missing or oversized target measurement"
        if raw is not None and raw.is_file() and not raw.is_symlink() and raw.stat().st_size <= 16_000_000:
            text = raw.read_text()
            probe["raw_artifact"] = retain(
                mode + "-raw",
                {
                    "schema_version": "1.0",
                    "text": text,
                    "media_type": "text/html" if mode == "flamegraph" else "application/x-ndjson",
                    "sha256": hashlib.sha256(text.encode()).hexdigest(),
                },
            )
            if mode != "flamegraph":
                try:
                    probe["sampling"] = sampling_summary(text)
                    if probe["sampling"]["mode"] != mode:
                        raise ValueError("observed sampler mode differs from the requested probe")
                    if probe["sampling"]["samples_total"] == 0:
                        raise ValueError(
                            "sampler completed with zero observed stacks; attribution unavailable"
                        )
                except ValueError as error:
                    probe["status"] = "inconclusive"
                    probe["reason"] = str(error)
        elif raw is not None:
            probe["status"] = "failed" if receipt["status"] == "completed" else receipt["status"]
        probes.append(probe)
    after = source_identity()
    baseline = probes[0].get("measurement", {})
    result = {
        "schema_version": "1.0",
        "record_type": "RuntimeProfileReceipt",
        "run_id": run_id,
        "status": "completed"
        if all(p["status"] == "completed" for p in probes) and before == after
        else "inconclusive",
        "executed": True,
        "instrumented": bool(os.environ.get("COVERAGE_PROCESS_START") or os.environ.get("COVERAGE_RUN")),
        "source_identity": before,
        "source_after": after,
        "source_stable": before == after,
        "reader_identity": {
            name: hashlib.sha256((Path(__file__).parent / name).read_bytes()).hexdigest()
            for name in ("analysis.py", "contracts.py")
        },
        "workload_identity": baseline.get("workload_identity"),
        "runtime_identity": baseline.get("runtime_identity"),
        "context_identity": {
            "machine": platform.machine(),
            "kernel": platform.release(),
            "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
            "cpu_count": os.cpu_count(),
            "affinity": sorted(os.sched_getaffinity(0)),
        },
        "measurement_contract": {
            "version": "1.0",
            **args.model_dump(),
            "warmup": "one untimed invocation/process",
            "isolation": "fresh process per probe; baseline repeats share one process; sequential probes",
            "sampler": "CPython 3.15 profiling.sampling; declared consistency, all threads, synthetic native attribution",
            "native_stack_unwinding": False,
            "subprocess_sampling": False,
            "sampling_scope": "target Python process including imports/warmup; excludes non-Python workers",
            "memory_scope": "Python allocation traces; RSS/native allocations unassessed",
        },
        "probes": probes,
        "qualification": "not_claimed",
        "performance_improvement": "not_claimed",
        "evidence_references": ReferenceSet(artifacts=references).model_dump(),
    }
    if baseline.get("samples"):
        result["unprofiled_summary"] = summarize_timings(baseline["samples"])
    result["receipt_artifact"] = store.publish(result)
    references.append(ArtifactReference(sha256=result["receipt_artifact"], role="profile-receipt"))
    result["evidence_references"] = ReferenceSet(artifacts=references).model_dump()
    result["record_id"] = store.add_record("RuntimeProfileReceipt", result)
    result["context_sha256"] = digest(result["context_identity"])
    return result
