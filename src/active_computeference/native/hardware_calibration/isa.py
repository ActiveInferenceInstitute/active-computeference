"""Real Spike and QEMU-user numerical architectural calibration campaigns."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from .contracts import PARTITIONS, digest, envelope, exact_comparison, exact_words, integer_reference

OPERANDS = (
    ((0, 1), (0xFFFFFFFFFFFFFFFF, 2)),
    ((0x7FFFFFFFFFFFFFFF, 1), (0x8000000000000000, 0xFFFFFFFFFFFFFFFF)),
    ((0x1020304050607080, 0x9080706050403020), (0xFEDCBA9876543210, 0x0123456789ABCDEF)),
)


def qualification_operands(partition: str) -> tuple[tuple[int, int], ...]:
    """Frozen v2 fresh program inputs:24 distinct programs in each ISA/phase.

    Input generation is independent of both emitted assembly and its arithmetic
    oracle. Generating this catalogue never executes the reserved programs.
    """
    if partition not in PARTITIONS:
        raise ValueError("unknown architectural input partition")
    state = (0xB84C16D375E902AF, 0xA17F48C209E6DB35, 0xD692A8057C3E41BF)[PARTITIONS.index(partition)]
    pairs = []
    for _ in range(24):
        state = (6364136223846793005 * state + 1442695040888963407) & ((1 << 64) - 1)
        a = state
        state = (6364136223846793005 * state + 1442695040888963407) & ((1 << 64) - 1)
        pairs.append((a, state))
    return tuple(pairs)


def aarch64_source(a: int, b: int) -> str:
    return f""".globl _start
_start:
 ldr x10,={a}
 ldr x11,={b}
 adr x20,words
 add x12,x10,x11
 str x12,[x20]
 eor x13,x10,x11
 str x13,[x20,#8]
 lsl x13,x10,#7
 str x13,[x20,#16]
 cmp x10,x11
 b.lt 1f
 mov x13,#0
 b 2f
1: mov x13,#1
2: str x13,[x20,#24]
 adr x21,memory
 str x12,[x21]
 ldr x13,[x21]
 str x13,[x20,#32]
 ldrsb x13,[x21]
 str x13,[x20,#40]
 adr x21,output
 mov x22,#0
3: ldr x23,[x20,x22,lsl #3]
 mov x24,#60
4: lsr x25,x23,x24
 and x25,x25,#15
 cmp x25,#10
 add x26,x25,#48
 add x27,x25,#87
 csel x26,x26,x27,lo
 strb w26,[x21],#1
 subs x24,x24,#4
 b.ge 4b
 mov w26,#10
 strb w26,[x21],#1
 add x22,x22,#1
 cmp x22,#6
 b.ne 3b
 mov x0,#1
 adr x1,output
 mov x2,#102
 mov x8,#64
 svc #0
 cmp x0,#102
 cset x0,ne
 mov x8,#93
 svc #0
.section .data
.balign 8
words: .skip 48
memory: .skip 8
output: .skip 102
"""


def x86_source(a: int, b: int) -> str:
    return f""".globl _start
_start:
 movabs ${a},%r10
 movabs ${b},%r11
 lea words(%rip),%r8
 mov %r10,%r12
 add %r11,%r12
 mov %r12,(%r8)
 mov %r10,%r13
 xor %r11,%r13
 mov %r13,8(%r8)
 mov %r10,%r13
 shl $7,%r13
 mov %r13,16(%r8)
 cmp %r11,%r10
 jl 1f
 mov $0,%r13
 jmp 2f
1: mov $1,%r13
2: mov %r13,24(%r8)
 mov %r12,memory(%rip)
 mov memory(%rip),%r13
 mov %r13,32(%r8)
 movsbq memory(%rip),%r13
 mov %r13,40(%r8)
 lea output(%rip),%r9
 xor %r14,%r14
3: mov (%r8,%r14,8),%r12
 mov $60,%rcx
4: mov %r12,%rax
 shr %cl,%rax
 and $15,%rax
 cmp $10,%rax
 jb 5f
 add $87,%rax
 jmp 6f
5: add $48,%rax
6: mov %al,(%r9)
 inc %r9
 sub $4,%rcx
 jns 4b
 movb $10,(%r9)
 inc %r9
 inc %r14
 cmp $6,%r14
 jne 3b
 mov $1,%rax
 mov $1,%rdi
 lea output(%rip),%rsi
 mov $102,%rdx
 syscall
 cmp $102,%rax
 setne %dil
 movzbq %dil,%rdi
 mov $60,%rax
 syscall
.section .data
.balign 8
words: .skip 48
memory: .skip 8
output: .skip 102
"""


def run_alternative_isa(
    path: Path, run: Callable, *, qualification: bool = False, phase: str | None = None
) -> dict:
    from ..probes import _tool

    observations = []
    for architecture, target, emit in (
        ("aarch64", "aarch64-linux-gnu", aarch64_source),
        ("x86-64", "x86_64-linux-gnu", x86_source),
    ):
        emulator = _tool("qemu-aarch64" if architecture == "aarch64" else "qemu-x86_64")
        operand_groups = (
            tuple(qualification_operands(partition) for partition in PARTITIONS)
            if qualification
            else OPERANDS
        )
        for partition, operands in zip(PARTITIONS, operand_groups, strict=True):
            if phase is not None and partition != phase:
                continue
            for index, (a, b) in enumerate(operands):
                name = architecture + "-" + partition + "-" + str(index)
                source, binary = path / (name + ".S"), path / (name + ".elf")
                source.write_text(emit(a, b))
                compiled = run(
                    [
                        _tool("clang"),
                        "--target=" + target,
                        "-nostdlib",
                        "-static",
                        "-fuse-ld=lld",
                        str(source),
                        "-o",
                        str(binary),
                    ],
                    timeout=20,
                )
                item = {
                    "partition": partition,
                    "configuration": architecture,
                    "program_index": index,
                    "model_context": "aarch64" if architecture == "aarch64" else "x86_64",
                    "trial_unit": "one completed six-word program/state comparison",
                    "operands_uint64": [str(a), str(b)],
                    "source_sha256": digest(source),
                    "compile": compiled,
                }
                if compiled.get("outcome") != "passed":
                    item.update({"outcome": "failed", "reason": "declared target did not compile"})
                else:
                    observed = run([emulator, str(binary)], timeout=15)
                    item.update(
                        {
                            "target": observed,
                            "elf_sha256": digest(binary),
                            "expected_uint64": [str(word) for word in integer_reference(a, b)],
                        }
                    )
                    try:
                        words = exact_words(observed.get("stdout", ""), 6)
                        metric = exact_comparison(integer_reference(a, b), words)
                        item.update(
                            {
                                "observed_uint64": [str(word) for word in words],
                                "metric": metric,
                                "outcome": "completed"
                                if observed.get("outcome") == "passed" and metric["accepted"]
                                else "failed",
                            }
                        )
                    except ValueError as exc:
                        item.update({"outcome": "failed", "reason": str(exc)})
                observations.append(item)
    result = envelope("H02", observations)
    result["query"] = (
        "six exact unsigned64 architectural checkpoints: addition, XOR, shift, signed-branch, RAM load and sign-extended byte load"
    )
    result["capabilities_exercised"] = [
        "H02:" + name
        for name in (
            "aarch64-integer",
            "aarch64-branch",
            "aarch64-memory",
            "x86-64-integer",
            "x86-64-branch",
            "x86-64-memory",
            "declared-target-identities",
        )
    ]
    return result


def run_rv32i(path: Path, run: Callable, *, qualification: bool = False, phase: str | None = None) -> dict:
    """Retain original complete base/trap differential plus disjoint seed cases."""
    from ..probes import _tool
    from ..rv32i import RV32I
    from ..spike import BASE, SCRATCH, START, _assembly, load_elf_ram, parse_debug_values, probe_spike

    base = path / "base"
    base.mkdir()
    base_result = probe_spike(base, run)
    observations = []
    for partition, seed in zip(
        PARTITIONS, (0x13579BDF, 0xDEADBEEF, 0xC071B5E3 if qualification else 0x80FF00FE), strict=True
    ):
        if phase is not None and partition != phase:
            continue
        # Fixed recurrence only generates inputs; Spike independently executes
        # the compiled instructions. It is not a shared expected-value oracle.
        value, lines = seed, ["lui x1,0x80002"]
        for index in range(24):
            value = (1664525 * value + 1013904223) & 0xFFFFFFFF
            immediate = (value & 4095) - 2048
            register = 2 + index % 28
            lines.extend(
                [
                    f"addi x{register},x{max(2, register - 1)},{immediate}",
                    f"xori x{register},x{register},{-1 if index % 2 else 255}",
                    f"sw x{register},{4 * (index % 2)}(x1)",
                ]
            )
        lines += ["ebreak"]
        source, binary = path / (partition + ".S"), path / (partition + ".elf")
        source.write_text(_assembly("\n".join(lines)))
        compiled = run(
            [
                _tool("clang"),
                "--target=riscv32-none-elf",
                "-march=rv32i_zicsr",
                "-mabi=ilp32",
                "-nostdlib",
                "-fuse-ld=lld",
                "-Wl,-T," + str(base / "rv32i.ld"),
                "-Wl,--no-relax",
                str(source),
                "-o",
                str(binary),
            ],
            timeout=20,
        )
        item = {"partition": partition, "seed": seed, "compile": compiled, "source_sha256": digest(source)}
        if compiled.get("outcome") != "passed":
            item.update({"outcome": "failed", "reason": "RV32I fixture failed to compile"})
            observations.append(item)
            continue
        memory = load_elf_ram(binary.read_bytes())
        model = RV32I(memory, pc=START)
        model.registers[5] = START
        expected = []
        for _ in range(128):
            step = model.step().to_dict()
            trap = step["trap"]
            expected.append(
                {
                    "pc": step["pc_after"],
                    "registers": model.registers.copy(),
                    "memory": [
                        int.from_bytes(
                            memory.data[SCRATCH - BASE + offset : SCRATCH - BASE + offset + 4], "little"
                        )
                        for offset in (0, 4)
                    ],
                    "trap": trap,
                }
            )
            if trap:
                break
        debug = path / (partition + ".debug")
        snapshot = [
            "pc 0",
            *[f"reg 0 {index}" for index in range(32)],
            f"mem {SCRATCH:x}",
            f"mem {SCRATCH + 4:x}",
            "reg 0 mcause",
            "reg 0 mepc",
            "reg 0 mtval",
        ]
        debug.write_text(
            "\n".join(
                [f"until pc 0 {START:x}", *[line for _ in expected for line in ("rs 1", *snapshot)], "quit"]
            )
            + "\n"
        )
        target = run(
            [
                _tool("spike"),
                "--isa=RV32I",
                "--priv=mu",
                "-m0x80000000:0x10000",
                "-d",
                "--debug-cmd=" + str(debug),
                str(binary),
            ],
            timeout=20,
        )
        mismatches = []
        try:
            observed = parse_debug_values(target.get("stderr", ""), len(expected))
            for index, (want, got) in enumerate(zip(expected, observed, strict=True)):
                trap = want["trap"]
                if (
                    got[1:33] != want["registers"]
                    or got[33:35] != want["memory"]
                    or (
                        got[35:38] != [trap["cause"], trap["pc"], trap["value"]]
                        if trap
                        else got[0] != want["pc"]
                    )
                ):
                    mismatches.append(index)
            item.update(
                {
                    "observed_scalars": observed,
                    "expected_states": expected,
                    "metric": {
                        "units": "state snapshots",
                        "threshold": 0,
                        "mismatches": mismatches,
                        "value": len(mismatches),
                    },
                    "outcome": "completed"
                    if target.get("outcome") == "passed" and not mismatches
                    else "failed",
                }
            )
        except ValueError as exc:
            item.update({"outcome": "failed", "reason": str(exc)})
        item.update({"target": target, "elf_sha256": digest(binary)})
        observations.append(item)
    result = envelope("H01", observations)
    result.update(
        {
            "base_and_trap_differential": base_result,
            "query": "exact stepwise PC/GPR/RAM/trap state under RV32I; alignment behavior is the declared Spike EEI",
            "capabilities_exercised": [
                "H01:rv32i-unprivileged",
                "H01:architectural-state",
                "H01:alignment-and-traps",
                "H01:sail-or-spike-differential",
            ],
        }
    )
    return result
