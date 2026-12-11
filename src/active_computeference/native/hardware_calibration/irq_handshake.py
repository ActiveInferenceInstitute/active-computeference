"""Pure admission of the bounded EL0 wait for a delivered completion IRQ.

These are raw synchronization witnesses, not an inferred IRQ latency or an
alternative to the declared source-EL0, ABI, queue and native-process checks.
"""

from __future__ import annotations

import re

WAIT_BUDGET = 100_000_000


def audit_el0_irq_handshake(text: str, descriptor_count: int) -> dict:
    if not isinstance(text, str) or len(text) > 65536:
        raise ValueError("bounded actual IRQ transcript required")
    if type(descriptor_count) is not int or not 1 <= descriptor_count <= 8:
        raise ValueError("admitted split-queue descriptor count required")
    fields = (
        "AC_EL0_IRQ_WAIT_INITIAL",
        "AC_EL0_IRQ_WAIT_REMAINING",
        "AC_EL0_IRQ_SEEN_AT_SVC",
        "AC_IRQ_COUNT",
        "AC_IRQ_ID",
        "AC_EXPECTED_IRQ",
        "AC_IRQ_SOURCE_MODE",
        "AC_SVC_SOURCE_MODE",
        "AC_USED_AT_IRQ",
        "AC_IRQ_STATUS",
    )
    actual = {}
    for field in fields:
        rows = [row for row in text.splitlines() if row.startswith(field + "=")]
        if len(rows) != 1 or re.fullmatch(field + r"=[0-9a-f]{16}", rows[0]) is None:
            raise ValueError("one exact uint64 IRQ witness required: " + field)
        actual[field] = int(rows[0].split("=", 1)[1], 16)
    if (
        actual["AC_EL0_IRQ_WAIT_INITIAL"] != WAIT_BUDGET
        or not 0 < actual["AC_EL0_IRQ_WAIT_REMAINING"] <= WAIT_BUDGET
        or not 0 < actual["AC_EL0_IRQ_SEEN_AT_SVC"] <= actual["AC_IRQ_COUNT"]
        or actual["AC_IRQ_ID"] != 79
        or actual["AC_EXPECTED_IRQ"] != 79
        or actual["AC_IRQ_SOURCE_MODE"] != 0
        or actual["AC_SVC_SOURCE_MODE"] != 0
        or actual["AC_USED_AT_IRQ"] != descriptor_count
        or actual["AC_IRQ_STATUS"] & 1 != 1
    ):
        raise ValueError("delivered completion IRQ must be observed at EL0 before bounded SVC transfer")
    positions = {field: text.index(field + "=") for field in fields}
    if not (
        positions["AC_EL0_IRQ_WAIT_INITIAL"]
        < positions["AC_EL0_IRQ_WAIT_REMAINING"]
        < positions["AC_EL0_IRQ_SEEN_AT_SVC"]
        < positions["AC_IRQ_COUNT"]
        < positions["AC_IRQ_SOURCE_MODE"]
        < positions["AC_SVC_SOURCE_MODE"]
    ):
        raise ValueError("actual IRQ wait/SVC and subsequent driver snapshot order required")
    return {
        "outcome": "passed",
        "raw_uint64": {name: str(value) for name, value in actual.items()},
        "wait_iterations_consumed": str(WAIT_BUDGET - actual["AC_EL0_IRQ_WAIT_REMAINING"]),
        "units": "bounded native poll iterations; no time conversion",
    }
