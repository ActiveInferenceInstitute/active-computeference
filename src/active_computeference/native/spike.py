"""Exact RV32I step differential against independently built official Spike.

The privileged boot shim only enters U mode and supplies a trap vector/PMP RAM.
It is excluded from the RV32I profile. Trap comparison uses mcause/mepc/mtval;
the U-mode adapter deliberately does not simulate privileged trap dispatch.
"""

from __future__ import annotations

import hashlib
import re
import struct
from pathlib import Path
from typing import Any, Callable

from .rv32i import RV32I, ByteMemory

BASE = 0x80000000
START = BASE + 0x100
SCRATCH = BASE + 0x2000

# Executed paths cover every base mnemonic across the normal and trap cases.
BODY = """lui x1,0x80002
auipc x2,0
addi x3,x0,-1
slli x4,x3,31
srli x5,x3,31
srai x6,x3,31
slti x7,x3,0
sltiu x8,x3,1
xori x9,x3,-1
ori x10,x0,5
andi x11,x3,255
add x12,x3,x10
sub x13,x10,x3
sll x14,x10,x5
slt x15,x3,x10
sltu x16,x3,x10
xor x17,x3,x10
srl x18,x3,x5
sra x19,x3,x5
or x20,x10,x11
and x21,x10,x11
sw x3,0(x1)
sb x10,4(x1)
sh x11,6(x1)
lb x22,0(x1)
lh x23,0(x1)
lw x24,0(x1)
lbu x25,0(x1)
lhu x26,0(x1)
beq x0,x0,1f
addi x0,x0,1
1: bne x3,x0,2f
addi x0,x0,1
2: blt x3,x0,3f
addi x0,x0,1
3: bge x0,x3,4f
addi x0,x0,1
4: bltu x0,x3,5f
addi x0,x0,1
5: bgeu x3,x0,6f
addi x0,x0,1
6: jal x27,7f
addi x0,x0,1
7: auipc x28,0
addi x28,x28,16
jalr x29,0(x28)
addi x0,x0,1
fence rw,rw
ebreak
"""


def load_elf_ram(data: bytes) -> ByteMemory:
    """Load bounded little-endian ELF32 PT_LOAD RAM, without executing host code."""
    if len(data) < 52 or data[:7] != b"\x7fELF\x01\x01\x01":
        raise ValueError("expected ELF32 little-endian executable")
    machine = struct.unpack_from("<H", data, 18)[0]
    offset = struct.unpack_from("<I", data, 28)[0]
    size, count = struct.unpack_from("<HH", data, 42)
    if machine != 243 or size != 32 or count > 64 or offset + size * count > len(data):
        raise ValueError("invalid RISC-V ELF32 program-header table")
    memory = ByteMemory(65536, BASE)
    loaded = False
    for index in range(count):
        kind, fileoff, virtual, physical, filesz, memsz, flags, alignment = struct.unpack_from(
            "<8I", data, offset + size * index
        )
        if kind != 1:
            continue
        if filesz > memsz or fileoff + filesz > len(data):
            raise ValueError("invalid ELF load-segment extent")
        if virtual < BASE:
            # The linker may map its ELF headers one page before the selected RAM.
            if flags & 1:
                raise ValueError("executable ELF segment outside selected RAM")
            continue
        if virtual + memsz > BASE + memory.size:
            raise ValueError("ELF load segment exceeds selected RAM")
        memory.load(data[fileoff : fileoff + filesz], virtual)
        loaded = True
    if not loaded:
        raise ValueError("ELF has no selected RAM segment")
    return memory


def parse_debug_values(text: str, snapshots: int) -> list[list[int]]:
    # Selected Spike debug commands each emit exactly one hexadecimal scalar.
    values = [int(match, 16) for match in re.findall(r"(?m)^0x([0-9a-fA-F]{8,16})\s*$", text)]
    width = 38  # PC, all 32 GPRs, two XLEN32 scratch words, mcause, mepc, mtval.
    if len(values) != width * snapshots:
        raise ValueError(f"Spike scalar transcript has {len(values)} values; expected {width * snapshots}")
    return [values[index : index + width] for index in range(0, len(values), width)]


def _assembly(body: str) -> str:
    return (
        """.section .text
.globl _start
_start:
"""
        + "\n".join(f" addi x{register},zero,0" for register in range(1, 32))
        + """
 li t0,-1
 csrw pmpaddr0,t0
 li t0,31
 csrw pmpcfg0,t0
 csrw mstatus,zero
 la t0,trap_target
 csrw mtvec,t0
 la t0,test_start
 csrw mepc,t0
 mret
.org 0x100
test_start:
"""
        + body
        + """\n.org 0x800
trap_target: j trap_target
"""
    )


def probe_spike(path: Path, run: Callable) -> dict[str, Any]:
    from active_computeference.lab import is_guest

    from .probes import ProbeUnavailable, _check, _tool

    if not is_guest():
        raise ProbeUnavailable("Spike differential requires the admitted dedicated Linux VM")
    spike, clang = _tool("spike"), _tool("clang")
    linker = path / "rv32i.ld"
    linker.write_text(
        "OUTPUT_ARCH(riscv)\nENTRY(_start)\nPHDRS { text PT_LOAD FLAGS(5); }\n"
        "SECTIONS { . = 0x80000000; .text : { *(.text*) } :text }\n"
    )
    cases = {
        "base-instructions": BODY,
        "ecall": "ecall\n",
        "illegal": ".word 0xffffffff\n",
        "load-misaligned": "lui x1,0x80002\nlw x2,1(x1)\n",
        "store-misaligned": "lui x1,0x80002\nsw x2,1(x1)\n",
        "instruction-misaligned": "jal x1,2\n",
    }
    receipts, mnemonics = [], set()
    for name, body in cases.items():
        source, executable, command = path / f"{name}.S", path / f"{name}.elf", path / f"{name}.debug"
        source.write_text(_assembly(body))
        compiled = run(
            [
                clang,
                "--target=riscv32-none-elf",
                "-march=rv32i_zicsr",
                "-mabi=ilp32",
                "-nostdlib",
                "-fuse-ld=lld",
                "-Wl,-T," + str(linker),
                "-Wl,--no-relax",
                str(source),
                "-o",
                str(executable),
            ],
            timeout=20,
        )
        if compiled["outcome"] != "passed":
            raise ProbeUnavailable("independent Spike differential ELF fixture did not compile")
        memory = load_elf_ram(executable.read_bytes())
        machine = RV32I(memory, pc=START)
        # The shim leaves t0=test_start; all remaining GPRs start at zero.
        machine.registers[5] = START
        expected = []
        for _ in range(256):
            step = machine.step()
            mnemonics.add(step.mnemonic)
            expected.append(
                {
                    "step": step.to_dict(),
                    "registers": machine.registers.copy(),
                    "scratch": str(
                        int.from_bytes(memory.data[SCRATCH - BASE : SCRATCH - BASE + 8], "little")
                    ),
                }
            )
            if step.trap:
                break
        else:
            raise ValueError("bounded RV32I fixture failed to trap")
        snapshot = [
            "pc 0",
            *[f"reg 0 {register}" for register in range(32)],
            f"mem {SCRATCH:x}",
            f"mem {SCRATCH + 4:x}",
            "reg 0 mcause",
            "reg 0 mepc",
            "reg 0 mtval",
        ]
        command.write_text(
            "\n".join(
                [f"until pc 0 {START:x}", *[line for _ in expected for line in ["rs 1", *snapshot]], "quit"]
            )
            + "\n"
        )
        executed = run(
            [
                spike,
                "--isa=RV32I",
                "--priv=mu",
                "-m0x80000000:0x10000",
                "-d",
                "--debug-cmd=" + str(command),
                str(executable),
            ],
            timeout=15,
        )
        mismatch = []
        try:
            observed = parse_debug_values(executed["stderr"], len(expected))
            for index, (want, got) in enumerate(zip(expected, observed, strict=True)):
                step = want["step"]
                trap = step["trap"]
                observed_scratch = got[33] | (got[34] << 32)
                same = got[1:33] == want["registers"] and observed_scratch == int(want["scratch"])
                same = same and (
                    (got[35:38] == [trap["cause"], trap["pc"], trap["value"]])
                    if trap
                    else got[0] == step["pc_after"]
                )
                if not same:
                    mismatch.append(
                        {
                            "step": index,
                            "expected": want,
                            "observed": {
                                "pc": got[0],
                                "registers": got[1:33],
                                "scratch": str(observed_scratch),
                                "trap_csrs": got[35:38],
                            },
                        }
                    )
        except ValueError as error:
            observed = []
            mismatch.append({"transcript_error": str(error)})
        receipts.append(
            {
                "case": name,
                "matched": executed["outcome"] == "passed" and not mismatch,
                "steps": len(expected),
                "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                "elf_sha256": hashlib.sha256(executable.read_bytes()).hexdigest(),
                "linker_script_sha256": hashlib.sha256(linker.read_bytes()).hexdigest(),
                "expected": expected,
                "observed_scalars": observed,
                "mismatches": mismatch,
            }
        )
    return {
        "assertions": [
            *[
                _check(
                    "independent Spike exact step/register/memory/trap agreement: " + case["case"],
                    case["matched"],
                )
                for case in receipts
            ],
            _check(
                "executed differential covers all 40 RV32I base mnemonics",
                RV32I.MNEMONICS.issubset(mnemonics),
            ),
        ],
        "cases": receipts,
        "executed_mnemonics": sorted(mnemonics - {None}),
        "exact_encoding": "scratch is a decimal uint64 string; PC/GPR/CSR transcript scalars are uint32 JSON integers",
        "evidence_plane": "reference-comparison",
        "target_kind": "reference",
        "scope": "bounded U-mode RV32I exact functional step/register/memory and six trap cases against official Spike; privileged shim excluded; no timing, multicore, RVWMO, physical or complete ISA conformance claim",
    }
