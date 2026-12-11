"""Prespecified gem5 instruction/cycle and herd memory-outcome campaigns."""

from __future__ import annotations

import itertools
import json
import re
from pathlib import Path
from typing import Callable

from .contracts import PARTITIONS, digest, envelope

COUNTS = ((64, 256), (128,), (384, 512))


def retirement_windows(text: str, period_ticks: int, window_cycles: int = 16) -> dict:
    """Count actual retired instructions in disjoint simulator clock windows."""
    if (
        type(period_ticks) is not int
        or period_ticks <= 0
        or type(window_cycles) is not int
        or not 1 <= window_cycles <= 1024
        or len(text) > 16 * 1024 * 1024
    ):
        raise ValueError("invalid bounded retirement trace/window contract")
    ticks = [int(value) for value in re.findall(r"(?m)^O3PipeView:retire:([0-9]+):store:[0-9]+$", text)]
    ticks = sorted(tick for tick in ticks if tick > 0)
    if not ticks or len(ticks) > 100000 or any(tick % period_ticks for tick in ticks):
        raise ValueError("retirement trace is absent or disagrees with the declared CPU clock")
    width = period_ticks * window_cycles
    first = ticks[0] // width * width
    count = (ticks[-1] - first) // width + 1
    if count > 100000:
        raise ValueError("retirement window count exceeds the bounded budget")
    counts = [0] * count
    for tick in ticks:
        counts[(tick - first) // width] += 1
    return {
        "clock_period_ticks": period_ticks,
        "window_cycles": window_cycles,
        "first_tick": first,
        "last_tick": first + count * width,
        "retirement_deltas": counts,
        "retired_instruction_total": sum(counts),
        "zero_retirement_windows": sum(value == 0 for value in counts),
        "trace_complete": True,
    }


def loop_source(iterations: int) -> str:
    if type(iterations) is not int or not 1 <= iterations <= 1024:
        raise ValueError("bounded gem5 iteration count required")
    return f""".globl _start
_start:
 adrp x2,scratch
 add x2,x2,:lo12:scratch
 str xzr,[x2]
 mov x1,#{iterations}
1: ldr x0,[x2]
 add x0,x0,#1
 str x0,[x2]
 subs x1,x1,#1
 b.ne 1b
 ldr x0,[x2]
 adrp x1,output
 add x1,x1,:lo12:output
 mov x3,#60
2: lsr x4,x0,x3
 and x4,x4,#15
 cmp x4,#10
 add x5,x4,#48
 add x6,x4,#87
 csel x5,x5,x6,lo
 strb w5,[x1]
 add x1,x1,#1
 subs x3,x3,#4
 b.ge 2b
 mov w5,#10
 strb w5,[x1]
 mov x0,#1
 adrp x1,output
 add x1,x1,:lo12:output
 mov x2,#17
 mov x8,#64
 svc #0
 mov x0,#0
 mov x8,#93
 svc #0
.section .data
.balign 64
scratch: .xword 0
output: .skip 17
"""


def fit_affine(points: list[tuple[int, int]]) -> tuple[float, float]:
    if len(points) != 2 or points[0][0] == points[1][0]:
        raise ValueError("cycle projection requires exactly two distinct fit workloads")
    (x0, y0), (x1, y1) = points
    slope = (y1 - y0) / (x1 - x0)
    return y0 - slope * x0, slope


def store_buffer_outcomes(initial: int, *, fenced: bool) -> list[list[int]]:
    """Independent finite state enumeration for the bounded two-thread SB test.

    Fenced executions enumerate all program-order-preserving interleavings.
    Without fences each thread's store may remain buffered past its load.
    This deliberately covers this SB family, not a general RVWMO model.
    """
    if type(initial) is not int or not 0 <= initial <= 100:
        raise ValueError("unsupported bounded litmus initial value")
    outcomes = set()
    for order in itertools.permutations(("s0", "l0", "s1", "l1")):
        if fenced and (order.index("s0") > order.index("l0") or order.index("s1") > order.index("l1")):
            continue
        x = y = initial
        a = b = None
        for event in order:
            if event == "s0":
                x = initial + 1
            elif event == "s1":
                y = initial + 1
            elif event == "l0":
                a = y
            else:
                b = x
        outcomes.add((a, b))
    return [list(pair) for pair in sorted(outcomes)]


def herd_states(text: str) -> list[list[int]]:
    pairs = []
    for line in text.splitlines():
        match = re.fullmatch(r"0:x4=([0-9]+); 1:x4=([0-9]+);?", line.strip())
        if match:
            pairs.append([int(value) for value in match.groups()])
    if not pairs or len(pairs) != len({tuple(pair) for pair in pairs}):
        raise ValueError("herd transcript has missing or duplicate exact state observations")
    return sorted(pairs)


def run_simulation(
    profile: str, path: Path, run: Callable, *, qualification: bool = False, phase: str | None = None
) -> dict:
    if profile == "H04":
        result = run_ordering(path, run, qualification=qualification, phase=phase)
        from .coherence import collect_coherence, collect_weak_litmus

        result["observations"].extend(collect_coherence(path, run, qualification=qualification, phase=phase))
        result["observations"].extend(
            collect_weak_litmus(path, run, qualification=qualification, phase=phase)
        )
        result["remaining_capability_gaps"] = [
            "Bounded shared-line/ordering witnesses require independent native assessment; arbitrary coherence executions and physical behavior remain outside scope"
        ]
        return result
    from ..microarchitecture import _guest_exit, _statistics
    from ..probes import ProbeUnavailable, _tool

    executable = Path(_tool("gem5.opt")).resolve()
    config = executable.parents[2] / "configs/deprecated/example/se.py"
    if not config.is_file():
        raise ProbeUnavailable("pinned gem5 source configuration is unavailable")
    observations = []
    for configuration, options in (("o3-classic", ["--caches", "--l2cache"]), ("o3-ruby", ["--ruby"])):
        fit_points = []
        for partition, counts in zip(
            PARTITIONS, (*COUNTS[:2], (640, 768)) if qualification else COUNTS, strict=True
        ):
            if phase is not None and partition != phase:
                continue
            for count in counts:
                name = configuration + "-" + str(count)
                source, binary = path / (name + ".S"), path / (name + ".elf")
                source.write_text(loop_source(count))
                compiled = run(
                    [
                        _tool("clang"),
                        "--target=aarch64-linux-gnu",
                        "-nostdlib",
                        "-static",
                        "-fuse-ld=lld",
                        "-Wl,--no-relax",
                        str(source),
                        "-o",
                        str(binary),
                    ],
                    timeout=20,
                )
                item = {
                    "partition": partition,
                    "configuration": configuration,
                    "iterations": count,
                    "source_sha256": digest(source),
                    "compile": compiled,
                    "reference_values": {"final_memory_word": count, "retired_instructions": 5 * count + 177},
                    "oracle": {
                        "role": "independent static control-flow arithmetic and target exit predicate",
                        "source": "five retired instructions per loop; four setup, one final RAMload, three formattersetup,16×ten formatterloop andnine final committed instructions; both syscall SVCs take synchronous traps and do not retire; explicit store/add avoids hidden postindex microops; linker relaxation disabled",
                    },
                }
                if compiled.get("outcome") != "passed":
                    item.update({"outcome": "failed", "reason": "gem5 workload compile failed"})
                    observations.append(item)
                    continue
                out = path / name
                target = run(
                    [
                        str(executable),
                        "--outdir=" + str(out),
                        "--debug-flags=O3PipeView",
                        "--debug-file=retirement.trace",
                        str(config),
                        "--cpu-type=ArmO3CPU",
                        "--num-cpus=1",
                        "--mem-size=64MiB",
                        "--maxinsts=10000",
                        "--cmd=" + str(binary),
                        *options,
                    ],
                    timeout=70,
                )
                stats = _statistics(out / "stats.txt")
                trace_path = out / "retirement.trace"
                window_observation = None
                trace_error = None
                try:
                    configuration_document = json.loads((out / "config.json").read_text())
                    cpu_configuration = configuration_document["system"]["cpu"]
                    if isinstance(cpu_configuration, list):
                        cpu_configuration = cpu_configuration[0]
                    clock_domain = cpu_configuration["clk_domain"]
                    if isinstance(clock_domain, str):
                        clock_configuration = configuration_document
                        for name in clock_domain.split("."):
                            clock_configuration = clock_configuration[name]
                    else:
                        clock_configuration = clock_domain
                    period = clock_configuration["clock"][0]
                    window_observation = retirement_windows(trace_path.read_text(), period)
                except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
                    trace_error = str(exc)
                state = _guest_exit(target)
                instructions = stats.get("simInsts", stats.get("sim_insts"))
                cycles = stats.get("system.cpu.numCycles")
                if cycles is None:
                    cycles = next((value for key, value in stats.items() if key.endswith(".numCycles")), None)
                final_words = re.findall(r"(?m)^[0-9a-f]{16}$", target.get("stdout", ""))
                final_memory = int(final_words[0], 16) if len(final_words) == 1 else None
                valid = (
                    state["accepted"]
                    and instructions == 5 * count + 177
                    and type(cycles) is int
                    and cycles > 0
                    and final_memory == count
                )
                item.update(
                    {
                        "target": target,
                        "guest_exit": state,
                        "elf_sha256": digest(binary),
                        "config_sha256": digest(out / "config.json")
                        if (out / "config.json").is_file()
                        else None,
                        "statistics_sha256": digest(out / "stats.txt")
                        if (out / "stats.txt").is_file()
                        else None,
                        "simulated_statistics": stats,
                        "retirement_windows": window_observation,
                        "retirement_trace_error": trace_error,
                        "retirement_trace_sha256": digest(trace_path) if trace_path.is_file() else None,
                        "retirement_trace": trace_path.read_text()
                        if trace_path.is_file() and trace_path.stat().st_size <= 16 * 1024 * 1024
                        else None,
                        "actual_observables": {
                            "retired_instructions": instructions,
                            "simulated_cycles": cycles,
                            "final_memory_word": final_memory,
                            "exit_code": state["simulated_exit_status"],
                        },
                        "outcome": "completed" if valid else "failed",
                        "metric": {
                            "retired_instruction_error": None
                            if type(instructions) is not int
                            else instructions - (5 * count + 177),
                            "threshold": 0,
                            "units": "instructions",
                        },
                    }
                )
                if valid and partition == "fit":
                    fit_points.append((count, cycles))
                if partition != "fit" and len(fit_points) == 2 and type(cycles) is int:
                    intercept, slope = fit_affine(fit_points)
                    prediction = intercept + slope * count
                    relative_error = abs(prediction - cycles) / cycles
                    item["performance_projection"] = {
                        "family": "affine workload-conditioned simulated cycles",
                        "fit_points": fit_points,
                        "prediction_cycles": prediction,
                        "observed_cycles": cycles,
                        "absolute_relative_error": relative_error,
                        "prespecified_max_relative_error": 0.10,
                        "accepted": relative_error <= 0.10,
                        "physical_timing_claim": False,
                    }
                observations.append(item)
    result = envelope("H03", observations)
    result.update(
        {
            "query": "retired instruction count and workload-conditioned gem5 simulated cycle projection",
            "source_configuration_sha256": digest(config),
            "capabilities_exercised": [
                "H03:pinned-gem5-cpu-configuration",
                "H03:architectural-correspondence",
                "H03:scoped-performance-projection",
            ],
        }
    )
    return result


def run_ordering(path: Path, run: Callable, *, qualification: bool = False, phase: str | None = None) -> dict:
    from ..probes import _tool

    observations = []
    for partition, initial in zip(PARTITIONS, (0, 7, 23 if qualification else 11), strict=True):
        if phase is not None and partition != phase:
            continue
        for fenced in (False, True):
            source = path / (partition + ("-fenced" if fenced else "-plain") + ".litmus")
            middle = "fence rw,rw | fence rw,rw ;\n" if fenced else ""
            source.write_text(
                f"RISCV SB\n{{ x={initial}; y={initial}; 0:x1=x; 0:x3=y; 1:x1=y; 1:x3=x; }}\nP0 | P1 ;\nli x2,{initial + 1} | li x2,{initial + 1} ;\nsw x2,0(x1) | sw x2,0(x1) ;\n"
                + middle
                + f"lw x4,0(x3) | lw x4,0(x3) ;\nexists (0:x4={initial} /\\ 1:x4={initial})\n"
            )
            target = run([_tool("herd7"), "-model", "riscv.cat", str(source)], timeout=30)
            expected = store_buffer_outcomes(initial, fenced=fenced)
            item = {
                "partition": partition,
                "fenced": fenced,
                "initial_value": initial,
                "source_sha256": digest(source),
                "target": target,
                "reference_values": expected,
                "oracle": {
                    "role": "independent exhaustive bounded operational store-buffer/interleaving enumeration",
                    "source": "four memory events; full fences impose store-before-load visibility in this test family",
                },
                "capabilities": [
                    "H04:herd-memory-model-litmus",
                    "H04:separate-coherence-ordering-obligations",
                ],
                "native_clauses": [
                    {
                        "url": "https://docs.riscv.org/reference/isa/unpriv/rvwmo.html",
                        "clause": "preserved program order and global memory order; scoped two-thread store buffering",
                    }
                ],
            }
            try:
                actual = herd_states(target.get("stdout", ""))
                item.update(
                    {
                        "actual_observables": actual,
                        "metric": {
                            "outcome_set_symmetric_difference": sorted(
                                set(map(tuple, actual)) ^ set(map(tuple, expected))
                            ),
                            "threshold": 0,
                            "units": "outcomes",
                        },
                        "outcome": "completed"
                        if target.get("outcome") == "passed" and actual == expected
                        else "failed",
                        "negative_control": {
                            "intervention": "admit forbidden initial/initial state into fenced outcome set",
                            "detected": not fenced or [initial, initial] not in actual,
                        },
                    }
                )
            except ValueError as exc:
                item.update({"outcome": "inconclusive", "reason": str(exc)})
            observations.append(item)
    result = envelope(
        "H04",
        observations,
        gaps=[
            "paired multi-agent gem5 Ruby coherence invariant and shared-memory ownership witness is not supplied by herd enumeration"
        ],
    )
    result.update(
        {
            "query": "exact allowed/forbidden observation sets, separate from coherence",
            "capabilities_exercised": [
                "H04:herd-memory-model-litmus",
                "H04:separate-coherence-ordering-obligations",
            ],
        }
    )
    return result
