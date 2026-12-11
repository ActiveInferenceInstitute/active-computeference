"""Native language experiments with attributed observations and separate oracles.

Collectors execute only in the dedicated lab. Expected outcomes are test-design
records; observed values always come from complete native subprocess outputs.
Neither an assertion bit nor an absent event becomes an empirical rate trial.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
from decimal import Decimal
from pathlib import Path
from typing import Callable

from active_computeference.store import digest


def _tool(name: str) -> str:
    from .probes import ProbeUnavailable

    result = shutil.which(name)
    if result is None:
        raise ProbeUnavailable(f"required native language tool unavailable: {name}")
    return result


def _complete(result: dict) -> bool:
    return (
        result.get("outcome") == "passed"
        and result.get("returncode") == 0
        and result.get("output_truncated") is False
        and result.get("executable_unchanged") is True
    )


def corpus_reference(seed: int, count: int = 8) -> list[int]:
    """Independent exact-integer evaluation of the admitted unsigned C corpus."""
    if type(seed) is not int or not 0 <= seed < 2**32 or type(count) is not int or not 1 <= count <= 32:
        raise ValueError("bounded uint32 seed and count required")
    mask = 2**32 - 1
    x, values = seed, []
    memory = [0, 1, mask, 0x80000000]
    for k in range(count):
        x = ((x * 1664525) + 1013904223) & mask
        x = (x ^ ((x << ((k + 3) % 32)) & mask)) & mask
        x = (x + (x >> ((k + 7) % 32))) & mask
        index = (x >> 29) % 4
        memory[index] = (memory[index] + x) & mask
        divisor = (k % 7) + 1
        # Branch, quotient/remainder, alias-free bounded memory and all widths
        # are explicit; no signed overflow, invalid shift or unsequenced access.
        x = ((x // divisor) if x & 1 else (x % divisor)) ^ memory[index]
        x &= mask
        values.append(x)
    return values


CORPUS_SEEDS = (0, 1, 2**32 - 1, 0x80000000, 0x7FFFFFFF, 42, 31337, 0x01020304)


def corpus_source() -> str:
    seeds = ",".join(f"UINT32_C({s})" for s in CORPUS_SEEDS)
    return r"""#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
int main(void) {
 const uint32_t seeds[] = {SEEDS};
 for (unsigned s=0; s<sizeof(seeds)/sizeof(seeds[0]); ++s) {
  uint32_t x=seeds[s], mem[4]={0,1,UINT32_MAX,UINT32_C(2147483648)};
  for (unsigned k=0;k<8;++k) {
   x=x*UINT32_C(1664525)+UINT32_C(1013904223);
   x=x^(x<<((k+3)%32)); x=x+(x>>((k+7)%32));
   unsigned idx=(x>>29)%4; mem[idx]=mem[idx]+x;
   uint32_t d=(k%7)+1; x=((x&1)?x/d:x%d)^mem[idx];
   printf("%u %u %" PRIu32 "\n",s,k,x);
  }
 }
 return 0;
}
""".replace("SEEDS", seeds)


def parse_corpus_output(output: str) -> dict[tuple[int, int], int]:
    result = {}
    for row in output.splitlines():
        if not re.fullmatch(r"[0-9]+ [0-9]+ [0-9]+", row):
            raise ValueError("malformed compiler observable")
        s, k, value = map(int, row.split())
        if not 0 <= s < len(CORPUS_SEEDS) or not 0 <= k < 8 or not 0 <= value < 2**32 or (s, k) in result:
            raise ValueError("invalid, duplicated or out-of-range compiler observable")
        result[s, k] = value
    if len(result) != len(CORPUS_SEEDS) * 8:
        raise ValueError("incomplete compiler trace")
    return result


def compiler_trials(path: Path, run: Callable) -> dict:
    source = path / "defined-corpus.c"
    source.write_text(corpus_source())
    expected = {
        (s, k): v for s, seed in enumerate(CORPUS_SEEDS) for k, v in enumerate(corpus_reference(seed))
    }
    trials, builds, failures, executions = [], [], [], []
    compilers = {name: _tool(name) for name in ("clang", "gcc")}
    for compiler, executable in compilers.items():
        for optimization in ("-O0", "-O2"):
            binary = path / f"corpus-{compiler}-{optimization[1:]}"
            build = run(
                [
                    executable,
                    "-std=c17",
                    optimization,
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    str(source),
                    "-o",
                    str(binary),
                ],
                timeout=25,
            )
            builds.append({"compiler": compiler, "optimization": optimization, "receipt": build})
            if not _complete(build):
                failures.append(f"{compiler}/{optimization}: build incomplete")
                continue
            execution = run([str(binary)], timeout=5)
            executions.append({"compiler": compiler, "optimization": optimization, "receipt": execution})
            try:
                if not _complete(execution):
                    raise ValueError("native compiler execution incomplete")
                observed = parse_corpus_output(execution["stdout"])
            except ValueError as error:
                failures.append(f"{compiler}/{optimization}: {error}")
                continue
            for (seed_id, step), value in observed.items():
                trials.append(
                    {
                        "kind": "compiler.observable",
                        "compiler": compiler,
                        "optimization": optimization,
                        "workload": f"defined-u32-seed-{seed_id}",
                        "step": step,
                        "observed_uint32": str(value),
                        "expected_uint32": str(expected[seed_id, step]),
                        "oracle": "project-exact-integer-u32-corpus-v1",
                        "oracle_equal": value == expected[seed_id, step],
                        "execution_sha256": digest(execution),
                        "compiler_sha256": build["executable_sha256"],
                    }
                )
    return {
        "family": "defined-c17-differential-v1",
        "trials": trials,
        "builds": builds,
        "executions": executions,
        "assertions": [
            {
                "assertion": "all eight defined unsigned corpus programs agree with independent exact integer semantics under clang/gcc O0/O2",
                "passed": not failures and len(trials) == 256 and all(t["oracle_equal"] for t in trials),
            }
        ],
        "failures": failures,
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "expected_observations": 256,
        "limitations": [
            "Bounded defined C17 uint32 corpus; not general C/ABI certification.",
            "Csmith and Alive2 selected obligations remain separate and unrun.",
        ],
    }


# A predefined family, never executable caller-supplied equation/source.
WASM_CASES = (
    (
        "wrap",
        '(module (func (export "main") (result i32) i32.const 2147483647 i32.const 1 i32.add))',
        "value",
        "-2147483648",
    ),
    (
        "memory",
        '(module (memory 1) (func (export "main") (result i32) i32.const 4 i32.const 42 i32.store i32.const 4 i32.load))',
        "value",
        "42",
    ),
    (
        "unreachable",
        '(module (func (export "main") unreachable))',
        "trap",
        "wasm `unreachable` instruction executed",
    ),
    (
        "division-zero",
        '(module (func (export "main") (result i32) i32.const 1 i32.const 0 i32.div_u))',
        "trap",
        "integer divide by zero",
    ),
    (
        "signed-overflow",
        '(module (func (export "main") (result i32) i32.const -2147483648 i32.const -1 i32.div_s))',
        "trap",
        "integer overflow",
    ),
    (
        "memory-oob",
        '(module (memory 1) (func (export "main") i32.const 65536 i32.load drop))',
        "trap",
        "out of bounds memory access",
    ),
    (
        "table-oob",
        '(module (type $t (func)) (table 1 funcref) (func (export "main") i32.const 2 call_indirect (type $t)))',
        "trap",
        "undefined element: out of bounds table access",
    ),
)


def classify_wasm(result: dict) -> dict:
    """Classify complete observed native execution independently of its oracle."""
    if (
        result.get("output_truncated") is not False
        or result.get("executable_unchanged") is not True
        or result.get("termination_reason") is not None
    ):
        return {"kind": "missing", "reason": "incomplete or changed native process"}
    if _complete(result):
        return {"kind": "value", "value": result.get("stdout", "").strip()}
    # Pinned Wasmtime49 on Unix deliberately exits134 for a Trap. A negative
    # Popen returncode means the native process was killed by a signal; a trap
    # line printed earlier cannot turn that incomplete process into a witness.
    if (
        type(result.get("returncode")) is not int
        or result["returncode"] != 134
        or result.get("outcome") != "failed"
    ):
        return {
            "kind": "unknown",
            "reason": "process outcome is outside the admitted Wasmtime49 trap exit contract",
        }
    matches = re.findall(r"wasm trap: ([^\n]+)", result.get("stderr", ""))
    return (
        {"kind": "trap", "value": matches[-1].strip()}
        if len(matches) == 1
        else {"kind": "unknown", "reason": "nonzero exit without one attributed Wasm trap"}
    )


def wasm_trials(path: Path, run: Callable) -> dict:
    wasmtime, trials = _tool("wasmtime"), []
    for name, source, kind, value in WASM_CASES:
        wat = path / f"{name}.wat"
        wat.write_text(source)
        result = run([wasmtime, "run", "--invoke", "main", str(wat)], timeout=10)
        observed = classify_wasm(result)
        expected = {"kind": kind, "value": value}
        trials.append(
            {
                "event_kind": "wasm.execution",
                "workload": name,
                "observed": observed,
                "oracle": expected,
                "oracle_equal": observed == expected,
                "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
                "execution": result,
            }
        )
    # Preview1 fd_write writes exactly four guest-memory bytes to stdout. The
    # descriptor and memory result are WASI host observables, separate from Core.
    wasi_source = r"""(module
 (import "wasi_snapshot_preview1" "fd_write" (func $write (param i32 i32 i32 i32) (result i32)))
 (memory (export "memory") 1)
 (data (i32.const 8) "\10\00\00\00\04\00\00\00") (data (i32.const 16) "WASI")
 (func (export "_start") i32.const 1 i32.const 8 i32.const 1 i32.const 0 call $write
 if unreachable end i32.const 0 i32.load i32.const 4 i32.ne if unreachable end))"""
    wasi = path / "wasi-fd-write.wat"
    wasi.write_text(wasi_source)
    result = run([wasmtime, "run", str(wasi)], timeout=10)
    trials.append(
        {
            "event_kind": "wasi.fd_write",
            "workload": "preview1-stdout-iovec",
            "observed_stdout": result.get("stdout"),
            "oracle_stdout": "WASI",
            "oracle_equal": _complete(result) and result.get("stdout") == "WASI",
            "execution": result,
        }
    )
    return {
        "family": "wasm-core-and-wasi-preview1-v1",
        "trials": trials,
        "assertions": [
            {
                "assertion": "attributed Core traps/values and separate WASI host fd_write match prespecified semantics",
                "passed": all(t["oracle_equal"] for t in trials),
            }
        ],
        "limitations": [
            "Bounded Core/WASI Preview1 cases; official upstream tests and complete admitted feature matrix remain separate obligations.",
            "Unrecognized nonzero exits are unknown outcomes, not traps.",
        ],
    }


JAVA_SOURCE = r"""import jdk.jfr.*;
import java.nio.file.*;
@Name("computeference.Phase") class Phase extends Event {
 String phase; long beginNs; long endNs; long checksum;
}
public class Trial {
 static volatile long sink;
 static long work(int n) { long x=0; for(int i=0;i<n;i++) x+=i; return x; }
 public static void main(String[] args) throws Exception {
  try(Recording recording=new Recording()) {
   recording.enable("jdk.GCPhasePause").withThreshold(java.time.Duration.ZERO);
   recording.enable("jdk.GarbageCollection"); recording.enable("jdk.Compilation");
   recording.enable("computeference.Phase"); recording.start();
   for(int phase=0;phase<3;phase++) {
    Phase event=new Phase();event.phase=phase==0?"warmup":"measurement";event.begin();
    event.beginNs=System.nanoTime(); long sum=0;
    for(int n=0;n<2000;n++) sum+=work(10000);
    byte[][] window=new byte[8][];
    for(int n=0;n<96;n++) {window[n%8]=new byte[1048576];window[n%8][0]=(byte)n;}
    sink=sum+window[7][0];System.gc();event.endNs=System.nanoTime();event.checksum=sum;
    event.end();event.commit();
    System.out.println("PHASE "+phase+" "+event.phase+" "+event.beginNs+" "+event.endNs+" "+sum);
   }
   recording.stop();recording.dump(Path.of(args[0]));
  }
 }
}"""


def duration_ns(value: str) -> int:
    """JFR JSON ISO seconds, preserving exact integer nanoseconds."""
    if not isinstance(value, str) or not re.fullmatch(r"PT[0-9]+(?:\.[0-9]{1,9})?S", value):
        raise ValueError("JFR duration must be nonnegative ISO seconds with <=9 fractional digits")
    return int(Decimal(value[2:-1]) * Decimal(10**9))


def parse_jfr(value: dict) -> dict:
    events = value.get("recording", {}).get("events")
    if not isinstance(events, list) or len(events) > 10000:
        raise ValueError("bounded JFR event list required")
    phases, pauses, collections, compilations = [], [], [], []
    for event in events:
        values = event.get("values", {})
        kind = event.get("type")
        if kind == "computeference.Phase":
            if (
                values.get("phase") not in ("warmup", "measurement")
                or type(values.get("beginNs")) is not int
                or type(values.get("endNs")) is not int
                or values["endNs"] < values["beginNs"]
            ):
                raise ValueError("invalid JFR phase clock or identity")
            phases.append(
                {
                    "phase": values["phase"],
                    "begin_ns": str(values["beginNs"]),
                    "end_ns": str(values["endNs"]),
                    "checksum": str(values.get("checksum")),
                    "clock_domain": "guest-process-System.nanoTime",
                }
            )
        elif kind == "jdk.GCPhasePause":
            pauses.append(
                {
                    "gc_id": values.get("gcId"),
                    "duration_ns": str(duration_ns(values["duration"])),
                    "start_time": values.get("startTime"),
                    "clock_domain": "JFR-recording-wallclock",
                }
            )
        elif kind == "jdk.GarbageCollection":
            collections.append(
                {"gc_id": values.get("gcId"), "name": values.get("name"), "cause": values.get("cause")}
            )
        elif kind == "jdk.Compilation":
            compilations.append(
                {
                    "compile_id": values.get("compileId"),
                    "succeeded": values.get("succeeded"),
                    "compiler": values.get("compiler"),
                }
            )
    return {
        "phases": phases,
        "gc_pauses": pauses,
        "collections": collections,
        "compilations": compilations,
        "clock_mapping": "no affine relation between System.nanoTime and JFR wallclock admitted",
    }


def jvm_trials(path: Path, run: Callable) -> dict:
    java, javac, jfr = _tool("java"), _tool("javac"), _tool("jfr")
    version = run([java, "-version"], timeout=5)
    if (
        not _complete(version)
        or re.search(r'(?:openjdk|java) version "25(?:\.|\")', version.get("stderr", "")) is None
    ):
        return {
            "assertions": [{"assertion": "selected OpenJDK25 version admitted", "passed": False}],
            "version": version,
            "trials": [],
        }
    source = path / "Trial.java"
    source.write_text(JAVA_SOURCE)
    build = run([javac, str(source)], timeout=20)
    trials = []
    if _complete(build):
        for repeat in range(2):
            recording = path / f"repeat-{repeat}.jfr"
            result = run(
                [java, "-Xms32m", "-Xmx32m", "-XX:+UseG1GC", "-cp", str(path), "Trial", str(recording)],
                timeout=30,
            )
            exported = run(
                [
                    jfr,
                    "print",
                    "--json",
                    "--events",
                    "computeference.Phase,jdk.GCPhasePause,jdk.GarbageCollection,jdk.Compilation",
                    str(recording),
                ],
                timeout=15,
            )
            observations, problem = {}, None
            try:
                if not _complete(result) or not _complete(exported):
                    raise ValueError("incomplete Java/JFR subprocess")
                observations = parse_jfr(json.loads(exported["stdout"]))
                if not recording.is_file() or recording.stat().st_size > 512 * 1024:
                    raise ValueError("raw JFR recording absent or exceeds512KiB evidence budget")
                raw = recording.read_bytes()
            except (ValueError, OSError) as error:
                problem, raw = str(error), b""
            trials.append(
                {
                    "event_kind": "jvm.fresh-process",
                    "repeat": repeat,
                    "observations": observations,
                    "execution": result,
                    "jfr_export": exported,
                    "error": problem,
                    "raw_recording": {
                        "encoding": "base64",
                        "payload": base64.b64encode(raw).decode(),
                        "bytes": len(raw),
                        "sha256": hashlib.sha256(raw).hexdigest(),
                    },
                    "oracle_checksum": "99990000000",
                }
            )
    passed = len(trials) == 2 and all(
        t["error"] is None
        and len(t["observations"]["phases"]) == 3
        and [p["phase"] for p in t["observations"]["phases"]] == ["warmup", "measurement", "measurement"]
        and all(p["checksum"] == t["oracle_checksum"] for p in t["observations"]["phases"])
        and t["observations"]["gc_pauses"]
        for t in trials
    )
    return {
        "family": "openjdk25-g1-jfr-v1",
        "version": version,
        "build": build,
        "trials": trials,
        "assertions": [
            {
                "assertion": "two fresh OpenJDK25 processes retain separate warmup/measurement phases, exact computation and attributed GC pauses",
                "passed": bool(passed),
            }
        ],
        "source_sha256": hashlib.sha256(JAVA_SOURCE.encode()).hexdigest(),
        "limitations": [
            "Prespecified allocation/System.gc workload; not production-tail or collector-wide qualification.",
            "Native durations include observer overhead; no overhead correction or performance superiority claimed.",
            "JFR clocks and System.nanoTime remain separate without calibration.",
        ],
    }


def run_language_trials(family: str, path: Path, run: Callable) -> dict:
    from active_computeference.lab import is_guest

    if not is_guest():
        return {
            "status": "unavailable",
            "executed": False,
            "reason": "native language trials require dedicated Linux VM",
        }
    from .compiler_refinement import alive2_trials

    families = {
        "compiler": compiler_trials,
        "wasm": wasm_trials,
        "jvm": jvm_trials,
        "csmith": csmith_trials,
        "alive2": alive2_trials,
    }
    if family not in families:
        raise ValueError("unknown predefined native language family")
    result = families[family](path, run)
    return {
        "schema_version": "1.0.0",
        "status": "completed",
        "executed": True,
        "outcome": "passed"
        if result["assertions"] and all(a["passed"] for a in result["assertions"])
        else "failed",
        "scientifically_qualified": False,
        **result,
    }


def csmith_trials(path: Path, run: Callable) -> dict:
    """Source-pinned Csmith stimuli; compiler differences remain unattributed."""
    csmith = _tool("csmith")
    compilers = {name: _tool(name) for name in ("clang", "gcc")}
    include = Path(csmith).resolve().parents[1] / "include/csmith-2.3.0"
    from .probes import ProbeUnavailable

    if not (include / "csmith.h").is_file():
        raise ProbeUnavailable("selected Csmith2.3.0 runtime headers are unavailable")
    headers = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(include.glob("*.h"))}
    trials = []
    for seed in (1, 2, 3):
        generated = run(
            [
                csmith,
                "--seed",
                str(seed),
                "--max-funcs",
                "3",
                "--max-block-depth",
                "3",
                "--max-array-dim",
                "2",
                "--max-array-len-per-dim",
                "8",
                "--no-pointers",
                "--no-unions",
                "--no-volatiles",
            ],
            timeout=20,
        )
        source = path / f"csmith-{seed}.c"
        executions, builds, failures = [], [], []
        if (
            _complete(generated)
            and generated["stdout"].startswith("/*")
            and '#include "csmith.h"' in generated["stdout"]
        ):
            source.write_text(generated["stdout"])
            for compiler, executable in compilers.items():
                for optimization in ("-O0", "-O2"):
                    binary = path / f"csmith-{seed}-{compiler}-{optimization[1:]}"
                    built = run(
                        [
                            executable,
                            "-std=c11",
                            optimization,
                            "-w",
                            "-I" + str(include),
                            str(source),
                            "-o",
                            str(binary),
                        ],
                        timeout=20,
                    )
                    builds.append({"compiler": compiler, "optimization": optimization, "receipt": built})
                    if not _complete(built):
                        failures.append(compiler + optimization + ": incomplete compilation")
                        continue
                    observed = run([str(binary)], timeout=5)
                    checksum = None
                    if _complete(observed) and re.fullmatch(
                        r"checksum = [0-9A-Fa-f]+\n?", observed["stdout"]
                    ):
                        checksum = observed["stdout"].strip().split(" = ")[1].upper()
                    else:
                        failures.append(compiler + optimization + ": missing or incomplete checksum")
                    executions.append(
                        {
                            "compiler": compiler,
                            "optimization": optimization,
                            "observed_checksum": checksum,
                            "receipt": observed,
                        }
                    )
        else:
            failures.append("generator did not return a complete admitted Csmith program")
        checksums = [e["observed_checksum"] for e in executions]
        comparison = (
            "inconclusive"
            if failures or len(checksums) != 4
            else "agreed"
            if len(set(checksums)) == 1
            else "discrepancy"
        )
        trials.append(
            {
                "event_kind": "compiler.csmith-checksum",
                "seed": seed,
                "generator": generated,
                "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest() if source.exists() else None,
                "builds": builds,
                "executions": executions,
                "comparison": comparison,
                "failures": failures,
                "regression_adoption": "not-requested",
            }
        )
    current_headers = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(include.glob("*.h"))
    }
    return {
        "family": "csmith-2.3.0-three-seed-differential-v1",
        "trials": trials,
        "runtime_headers": {"path": str(include), "files": headers, "unchanged": current_headers == headers},
        "assertions": [
            {
                "assertion": "three bounded source-pinned Csmith stimuli have complete matching clang/gcc O0/O2 native checksums",
                "passed": current_headers == headers and all(t["comparison"] == "agreed" for t in trials),
            }
        ],
        "limitations": [
            "Csmith candidate generation assumptions and bounded three-seed corpus; not a proof of defined behavior for every generated program.",
            "Matching compilers may share faults; checksum agreement is not full semantic equivalence.",
            "Nontermination/timeouts remain inconclusive observations; discrepancies remain unattributed and do not adopt regression tests.",
            "Bounded Alive2 remains a separate selected obligation.",
        ],
    }
