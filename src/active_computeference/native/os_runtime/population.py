"""Prespecified native query populations; contexts never pool unlike trials."""

from __future__ import annotations

import hashlib

CONTEXTS = {
    "H09": ("valid_pipe_read", "invalid_descriptor_read"),
    "H10": ("traced_sched_yield_call",),
    "H11": ("permitted_read", "write_to_readonly"),
    "H12": ("durably_acknowledged_crash_recovery",),
    "H13": ("flush", "invalid_admin_opcode"),
    "H14": ("unauthorized_mode000_open",),
    "S01": (
        "gcc_gcc_O0",
        "gcc_gcc_O2",
        "clang_clang_O0",
        "clang_clang_O2",
        "gcc_clang_O0",
        "gcc_clang_O2",
        "clang_gcc_O0",
        "clang_gcc_O2",
    ),
    "S02": ("G1_32m", "Serial_64m"),
    "S03": ("i32_add", "i32_mul", "i32_xor", "i32_div_u_nonzero", "i32_div_u_zero"),
}
MINIMUM = {
    "H09": 128,
    "H10": 32,
    "H11": 128,
    "H12": 4,
    "H13": 128,
    "H14": 128,
    "S01": 48,
    "S02": 8,
    "S03": 128,
}
GROUPS = ("fit", "validation", "heldout")


def yield_count(group: str) -> int:
    return 40 + 16 * GROUPS.index(group)


def h09_bytes(group: str) -> list[int]:
    state = (0x51A50009 + 0x10000 * GROUPS.index(group)) % 2**32
    values = []
    for index in range(256):
        if index == 128:
            state = ((0x51A50009 + 0x10000 * GROUPS.index(group)) % 2**32) ^ 0x82D01357
        state = (state * 1664525 + 1013904223) % 2**32
        values.append(state >> 24)
    return values


def abi_seeds(group: str, context: str) -> list[int]:
    """48 distinct fresh uint64 calls per build context; no repeated outputs."""
    if group not in GROUPS or context not in CONTEXTS["S01"]:
        raise ValueError("declared ABI group/context required")
    values = []
    for index in range(MINIMUM["S01"]):
        source = f"active-computeference-abi-v5:{group}:{context}:{index}".encode()
        value = int.from_bytes(hashlib.sha256(source).digest()[:8], "big")
        if value in values:
            raise ValueError("prespecified ABI seed collision")
        values.append(value)
    return values


def wasm_inputs(group: str, context: str) -> list[tuple[int, int]]:
    """Distinct fresh calls within each separately declared Core operation."""
    if group not in GROUPS or context not in CONTEXTS["S03"]:
        raise ValueError("declared Wasm group/context required")
    result = []
    for index in range(MINIMUM["S03"]):
        source = f"active-computeference-core-v5:{group}:{context}:{index}".encode()
        raw = hashlib.sha256(source).digest()
        left, right = int.from_bytes(raw[:4], "big"), int.from_bytes(raw[4:8], "big")
        if context == "i32_div_u_zero":
            right = 0
        elif context == "i32_div_u_nonzero":
            right |= 1
        if (left, right) in result:
            raise ValueError("prespecified Wasm call collision")
        result.append((left, right))
    return result
