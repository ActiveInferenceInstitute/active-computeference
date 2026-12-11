"""Finite profiling target, launched only by the predefined guest runner."""

from __future__ import annotations

import argparse
import gc
import hashlib
import importlib.metadata
import json
import platform
import sys
import sysconfig
import time
from pathlib import Path

from ..lab import is_guest
from ..store import digest
from .contracts import RuntimeProfileArgs
from .workloads import prepare_workload, workload_identity


def runtime_identity() -> dict:
    executable = Path(sys.executable).resolve()
    stdlib = Path(sysconfig.get_path("stdlib"))
    profiler_sources = sorted((stdlib / "profiling").rglob("*.py"))
    profiler_sources += [stdlib / "tracemalloc.py", stdlib / "pstats.py"]
    return {
        "version": platform.python_version(),
        "implementation": platform.python_implementation(),
        "build": sys.version,
        "executable_sha256": hashlib.sha256(executable.read_bytes()).hexdigest(),
        "packages": {d.metadata["Name"]: d.version for d in importlib.metadata.distributions()},
        "profiler_sources": {
            str(p.relative_to(stdlib)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in profiler_sources
            if p.is_file()
        },
    }


def _trace_rows(profiler) -> list[dict]:
    import pstats

    rows = []
    for (filename, line, function), (primitive, total, own, cumulative, _callers) in pstats.Stats(
        profiler
    ).stats.items():
        rows.append(
            {
                "file": filename,
                "line": line,
                "function": function,
                "primitive_calls": primitive,
                "calls": total,
                "self_seconds": own,
                "cumulative_seconds": cumulative,
            }
        )
    return sorted(rows, key=lambda r: (-r["self_seconds"], r["file"], r["line"], r["function"]))


def measure(args: RuntimeProfileArgs, mode: str) -> dict:
    if not is_guest():
        raise PermissionError("profiling measurements require dedicated lab VM")
    if sys.version_info[:2] != (3, 15):
        raise RuntimeError("this contract requires the actual Python 3.15 runtime")
    run, configuration = prepare_workload(args.workload)
    expected = digest(run())  # untimed warmup and deterministic semantic fingerprint
    profiler = None
    if mode == "trace":
        from profiling.tracing import Profile

        profiler = Profile()
    elif mode == "memory":
        import tracemalloc

        tracemalloc.start(16)
    elif mode not in ("baseline", "sampling"):
        raise ValueError("unsupported internal measurement mode")
    gc.collect()
    samples = []
    last = None
    if profiler is not None:
        profiler.enable()
    for _ in range(args.repetitions if mode == "baseline" else 1):
        wall, cpu = time.perf_counter_ns(), time.process_time_ns()
        count = 0
        while count < args.iterations or (
            mode == "sampling" and time.perf_counter_ns() - wall < args.sample_seconds * 1_000_000_000
        ):
            last = run()
            count += 1
        samples.append(
            {
                "iterations": count,
                "wall_ns": time.perf_counter_ns() - wall,
                "process_cpu_ns": time.process_time_ns() - cpu,
            }
        )
    if profiler is not None:
        profiler.disable()
    memory = None
    if mode == "memory":
        # Capture before package/runtime metadata collection allocates additional objects.
        current, peak = tracemalloc.get_traced_memory()
        snapshot = tracemalloc.take_snapshot()
        tracemalloc.stop()
        memory = {
            "engine": "tracemalloc",
            "traceback_frames": 16,
            "current_bytes": current,
            "peak_bytes": peak,
            "capture_scope": "immediately after workload, before receipt/runtime discovery",
            "scope": "Python allocator traces; excludes untracked native/RSS memory",
            "top_allocations": [
                {"traceback": str(x.traceback), "bytes": x.size, "count": x.count}
                for x in snapshot.statistics("traceback")[:50]
            ],
        }
    result = {
        "schema_version": "1.0",
        "status": "completed",
        "mode": mode,
        "workload_identity": workload_identity(args.workload, configuration),
        "runtime_identity": runtime_identity(),
        "samples": samples,
        "output_sha256": digest(last),
        "warmup_output_sha256": expected,
        "semantic_repeat_check": digest(last) == expected,
        "gc": {"enabled": gc.isenabled(), "threshold": list(gc.get_threshold())},
    }
    if profiler is not None:
        result["trace"] = {
            "engine": "profiling.tracing.Profile",
            "rows": _trace_rows(profiler),
            "scope": "current thread, deterministic calls; native calls attributed by profiler",
        }
    if memory is not None:
        result["memory"] = memory
    if not result["semantic_repeat_check"]:
        result["status"] = "inconclusive"
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("baseline", "trace", "memory", "sampling"))
    parser.add_argument("--workload", required=True)
    parser.add_argument("--iterations", type=int, required=True)
    parser.add_argument("--repetitions", type=int, required=True)
    parser.add_argument("--sample-seconds", type=int, required=True)
    parser.add_argument("--result", type=Path, required=True)
    values = parser.parse_args()
    args = RuntimeProfileArgs(
        workload=values.workload,
        iterations=values.iterations,
        repetitions=values.repetitions,
        sample_seconds=values.sample_seconds,
    )
    # The path comes from the trusted runner's private temporary directory, never a public request.
    with values.result.open("x") as stream:
        json.dump(measure(args, values.mode), stream, allow_nan=False)


if __name__ == "__main__":
    main()
