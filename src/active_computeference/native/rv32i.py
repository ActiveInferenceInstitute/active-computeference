"""An executable RV32I unprivileged integer profile.

All 40 base instruction mnemonics are decoded from their instruction bits.
Architectural arithmetic uses 32-bit bit vectors; memory is byte addressed and
little endian. IALIGN=32, misaligned data accesses trap, and execution begins in
U mode. CSR, compressed, floating point, atomic and privileged instructions are
outside this profile. ECALL/EBREAK report precise traps rather than invoking a
host operation. FENCE has an observable ordering event; this single-hart model
does not claim to implement multicore RVWMO or device memory ordering.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

MASK32 = 0xFFFFFFFF


def unsigned(value: int) -> int:
    return value & MASK32


def signed(value: int, width: int = 32) -> int:
    value &= (1 << width) - 1
    return value - (1 << width) if value & (1 << (width - 1)) else value


@dataclass(frozen=True)
class RVTrap:
    cause: int
    name: str
    pc: int
    value: int


class MemoryAccessError(Exception):
    """An unmapped or denied access, with no implied host-memory access."""

    def __init__(self, address: int, operation: str):
        self.address = unsigned(address)
        self.operation = operation
        super().__init__(f"{operation} access outside mapped memory at 0x{self.address:08x}")


class ByteMemory:
    """One bounded RAM region. Permissions apply to entire region, never host RAM."""

    def __init__(
        self,
        size: int = 65536,
        base: int = 0,
        *,
        readable: bool = True,
        writable: bool = True,
        executable: bool = True,
    ):
        if type(size) is not int or type(base) is not int or size <= 0 or size > 64 * 1024 * 1024:
            raise ValueError("RAM size must be 1..67108864 bytes")
        if base < 0 or base + size > 1 << 32:
            raise ValueError("RAM region must fit in RV32 address space")
        self.base, self.size = base, size
        self.readable, self.writable, self.executable = readable, writable, executable
        self.data = bytearray(size)

    def _offset(self, address: int, width: int, operation: str) -> int:
        if type(address) is not int or type(width) is not int:
            raise ValueError("memory address and width must be exact integers")
        if width not in (1, 2, 4) or address < self.base or address + width > self.base + self.size:
            raise MemoryAccessError(address, operation)
        allowed = {"fetch": self.executable, "read": self.readable, "write": self.writable}[operation]
        if not allowed:
            raise MemoryAccessError(address, operation)
        return address - self.base

    def read(self, address: int, width: int, *, instruction: bool = False) -> int:
        offset = self._offset(address, width, "fetch" if instruction else "read")
        return int.from_bytes(self.data[offset : offset + width], "little")

    def write(self, address: int, width: int, value: int) -> None:
        offset = self._offset(address, width, "write")
        self.data[offset : offset + width] = (value & ((1 << (8 * width)) - 1)).to_bytes(width, "little")

    def load(self, data: bytes, address: int | None = None) -> None:
        """Initialize a program image, independent of runtime write permission."""
        address = self.base if address is None else address
        if address < self.base or address + len(data) > self.base + self.size:
            raise MemoryAccessError(address, "write")
        self.data[address - self.base : address - self.base + len(data)] = data


@dataclass(frozen=True)
class StepResult:
    sequence: int
    pc_before: int
    pc_after: int
    instruction: int | None
    mnemonic: str | None
    retired: bool
    register_writes: dict[int, int] = field(default_factory=dict)
    events: tuple[dict[str, Any], ...] = ()
    trap: RVTrap | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class RV32I:
    """Single-hart exact functional machine, with explicit memory/trap ports."""

    PROFILE = "rv32i-u-ialign32-misaligned-trap-v1"
    MNEMONICS = frozenset(
        "LUI AUIPC JAL JALR BEQ BNE BLT BGE BLTU BGEU LB LH LW LBU LHU SB SH SW ADDI SLTI SLTIU XORI ORI ANDI SLLI SRLI SRAI ADD SUB SLL SLT SLTU XOR SRL SRA OR AND FENCE ECALL EBREAK".split()
    )

    def __init__(self, memory: ByteMemory | None = None, *, pc: int = 0):
        self.memory = memory if memory is not None else ByteMemory()
        self.reset(pc=pc)

    def reset(self, *, pc: int = 0) -> None:
        if type(pc) is not int or pc < 0 or pc > MASK32:
            raise ValueError("PC must be an unsigned 32-bit address")
        self.pc = pc
        self.registers = [0] * 32
        self.sequence = 0
        self.retired = 0
        self.trap: RVTrap | None = None

    def observe(self) -> dict[str, Any]:
        return {
            "profile": self.PROFILE,
            "pc": self.pc,
            "registers": self.registers.copy(),
            "retired": self.retired,
            "trap": asdict(self.trap) if self.trap else None,
        }

    def checkpoint(self) -> dict[str, Any]:
        return {
            **self.observe(),
            "sequence": self.sequence,
            "memory": bytes(self.memory.data).hex(),
            "memory_base": self.memory.base,
            "memory_size": self.memory.size,
            "memory_permissions": [self.memory.readable, self.memory.writable, self.memory.executable],
        }

    def restore(self, checkpoint: dict[str, Any]) -> None:
        if (
            checkpoint.get("profile") != self.PROFILE
            or checkpoint.get("memory_base") != self.memory.base
            or checkpoint.get("memory_size") != self.memory.size
        ):
            raise ValueError("checkpoint profile/memory mismatch")
        if checkpoint.get("memory_permissions") != [
            self.memory.readable,
            self.memory.writable,
            self.memory.executable,
        ]:
            raise ValueError("checkpoint memory protection profile mismatch")
        registers = checkpoint.get("registers")
        if (
            not isinstance(registers, list)
            or len(registers) != 32
            or any(type(x) is not int or not 0 <= x <= MASK32 for x in registers)
            or registers[0] != 0
        ):
            raise ValueError("invalid checkpoint registers")
        memory = bytes.fromhex(checkpoint["memory"])
        if len(memory) != self.memory.size:
            raise ValueError("checkpoint RAM size mismatch")
        pc, sequence, retired = checkpoint["pc"], checkpoint["sequence"], checkpoint["retired"]
        if (
            type(pc) is not int
            or not 0 <= pc <= MASK32
            or type(sequence) is not int
            or type(retired) is not int
            or not 0 <= retired <= sequence
        ):
            raise ValueError("invalid checkpoint counters")
        trap = RVTrap(**checkpoint["trap"]) if checkpoint.get("trap") else None
        self.pc, self.sequence, self.retired = pc, sequence, retired
        self.registers = registers.copy()
        self.memory.data[:] = memory
        self.trap = trap

    def clear_trap(self, *, pc: int | None = None) -> None:
        self.trap = None
        if pc is not None:
            if type(pc) is not int or not 0 <= pc <= MASK32:
                raise ValueError("invalid PC")
            self.pc = pc

    def step(self) -> StepResult:
        if self.trap is not None:
            raise RuntimeError("machine is trapped; explicitly clear trap or reset before stepping")
        if len(self.registers) != 32:
            raise ValueError("architectural registers must be exact unsigned 32-bit values")
        # Keep every embedding-boundary check while avoiding a generator resume
        # for every register at every instruction (measured Python 3.15 hotspot).
        for index in range(1, 32):
            value = self.registers[index]
            if type(value) is not int or not 0 <= value <= MASK32:
                raise ValueError("architectural registers must be exact unsigned 32-bit values")
        # x0 is architecturally fixed even if an embedding client mutated the list.
        self.registers[0] = 0
        before, sequence = self.pc, self.sequence
        self.sequence += 1
        events: list[dict[str, Any]] = []
        word: int | None = None
        mnemonic: str | None = None
        writes: dict[int, int] = {}

        def emit(kind: str, **payload: Any) -> None:
            idx = len(events)
            request = kind == "memory.request"
            response = kind == "memory.response"
            memory = request or response
            operation = payload.get("operation")
            events.append(
                {
                    "component_id": "rv32i.cpu",
                    "profile_id": self.PROFILE,
                    "event_id": f"rv32i:{sequence}:{idx}",
                    "transaction_id": f"rv32i:{sequence}:{'fetch' if operation == 'fetch' else 'data'}"
                    if memory
                    else f"rv32i:{sequence}",
                    "source": "rv32i.memory" if response else "rv32i.cpu",
                    "destination": "rv32i.memory"
                    if request
                    else "rv32i.cpu"
                    if response
                    else "trace-observer",
                    "causal_parents": [f"rv32i:{sequence}:{idx - 1}"] if idx else [],
                    "kind": kind,
                    "local_sequence": sequence,
                    "clock_domain": "instruction",
                    "logical_time": sequence,
                    "privilege": "U",
                    **payload,
                }
            )

        def fail(cause: int, name: str, value: int) -> StepResult:
            self.trap = RVTrap(cause, name, before, unsigned(value))
            emit("trap", cause=cause, outcome=name, value=unsigned(value))
            return StepResult(sequence, before, before, word, mnemonic, False, {}, tuple(events), self.trap)

        if before % 4:
            return fail(0, "instruction-address-misaligned", before)
        emit(
            "memory.request",
            operation="fetch",
            address=before,
            address_space="physical",
            width_bits=32,
            endianness="little",
        )
        try:
            word = self.memory.read(before, 4, instruction=True)
        except MemoryAccessError:
            emit("memory.response", operation="fetch", outcome="access-fault")
            return fail(1, "instruction-access-fault", before)
        emit("memory.response", operation="fetch", value=word, width_bits=32, outcome="ok")
        opcode, rd, funct3 = word & 0x7F, (word >> 7) & 31, (word >> 12) & 7
        rs1, rs2, funct7 = (word >> 15) & 31, (word >> 20) & 31, (word >> 25) & 127
        a, b = self.registers[rs1], self.registers[rs2]
        imm_i = signed(word >> 20, 12)
        next_pc = unsigned(before + 4)
        result: int | None = None
        memory_op: tuple[str, int, int, int] | None = None

        if opcode == 0x37:
            mnemonic, result = "LUI", word & 0xFFFFF000
        elif opcode == 0x17:
            mnemonic, result = "AUIPC", before + (word & 0xFFFFF000)
        elif opcode == 0x6F:
            imm = (
                ((word >> 31) << 20)
                | (((word >> 12) & 255) << 12)
                | (((word >> 20) & 1) << 11)
                | (((word >> 21) & 1023) << 1)
            )
            mnemonic, result, next_pc = "JAL", before + 4, unsigned(before + signed(imm, 21))
        elif opcode == 0x67 and funct3 == 0:
            mnemonic, result, next_pc = "JALR", before + 4, unsigned(a + imm_i) & ~1
        elif opcode == 0x63 and funct3 in (0, 1, 4, 5, 6, 7):
            imm = (
                ((word >> 31) << 12)
                | (((word >> 7) & 1) << 11)
                | (((word >> 25) & 63) << 5)
                | (((word >> 8) & 15) << 1)
            )
            options = {
                0: ("BEQ", a == b),
                1: ("BNE", a != b),
                4: ("BLT", signed(a) < signed(b)),
                5: ("BGE", signed(a) >= signed(b)),
                6: ("BLTU", a < b),
                7: ("BGEU", a >= b),
            }
            mnemonic, taken = options[funct3]
            if taken:
                next_pc = unsigned(before + signed(imm, 13))
        elif opcode == 0x03 and funct3 in (0, 1, 2, 4, 5):
            mnemonic, width = {0: ("LB", 1), 1: ("LH", 2), 2: ("LW", 4), 4: ("LBU", 1), 5: ("LHU", 2)}[funct3]
            memory_op = ("read", unsigned(a + imm_i), width, funct3)
        elif opcode == 0x23 and funct3 in (0, 1, 2):
            imm = signed(((word >> 25) << 5) | ((word >> 7) & 31), 12)
            mnemonic, width = {0: ("SB", 1), 1: ("SH", 2), 2: ("SW", 4)}[funct3]
            memory_op = ("write", unsigned(a + imm), width, b)
        elif opcode == 0x13:
            if funct3 == 0:
                mnemonic, result = "ADDI", a + imm_i
            elif funct3 == 2:
                mnemonic, result = "SLTI", int(signed(a) < imm_i)
            elif funct3 == 3:
                mnemonic, result = "SLTIU", int(a < unsigned(imm_i))
            elif funct3 == 4:
                mnemonic, result = "XORI", a ^ unsigned(imm_i)
            elif funct3 == 6:
                mnemonic, result = "ORI", a | unsigned(imm_i)
            elif funct3 == 7:
                mnemonic, result = "ANDI", a & unsigned(imm_i)
            elif funct3 == 1 and funct7 == 0:
                mnemonic, result = "SLLI", a << rs2
            elif funct3 == 5 and funct7 in (0, 0x20):
                mnemonic = "SRAI" if funct7 else "SRLI"
                result = (signed(a) if funct7 else a) >> rs2
        elif opcode == 0x33:
            if funct7 == 0:
                mnemonic, result = {
                    0: ("ADD", a + b),
                    1: ("SLL", a << (b & 31)),
                    2: ("SLT", int(signed(a) < signed(b))),
                    3: ("SLTU", int(a < b)),
                    4: ("XOR", a ^ b),
                    5: ("SRL", a >> (b & 31)),
                    6: ("OR", a | b),
                    7: ("AND", a & b),
                }[funct3]
            elif funct7 == 0x20 and funct3 in (0, 5):
                mnemonic, result = ("SUB", a - b) if funct3 == 0 else ("SRA", signed(a) >> (b & 31))
        elif opcode == 0x0F and funct3 == 0 and (word >> 28) == 0:
            mnemonic = "FENCE"
            emit(
                "ordering.fence",
                predecessor=(word >> 24) & 15,
                successor=(word >> 20) & 15,
                semantics="single-hart-observation-only",
            )
        elif word in (0x00000073, 0x00100073):
            mnemonic = "ECALL" if word == 0x73 else "EBREAK"
            return fail(
                8 if word == 0x73 else 3,
                "environment-call-from-U" if word == 0x73 else "breakpoint",
                0 if word == 0x73 else before,
            )

        if mnemonic is None:
            return fail(2, "illegal-instruction", word)
        if next_pc % 4:
            return fail(0, "instruction-address-misaligned", next_pc)
        if memory_op is not None:
            operation, address, width, extra = memory_op
            if address % width:
                return fail(
                    4 if operation == "read" else 6,
                    f"{'load' if operation == 'read' else 'store'}-address-misaligned",
                    address,
                )
            emit(
                "memory.request",
                operation=operation,
                address=address,
                address_space="physical",
                width_bits=width * 8,
                endianness="little",
                **({"value": extra & ((1 << (8 * width)) - 1)} if operation == "write" else {}),
            )
            try:
                if operation == "read":
                    loaded = self.memory.read(address, width)
                    result = signed(loaded, width * 8) if extra in (0, 1) else loaded
                    emit(
                        "memory.response",
                        operation=operation,
                        value=loaded,
                        width_bits=width * 8,
                        outcome="ok",
                    )
                else:
                    self.memory.write(address, width, extra)
                    emit("memory.response", operation=operation, outcome="ok")
            except MemoryAccessError:
                emit("memory.response", operation=operation, outcome="access-fault")
                return fail(
                    5 if operation == "read" else 7,
                    f"{'load' if operation == 'read' else 'store'}-access-fault",
                    address,
                )
        if result is not None and rd != 0:
            self.registers[rd] = unsigned(result)
            writes[rd] = self.registers[rd]
        self.registers[0] = 0
        self.pc = next_pc
        self.retired += 1
        emit(
            "instruction.retire",
            mnemonic=mnemonic,
            pc_before=before,
            pc_after=next_pc,
            register_writes=writes,
        )
        return StepResult(sequence, before, next_pc, word, mnemonic, True, writes, tuple(events))

    def run(self, max_steps: int = 1000) -> list[StepResult]:
        if type(max_steps) is not int or not 0 <= max_steps <= 1_000_000:
            raise ValueError("max_steps must be bounded by 1000000")
        trace = []
        for _ in range(max_steps):
            result = self.step()
            trace.append(result)
            if result.trap:
                break
        return trace
