"""Two active gem5 Ruby CPUs exchange one shared cache line with barriers."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from .contracts import PARTITIONS, digest, exact_comparison, exact_words
from .isa import aarch64_source


def shared_source(value: int) -> str:
    if type(value) is not int or not 0 < value < 65535:
        raise ValueError("bounded shared-memory value required")
    # Reuse only deterministic formatting/exit scaffolding, never the independent
    # expected-value calculation or the shared-memory workload semantics.
    formatter = (
        " adr x21,output\n"
        + aarch64_source(0, 0).split(" adr x21,output\n", 1)[1].split(".section .data\n", 1)[0]
    )
    formatter = formatter.replace("mov x8,#93", "mov x8,#94")
    return (
        f""".globl _start
_start:
 ldr x0,=0x50f00
 adr x1,child_stack_top
 mov x2,#0
 mov x3,#0
 mov x4,#0
 mov x8,#220
 svc #0
 cbz x0,child
 adr x20,words
 mov x28,#0
 adr x21,flag1
1: ldr x22,[x21]
 add x28,x28,#1
 cbz x22,1b
 dmb ish
 adr x21,shared
 ldr x23,[x21]
 str x23,[x20]
 add x23,x23,#1
 str x23,[x21]
 dmb ish
 adr x21,flag2
 mov x22,#1
 str x22,[x21]
 adr x21,done
2: ldr x22,[x21]
 cbz x22,2b
 dmb ish
 adr x21,child_observed
 ldr x23,[x21]
 str x23,[x20,#8]
 adr x21,shared
 ldr x23,[x21]
 str x23,[x20,#16]
 mov x23,#{value}
 str x23,[x20,#24]
 mov x23,#{value + 1}
 str x23,[x20,#32]
 mov x23,#1
 str x23,[x20,#40]
"""
        + formatter
        + f"""child:
 adr x21,shared
 mov x22,#{value}
 str x22,[x21]
 dmb ish
 adr x21,flag1
 mov x22,#1
 str x22,[x21]
 adr x21,flag2
3: ldr x22,[x21]
 cbz x22,3b
 dmb ish
 adr x21,shared
 ldr x22,[x21]
 adr x21,child_observed
 str x22,[x21]
 dmb ish
 adr x21,done
 mov x22,#1
 str x22,[x21]
 mov x0,#0
 mov x8,#93
 svc #0
.section .data
.balign 64
shared: .xword 0
flag1: .xword 0
flag2: .xword 0
done: .xword 0
child_observed: .xword 0
.balign 8
words: .skip 48
output: .skip 102
.balign 16
child_stack: .skip 16384
child_stack_top:
"""
    )


def litmus_source(value: int) -> str:
    if type(value) is not int or not 0 < value < 65535:
        raise ValueError("bounded litmus store value required")
    formatter = (
        " adr x21,output\n"
        + aarch64_source(0, 0).split(" adr x21,output\n", 1)[1].split(".section .data\n", 1)[0]
    )
    formatter = formatter.replace("mov x8,#93", "mov x8,#94")
    return (
        f""".globl _start
_start:
 ldr x0,=0x50f00
 adr x1,child_stack_top
 mov x2,#0
 mov x3,#0
 mov x4,#0
 mov x8,#220
 svc #0
 cbz x0,child
 adr x21,ready
1: ldr x22,[x21]
 cbz x22,1b
 dmb ish
 adr x21,start
 mov x22,#1
 str x22,[x21]
 dmb ish
 adr x21,x
 mov x22,#{value}
 str x22,[x21]
 adr x21,y
 ldr x23,[x21]
 adr x20,words
 str x23,[x20]
 adr x21,done
2: ldr x22,[x21]
 cbz x22,2b
 dmb ish
 adr x21,child_observed
 ldr x23,[x21]
 str x23,[x20,#8]
 adr x21,x
 ldr x23,[x21]
 str x23,[x20,#16]
 adr x21,y
 ldr x23,[x21]
 str x23,[x20,#24]
 mov x23,#{value}
 str x23,[x20,#32]
 mov x23,#1
 str x23,[x20,#40]
"""
        + formatter
        + f"""child:
 adr x21,ready
 mov x22,#1
 str x22,[x21]
 dmb ish
 adr x21,start
3: ldr x22,[x21]
 cbz x22,3b
 dmb ish
 adr x21,y
 mov x22,#{value}
 str x22,[x21]
 adr x21,x
 ldr x23,[x21]
 adr x21,child_observed
 str x23,[x21]
 dmb ish
 adr x21,done
 mov x22,#1
 str x22,[x21]
 mov x0,#0
 mov x8,#93
 svc #0
.section .data
.balign 64
x: .xword 0
.balign 64
y: .xword 0
.balign 64
ready: .xword 0
start: .xword 0
done: .xword 0
child_observed: .xword 0
.balign 8
words: .skip 48
output: .skip 102
.balign 16
child_stack: .skip 16384
child_stack_top:
"""
    )


def collect_weak_litmus(
    path: Path, run: Callable, *, qualification: bool = False, phase: str | None = None
) -> list[dict]:
    import re

    from ..microarchitecture import _guest_exit, _statistics
    from ..probes import _tool

    executable = Path(_tool("gem5.opt")).resolve()
    config = executable.parents[2] / "configs/deprecated/example/se.py"
    observations = []
    for partition, value in zip(PARTITIONS, (17, 93, 227 if qualification else 211), strict=True):
        if phase is not None and partition != phase:
            continue
        name = "ruby-litmus-" + partition
        source, binary, litmus = path / (name + ".S"), path / (name + ".elf"), path / (name + ".litmus")
        source.write_text(litmus_source(value))
        litmus.write_text(
            f"AArch64 SB\n{{ x=0; y=0; 0:X1=x; 0:X3=y; 1:X1=y; 1:X3=x; }}\nP0 | P1 ;\nMOV W2,#{value} | MOV W2,#{value} ;\nSTR W2,[X1] | STR W2,[X1] ;\nLDR W4,[X3] | LDR W4,[X3] ;\nexists (0:X4=0 /\\ 1:X4=0)\n"
        )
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
        reference = run([_tool("herd7"), "-model", "aarch64.cat", str(litmus)], timeout=30)
        allowed = sorted(
            [int(a), int(b)]
            for a, b in re.findall(r"(?im)^0:X4=([0-9]+); 1:X4=([0-9]+);?$", reference.get("stdout", ""))
        )
        expected_allowed = [[0, 0], [0, value], [value, 0], [value, value]]
        item = {
            "partition": partition,
            "configuration": "two-core-ArmO3CPU-CHI-Ruby-store-buffering-litmus",
            "store_value": value,
            "compile": compiled,
            "source_sha256": digest(source),
            "reference_values": {"allowed_outcomes": expected_allowed, "weak_allowed_outcome": [0, 0]},
            "independent_reference_run": reference,
            "herd_allowed_outcomes": allowed,
            "capabilities": [
                "H04:gem5-ruby-coherence",
                "H04:herd-memory-model-litmus",
                "H04:separate-coherence-ordering-obligations",
            ],
            "native_clauses": [
                {
                    "url": "https://www.gem5.org/documentation/general_docs/ruby/CHI/",
                    "clause": "two-core shared-memory target under CHI",
                },
                {
                    "url": "https://github.com/herd/herdtools7/blob/master/herd/libdir/aarch64.cat",
                    "clause": "Armv8 allowed store-buffering outcomes for two stores/loads",
                },
            ],
            "oracle": {
                "role": "independent herd AArch64 allowed-outcome enumeration and bounded store-buffer reference",
                "source": "separately executed architectural memory model, not a distribution inferred from its solution count",
            },
        }
        if (
            compiled.get("outcome") != "passed"
            or reference.get("outcome") != "passed"
            or allowed != expected_allowed
        ):
            observations.append(
                {
                    **item,
                    "outcome": "failed",
                    "reason": "native workload or independent allowed-outcome reference admission failed",
                }
            )
            continue
        out = path / name
        target = run(
            [
                str(executable),
                "--outdir=" + str(out),
                str(config),
                "--cpu-type=ArmO3CPU",
                "--num-cpus=2",
                "--mem-size=64MiB",
                "--maxinsts=1000000",
                "--cmd=" + str(binary),
                "--ruby",
            ],
            timeout=80,
        )
        lines = re.findall(r"(?m)^[0-9a-f]{16}$", target.get("stdout", ""))
        try:
            words = exact_words("\n".join(lines) + "\n", 6)
            pair = words[:2]
            valid = (
                pair in allowed and words[2:] == [value, value, value, 1] and _guest_exit(target)["accepted"]
            )
            item.update(
                {
                    "outcome": "completed" if valid else "failed",
                    "actual_observables": {
                        "completed_litmus_pair": pair,
                        "architectural_words": [str(word) for word in words],
                        "pair_code": (2 * int(pair[0] == value) + int(pair[1] == value))
                        if pair in allowed
                        else None,
                    },
                    "target": target,
                    "statistics": _statistics(out / "stats.txt"),
                    "elf_sha256": digest(binary),
                    "scope": "one actual completed two-thread litmus per workload; allowed set enumeration is not empirical frequency data",
                }
            )
        except ValueError as exc:
            item.update({"outcome": "inconclusive", "reason": str(exc), "target": target})
        observations.append(item)
    return observations


def collect_coherence(
    path: Path, run: Callable, *, qualification: bool = False, phase: str | None = None
) -> list[dict]:
    from ..microarchitecture import _guest_exit, _statistics
    from ..probes import _tool

    executable = Path(_tool("gem5.opt")).resolve()
    config = executable.parents[2] / "configs/deprecated/example/se.py"
    observations = []
    for partition, value in zip(PARTITIONS, (17, 93, 227 if qualification else 211), strict=True):
        if phase is not None and partition != phase:
            continue
        name = "ruby-shared-" + partition
        source, binary = path / (name + ".S"), path / (name + ".elf")
        source.write_text(shared_source(value))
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
        expected = [value, value + 1, value + 1, value, value + 1, 1]
        item = {
            "partition": partition,
            "configuration": "two-core-ArmO3CPU-CHI-Ruby-shared-line-handoff",
            "compile": compiled,
            "source_sha256": digest(source),
            "reference_values": [str(number) for number in expected],
            "capabilities": ["H04:gem5-ruby-coherence", "H04:separate-coherence-ordering-obligations"],
            "native_clauses": [
                {
                    "url": "https://www.gem5.org/documentation/general_docs/ruby/CHI/",
                    "clause": "CHI Ruby cache coherence on a shared line; separately ordered two-thread handoff",
                }
            ],
            "oracle": {
                "role": "independent exact shared-memory ownership arithmetic plus QEMU-user architectural execution",
                "source": "child publishesA; parent acquiresA,publishesA+1; child acquiresA+1; exact six state words",
            },
        }
        if compiled.get("outcome") != "passed":
            observations.append(
                {**item, "outcome": "failed", "reason": "two-thread Ruby workload compile failed"}
            )
            continue
        reference_run = run([_tool("qemu-aarch64"), str(binary)], timeout=10)
        out = path / name
        target = run(
            [
                str(executable),
                "--outdir=" + str(out),
                str(config),
                "--cpu-type=ArmO3CPU",
                "--num-cpus=2",
                "--mem-size=64MiB",
                "--maxinsts=1000000",
                "--cmd=" + str(binary),
                "--ruby",
            ],
            timeout=80,
        )
        stats = _statistics(out / "stats.txt")
        try:
            expected_words = exact_words(reference_run.get("stdout", ""), 6)
            observed = exact_words(target.get("stdout", "").split("AC_WORDS_BEGIN\n")[-1], 6)
        except ValueError:
            # gem5 emits simulator startup/exit lines around guest stdout.
            import re

            words = re.findall(r"(?m)^[0-9a-f]{16}$", target.get("stdout", ""))
            try:
                expected_words = exact_words(reference_run.get("stdout", ""), 6)
                observed = exact_words("\n".join(words) + "\n", 6)
            except ValueError as exc:
                observations.append(
                    {
                        **item,
                        "outcome": "inconclusive",
                        "reason": str(exc),
                        "target": target,
                        "independent_reference_run": reference_run,
                        "statistics": stats,
                    }
                )
                continue
        metric = exact_comparison(expected, observed)
        matched = (
            metric["accepted"]
            and expected_words == expected
            and reference_run.get("outcome") == "passed"
            and _guest_exit(target)["accepted"]
        )
        item.update(
            {
                "outcome": "completed" if matched else "failed",
                "actual_observables": [str(number) for number in observed],
                "independent_reference_run": reference_run,
                "target": target,
                "metric": metric,
                "statistics": stats,
                "elf_sha256": digest(binary),
                "config_sha256": digest(out / "config.json") if (out / "config.json").is_file() else None,
                "limitations": [
                    "single shared cache line, two threads, explicit barriers and one ownership handoff; not arbitrary CHI executions or physical coherence"
                ],
            }
        )
        observations.append(item)
    return observations
