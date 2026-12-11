"""Independent procfs witnesses for owned read/futex blocked-state admission."""

from __future__ import annotations

import json
import re

CALLS = {
    "H09": ("signal-interrupt-blocked-read", 63, "pipe"),
    "H10": ("futex-wait-blocked-before-wake", 98, "futex"),
}
FIELDS = {
    "profile_id",
    "case_id",
    "requested_pid",
    "requested_tid",
    "pid",
    "tid",
    "syscall_nr",
    "expected_syscall_nr",
    "state",
    "wchan",
    "observed",
    "poll_count",
    "begin_ns",
    "observed_ns",
    "deadline_ns",
    "args_uint64",
    "stack_pointer_uint64",
    "program_counter_uint64",
} | {prefix + str(index) + "_uint64" for prefix in ("arg", "expected_arg") for index in range(3)}


def _uint64(value):
    if not isinstance(value, str) or not re.fullmatch(r"0|[1-9][0-9]{0,19}", value) or int(value) >= 2**64:
        raise ValueError("native procfs arguments require exact bounded decimal uint64 strings")
    return int(value)


def assess_release(text: str) -> dict:
    """Owned writer cannot run until the parent has recorded the empty poll."""
    reference = {"poll_before_release": 0, "parent_release_count": 1, "child_consumed_count": 1}
    reasons, rows = [], []
    try:
        rows = [json.loads(line[11:]) for line in text.splitlines() if line.startswith("AC_RELEASE=")]
        fields = {
            "profile_id",
            "case_id",
            "parent_pid",
            "child_pid",
            "poll_before_release",
            "parent_release_count",
            "child_consumed_count",
            "begin_ns",
            "released_ns",
            "end_ns",
        }
        if len(rows) != 1 or set(rows[0]) != fields:
            raise ValueError("one exact native parent-release witness required")
        row = rows[0]
        if (
            row["profile_id"] != "H09"
            or row["case_id"] != "blocking-parent-release"
            or any(type(row[key]) is not int for key in fields - {"profile_id", "case_id"})
            or not 0 < row["parent_pid"] < 2**31
            or not 0 < row["child_pid"] < 2**31
            or row["parent_pid"] == row["child_pid"]
            or not 0 <= row["begin_ns"] <= row["released_ns"] <= row["end_ns"]
            or any(row[key] != value for key, value in reference.items())
        ):
            reasons.append("actual owned empty-poll/release/consumption identities or ordering differ")
    except (ValueError, KeyError, TypeError) as error:
        reasons.append("native release witness admission: " + str(error))
    return {
        "outcome": "passed" if not reasons else "failed",
        "observed": rows,
        "reference": reference,
        "reasons": reasons,
        "reference_role": "independent exact owned-process poll-before-release/token-consumption causal protocol",
    }


def assess(text: str, profile: str) -> dict:
    if profile not in CALLS:
        raise ValueError("fixed Linux AArch64 read/futex profile required")
    reasons, rows = [], []
    case, syscall, channel = CALLS[profile]
    reference = {
        "case_id": case,
        "Linux_AArch64_syscall": syscall,
        "state": "S",
        "wchan_contains": channel,
        "owned_target": "actual Tgid/Pid equal the requested fresh child/thread identities",
        "arguments": "exact actual syscall arguments equal the separately announced intended read/futex call",
        "observation_budget_ns": 2_000_000_000,
    }
    try:
        rows = [json.loads(line[11:]) for line in text.splitlines() if line.startswith("AC_BLOCKED=")]
        if len(rows) != 1 or set(rows[0]) != FIELDS:
            raise ValueError("exactly one complete blocked-state witness required")
        row = rows[0]
        if row["profile_id"] != profile or row["case_id"] != case or row["observed"] is not True:
            reasons.append("required native blocked-state observation was not admitted")
        if any(
            type(row[name]) is not int or not 1 <= row[name] < 2**31
            for name in ("pid", "tid", "requested_pid", "requested_tid", "poll_count")
        ):
            reasons.append("owned process/thread and observation counts are not exact positive integers")
        if row["pid"] != row["requested_pid"] or row["tid"] != row["requested_tid"]:
            reasons.append("observed procfs process/thread differs from the owned requested target")
        if any(
            type(row[name]) is not int or row[name] != syscall
            for name in ("syscall_nr", "expected_syscall_nr")
        ):
            reasons.append("actual blocked syscall differs from the declared Linux AArch64 ABI")
        args = row["args_uint64"]
        if not isinstance(args, list) or len(args) != 6:
            raise ValueError("all six actual procfs syscall arguments must be retained")
        values = [_uint64(value) for value in args]
        expected = [_uint64(row["expected_arg" + str(index) + "_uint64"]) for index in range(3)]
        if any(
            _uint64(row["arg" + str(index) + "_uint64"]) != values[index] or values[index] != expected[index]
            for index in range(3)
        ):
            reasons.append("blocked native arguments differ from the intended owned operation")
        if profile == "H09" and (values[0] >= 2**31 or values[1] == 0 or values[2] != 1):
            reasons.append(
                "blocked read requires the owned descriptor, announced non-null buffer and one byte"
            )
        if profile == "H10" and (
            values[0] == 0 or values[0] % 4 or values[1:3] != [128, 0] or values[3] != 0
        ):
            reasons.append(
                "blocked futex requires the aligned owned word, WAIT_PRIVATE, value0 and no timeout"
            )
        _uint64(row["stack_pointer_uint64"])
        _uint64(row["program_counter_uint64"])
        if (
            row["state"] != "S"
            or not isinstance(row["wchan"], str)
            or not re.fullmatch(r"[A-Za-z0-9_]{1,95}", row["wchan"])
            or channel not in row["wchan"]
        ):
            reasons.append("owned target was not observed sleeping in the declared pipe/futex kernel wait")
        if any(
            type(row[name]) is not int or row[name] < 0 for name in ("begin_ns", "observed_ns", "deadline_ns")
        ):
            reasons.append("native observation clock brackets require exact nonnegative nanoseconds")
        elif not (
            row["begin_ns"] <= row["observed_ns"] <= row["deadline_ns"]
            and row["deadline_ns"] - row["begin_ns"] == 2_000_000_000
        ):
            reasons.append("blocked-state observation was outside its bounded native clock window")
    except (ValueError, KeyError, TypeError, IndexError) as error:
        reasons.append("blocked-state witness admission: " + str(error))
    return {
        "outcome": "passed" if not reasons else "failed",
        "observed": rows,
        "reference": reference,
        "reasons": reasons,
        "reference_role": "independent exact procfs syscall/status/wchan parser under the declared Linux AArch64 ABI; observed state, not a userspace sleep assumption",
    }
