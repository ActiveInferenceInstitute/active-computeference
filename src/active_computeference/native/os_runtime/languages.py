"""Defined ABI, compiler, JVM and official Wasm independent native campaigns."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Callable

from active_computeference.native.compiler_refinement import alive2_trials
from active_computeference.native.language_trials import JAVA_SOURCE, csmith_trials, parse_jfr

from .jfr_clock import measurement_pauses
from .official_wasm import core_trials, integer_projection_trials, wasi_trials
from .population import CONTEXTS, abi_seeds

CSMITH_GROUP_SEED_OFFSETS = {"fit": 1000, "validation": 2000, "heldout": 3000}


def _complete(value: dict) -> bool:
    return (
        value.get("returncode") == 0
        and value.get("termination_reason") is None
        and value.get("output_truncated") is False
        and value.get("executable_unchanged") is True
    )


def abi_reference(seed: int) -> tuple[int, int]:
    if type(seed) is not int or not 0 <= seed < 2**64:
        raise ValueError("exact uint64 seed required")
    a = (seed * 6364136223846793005 + 1442695040888963407) % 2**64
    b = ((seed >> 32) ^ seed ^ 0xA5A5A5A5) % 2**32
    return a, b


def abi_trials(directory: Path, run: Callable, group: str) -> dict:
    header = "#include <stdint.h>\nstruct Value{uint64_t a;uint32_t b;};struct Value transform(uint64_t);\n"
    worker = '#include "abi.h"\nstruct Value transform(uint64_t s){struct Value v={s*UINT64_C(6364136223846793005)+UINT64_C(1442695040888963407),(uint32_t)((s>>32)^s^UINT64_C(2779096485))};return v;}\n'
    for name, text in (("abi.h", header), ("worker.c", worker)):
        (directory / name).write_text(text)
    compilers = {name: shutil.which(name) for name in ("gcc", "clang")}
    if any(not path for path in compilers.values()):
        return {"outcome": "unavailable", "reason": "required compiler unavailable"}
    trials = []
    for context in CONTEXTS["S01"]:
        caller, callee, level = context.split("_")
        optimization = "-" + level
        key = context
        seeds = abi_seeds(group, context)
        main_name = key + ".c"
        main = (
            '#include "abi.h"\n#include <inttypes.h>\n#include <stdio.h>\nint main(void){uint64_t seeds[]={'
            + ",".join("UINT64_C(" + str(s) + ")" for s in seeds)
            + '};for(unsigned i=0;i<sizeof(seeds)/8;i++){struct Value v=transform(seeds[i]);printf("%u %" PRIu64 " %" PRIu32 "\\n",i,v.a,v.b);}return 0;}\n'
        )
        (directory / main_name).write_text(main)
        obj = directory / (key + ".o")
        binary = directory / key
        build_worker = run(
            [
                compilers[callee],
                "-std=c17",
                optimization,
                "-Wall",
                "-Werror",
                "-c",
                str(directory / "worker.c"),
                "-o",
                str(obj),
            ],
            timeout=20,
        )
        build_caller = run(
            [
                compilers[caller],
                "-std=c17",
                optimization,
                "-Wall",
                "-Werror",
                str(directory / main_name),
                str(obj),
                "-o",
                str(binary),
            ],
            timeout=20,
        )
        execution = (
            run([str(binary)], timeout=5) if _complete(build_worker) and _complete(build_caller) else None
        )
        observed = []
        if execution is not None:
            for line in execution.get("stdout", "").splitlines():
                if re.fullmatch(r"[0-9]+ [0-9]+ [0-9]+", line):
                    i, a, b = map(int, line.split())
                    observed.append({"seed_index": i, "uint64": str(a), "uint32": str(b)})
        expected = [
            {
                "seed_index": i,
                "uint64": str(abi_reference(seed)[0]),
                "uint32": str(abi_reference(seed)[1]),
            }
            for i, seed in enumerate(seeds)
        ]
        trials.append(
            {
                "case_id": key,
                "model_context": context,
                "seeds_uint64": [str(seed) for seed in seeds],
                "program_sources": {
                    name: hashlib.sha256((directory / name).read_bytes()).hexdigest()
                    for name in ("abi.h", "worker.c", main_name)
                },
                "observed": observed,
                "reference": expected,
                "executions": [build_worker, build_caller, execution],
                "outcome": "passed"
                if execution and _complete(execution) and observed == expected
                else "failed",
            }
        )
    return {
        "outcome": "passed" if all(x["outcome"] == "passed" for x in trials) else "failed",
        "trials": trials,
        "population": "48 distinct function invocations per compiler/caller/callee/optimization context; exact uint64 and uint32 returned aggregate checked independently",
        "reference_role": "independent Python unbounded-integer modulo semantics for separately compiled aggregate return across GCC/Clang callers/callees",
        "source_sha256": {
            name: hashlib.sha256((directory / name).read_bytes()).hexdigest()
            for name in ("abi.h", "worker.c", *(context + ".c" for context in CONTEXTS["S01"]))
        },
    }


def compiler_family(directory: Path, run: Callable, group: str) -> dict:
    parts = {}
    for name in ("abi", "csmith", "alive2"):
        path = directory / name
        path.mkdir()
        if name == "abi":
            parts[name] = abi_trials(path, run, group)
        elif name == "alive2":
            parts[name] = alive2_trials(path, run)
            parts[name]["outcome"] = (
                "passed" if all(x["passed"] for x in parts[name]["assertions"]) else "failed"
            )
        else:
            offset = CSMITH_GROUP_SEED_OFFSETS[group]

            def seeded(argv, **kwargs):
                argv = list(argv)
                if Path(argv[0]).name == "csmith" and "--seed" in argv:
                    index = argv.index("--seed") + 1
                    argv[index] = str(int(argv[index]) + offset)
                    depth = argv.index("--max-block-depth") + 1
                    argv[depth] = "1"
                    argv.extend(["--max-block-size", "2", "--max-expr-complexity", "3"])
                return run(argv, **kwargs)

            parts[name] = csmith_trials(path, seeded)
            parts[name]["actual_seed_mapping"] = {str(s): s + offset for s in (1, 2, 3)}
            parts[name]["generator_configuration"] = {
                "max_block_depth": 1,
                "max_block_size": 2,
                "max_expr_complexity": 3,
                "reason": "bounded generated programs; earlier deeper candidate timeouts remain retained and do not become compiler discrepancies",
            }
            parts[name]["seed_field_role"] = (
                "original bounded-family index; actual generator seed is in actual_seed_mapping and retained argv"
            )
            parts[name]["outcome"] = (
                "passed" if all(x["passed"] for x in parts[name]["assertions"]) else "failed"
            )
    return {
        "outcome": "passed" if all(v["outcome"] == "passed" for v in parts.values()) else "failed",
        "families": parts,
        "limitations": [
            "Defined uint64/uint32 Linux AArch64 ABI subset; Csmith compiler agreement can share bugs. Independent exact ABI references and exhaustive i8 Alive2 references remain separate oracle roles."
        ],
    }


def jvm_family(directory: Path, run: Callable, group: str) -> dict:
    tools = {name: shutil.which(name) for name in ("java", "javac", "jfr")}
    if any(x is None for x in tools.values()):
        return {"outcome": "unavailable", "reason": "OpenJDK25 tools absent"}
    version = run([tools["java"], "-version"], timeout=5)
    if not re.search(r'version "25(?:\.|\")', version.get("stderr", "")):
        return {"outcome": "unsupported", "reason": "selected OpenJDK25 identity absent", "version": version}
    count = {"fit": 3300, "validation": 3900, "heldout": 4500}[group]
    source = (
        JAVA_SOURCE.replace("n<2000", f"n<{count}")
        .replace(
            'recording.enable("jdk.Compilation");',
            'recording.enable("jdk.Compilation");recording.enable("jdk.DataLoss");',
        )
        .replace("recording.start();", 'if(args[1].equals("true")) recording.start();')
        .replace(
            "recording.stop();recording.dump(Path.of(args[0]));",
            'if(args[1].equals("true")){recording.stop();recording.dump(Path.of(args[0]));}',
        )
    )
    (directory / "Trial.java").write_text(source)
    built = run([tools["javac"], str(directory / "Trial.java")], timeout=20)
    if not _complete(built):
        return {"outcome": "failed", "build": built}
    trials = []
    for gc, heap in (("G1", "32m"), ("Serial", "64m")):
        for instrumented in (False, True):
            recording = directory / f"{gc}-{instrumented}.jfr"
            result = run(
                [
                    tools["java"],
                    "-Xms" + heap,
                    "-Xmx" + heap,
                    "-XX:+Use" + gc + "GC",
                    "-cp",
                    str(directory),
                    "Trial",
                    str(recording),
                    str(instrumented).lower(),
                ],
                timeout=35,
            )
            phases = []
            for index, label, begin, end, checksum in re.findall(
                r"^PHASE ([0-9]+) (warmup|measurement) ([0-9]+) ([0-9]+) ([0-9]+)$",
                result.get("stdout", ""),
                re.M,
            ):
                phases.append(
                    {
                        "index": int(index),
                        "phase": label,
                        "begin_ns": begin,
                        "end_ns": end,
                        "duration_ns": str(int(end) - int(begin)),
                        "checksum": checksum,
                    }
                )
            observations, exported, attributed, parse_error = None, None, None, None
            if instrumented and recording.is_file():
                exported = run(
                    [
                        tools["jfr"],
                        "print",
                        "--json",
                        "--events",
                        "computeference.Phase,jdk.GCPhasePause,jdk.GarbageCollection,jdk.Compilation,jdk.DataLoss",
                        str(recording),
                    ],
                    timeout=20,
                )
                if _complete(exported):
                    try:
                        document = json.loads(exported["stdout"])
                        observations = parse_jfr(document)
                        attributed = measurement_pauses(document)
                    except (ValueError, TypeError, KeyError) as error:
                        parse_error = {"type": type(error).__name__, "message": str(error)}
            expected = str(count * 10000 * 9999 // 2)
            okay = (
                _complete(result)
                and len(phases) == 3
                and [x["phase"] for x in phases] == ["warmup", "measurement", "measurement"]
                and all(x["checksum"] == expected for x in phases)
                and (
                    not instrumented
                    or observations is not None
                    and observations["gc_pauses"]
                    and observations["compilations"]
                    and attributed is not None
                    and len(attributed["measurement_gc_pauses"]) >= 8
                    and not attributed["data_loss_events"]
                )
            )
            trials.append(
                {
                    "case_id": f"{gc}-{heap}-jfr-{instrumented}",
                    "instrumented": instrumented,
                    "collector": gc,
                    "heap": heap,
                    "work_iterations": count,
                    "phases": phases,
                    "jfr": observations,
                    "jfr_measurement_attribution": attributed,
                    "native_export_parse_error": parse_error,
                    "execution": result,
                    "export_execution": exported,
                    "raw_jfr": {
                        "path": str(recording),
                        "sha256": hashlib.sha256(recording.read_bytes()).hexdigest(),
                        "bytes": recording.stat().st_size,
                    }
                    if recording.is_file()
                    else None,
                    "reference_checksum": expected,
                    "deadline_ns": "100000000",
                    "outcome": "passed" if okay else "failed",
                }
            )
    return {
        "outcome": "passed" if trials and all(x["outcome"] == "passed" for x in trials) else "failed",
        "trials": trials,
        "version": version,
        "build": built,
        "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
        "reference_role": "exact arithmetic-series checksum; independently retained JFR event reader and disjoint process warmup/measurement windows",
        "overhead_contract": "paired fresh JVMs with/without active recording, same GC/heap/workload; raw durations retained, no correction or causal speedup claim",
        "clock_contract": "System.nanoTime durations within process; JFR event wallclock remains separate",
    }


def collect_language(profile_id: str, directory: Path, run: Callable, group: str) -> dict:
    if profile_id == "S01":
        return compiler_family(directory, run, group)
    if profile_id == "S02":
        return jvm_family(directory, run, group)
    if profile_id == "S03":
        executable = shutil.which("wasmtime")
        if executable is None:
            return {"outcome": "unavailable", "reason": "selected Wasmtime absent"}
        core = core_trials(directory, run, executable, group)
        wasi = wasi_trials(directory, run, executable, group)
        projection = integer_projection_trials(directory, run, executable, group)
        return {
            "outcome": "passed"
            if core["outcome"] == wasi["outcome"] == projection["outcome"] == "passed"
            else "failed",
            "core": core,
            "wasi": wasi,
            "projection": projection,
            "plane_separation": "Core assertions and WASI host tests are independently admitted; no directory/network host capability granted",
        }
    raise ValueError("unknown predefined language profile")
