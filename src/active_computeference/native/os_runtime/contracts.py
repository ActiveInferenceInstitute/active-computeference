"""Prespecified observation contracts. Native outputs never supply reference values."""

from __future__ import annotations

import json
import re

# The selected target is Linux AArch64's asm-generic errno ABI. References must
# retain that ABI when its raw observations are inspected on another host OS.
LINUX_ERRNO = {"EBADF": 9, "EAGAIN": 11, "EACCES": 13, "ETIMEDOUT": 110}

GROUPS = ("fit", "validation", "heldout")
EXACT = {
    "H09": {
        "pipe-read-count": 1,
        "pipe-read-byte": 81,
        "pipe-eof": 0,
        "badfd-return": -1,
        "badfd-errno": LINUX_ERRNO["EBADF"],
        "signal-count": 1,
        "blocking-before-write": 0,
        "parent-release-count": 1,
        "child-consumed-count": 1,
        "blocking-release-count": 1,
        "blocking-release-byte": 66,
        "wait-exit-status": 23,
        "descriptor-reused": 1,
        "signal-interrupt-blocked-read": 0,
        "blocked-read-address-receipt-bytes": 8,
    },
    "H10": {
        "scheduler-policy": 0,
        "futex-mismatch-return": -1,
        "futex-mismatch-errno": LINUX_ERRNO["EAGAIN"],
        "futex-timeout-return": -1,
        "futex-timeout-errno": LINUX_ERRNO["ETIMEDOUT"],
        "futex-woken-count": 1,
        "futex-wait-result": 0,
        "timerfd-read-bytes": 8,
        "timerfd-expirations": 1,
    },
    "H11": {
        "cow-child": 0,
        "cow-parent-byte": 41,
        "mprotect-return": 0,
        "protection-write-signal": -11,
        "revocation-return": 0,
        "revoked-read-signal": -11,
        "shared-alias-byte": 77,
    },
    "H14": {
        "dac-denial": 0,
        "capability-drop-dac": 0,
        "owner-allow-bytes": 6,
        "uts-namespace-isolation": 0,
        "pid-namespace-init": 0,
    },
}
RANGES = {
    "H10": {
        "futex-timeout-duration-ns": (1_000_000, 1_000_000_000),
        "timerfd-duration-ns": (1, 1_000_000_000),
        "yield-latency-ns": (0, 1_000_000_000),
    },
    "H11": {"minor-fault-delta": (64, 256)},
}
CLAUSES = {
    "H09": [
        "https://pubs.opengroup.org/onlinepubs/9799919799/functions/read.html",
        "https://pubs.opengroup.org/onlinepubs/9799919799/functions/wait.html",
        "https://man7.org/linux/man-pages/man2/sigaction.2.html",
        "https://man7.org/linux/man-pages/man5/proc_pid_syscall.5.html",
        "https://man7.org/linux/man-pages/man5/proc_pid_status.5.html",
        "https://man7.org/linux/man-pages/man5/proc_pid_wchan.5.html",
    ],
    "H10": [
        "https://man7.org/linux/man-pages/man2/futex.2.html",
        "https://man7.org/linux/man-pages/man2/timerfd_create.2.html",
        "https://www.kernel.org/doc/html/latest/trace/ftrace.html",
        "https://man7.org/linux/man-pages/man5/proc_pid_syscall.5.html",
        "https://man7.org/linux/man-pages/man5/proc_pid_status.5.html",
        "https://man7.org/linux/man-pages/man5/proc_pid_wchan.5.html",
    ],
    "H11": [
        "https://man7.org/linux/man-pages/man2/mmap.2.html",
        "https://man7.org/linux/man-pages/man2/mprotect.2.html",
    ],
    "H12": [
        "https://www.kernel.org/doc/html/latest/filesystems/ext4/journal.html",
        "https://man7.org/linux/man-pages/man2/fsync.2.html",
    ],
    "H13": [
        "https://www.qemu.org/docs/master/system/devices/nvme.html",
        "https://fio.readthedocs.io/en/latest/fio_doc.html",
    ],
    "H14": [
        "https://man7.org/linux/man-pages/man7/capabilities.7.html",
        "https://man7.org/linux/man-pages/man7/namespaces.7.html",
    ],
    "S01": [
        "https://www.open-std.org/jtc1/sc22/wg14/www/docs/n1570.pdf",
        "https://github.com/csmith-project/csmith",
        "https://github.com/AliveToolkit/alive2",
    ],
    "S02": ["https://docs.oracle.com/en/java/javase/25/docs/api/jdk.jfr/jdk/jfr/Recording.html"],
    "S03": ["https://github.com/WebAssembly/testsuite", "https://github.com/WebAssembly/wasi-testsuite"],
}


def parse_rows(text: str, profile_id: str) -> list[dict]:
    """Admit only exact framed, finite integer native observations."""
    result = []
    for line in text.splitlines():
        if not line.startswith("AC_OS="):
            continue
        value = json.loads(line[6:])
        if set(value) != {"profile_id", "case_id", "value"} or value["profile_id"] != profile_id:
            raise ValueError("native observation identity/schema mismatch")
        if (
            not isinstance(value["case_id"], str)
            or not re.fullmatch(r"[a-z0-9-]{1,80}", value["case_id"])
            or type(value["value"]) is not int
        ):
            raise ValueError("native observation requires bounded case identity and exact integer")
        result.append(value)
    return result


def fio_document(text: str) -> dict:
    """Fio can prepend its own error diagnostics to --output-format=json.

    Retain those lines explicitly, admit exactly one complete JSON document and
    refuse arbitrary/unframed prefixes rather than silently searching for JSON.
    """
    lines = text.replace("\r\n", "\n").splitlines(keepends=True)
    prefix, start = [], None
    for index, line in enumerate(lines):
        if line.strip() == "{":
            start = index
            break
        if line.strip() and not line.startswith("fio:"):
            raise ValueError("unadmitted fio diagnostic prefix")
        prefix.append(line.rstrip("\n"))
    if start is None:
        raise ValueError("complete fio JSON document absent")
    value = json.loads("".join(lines[start:]))
    if not isinstance(value, dict) or not isinstance(value.get("jobs"), list) or "fio version" not in value:
        raise ValueError("fio result schema differs")
    return {"document": value, "diagnostics": prefix}


def expected_rows(profile_id: str, group: str = "fit") -> dict:
    index = GROUPS.index(group)
    expected = {**EXACT.get(profile_id, {}), **RANGES.get(profile_id, {})}
    if profile_id == "H09":
        expected.update(
            {
                "pipe-read-byte": 89 + index,
                "blocking-release-byte": 74 + index,
                "wait-exit-status": 31 + index,
            }
        )
    elif profile_id == "H10":
        expected["futex-timeout-duration-ns"] = (2_000_000 * (index + 1), 1_000_000_000)
    elif profile_id == "H11":
        expected.update(
            {
                "cow-parent-byte": 49 + index,
                "shared-alias-byte": 97 + index,
                "minor-fault-delta": (128 + 64 * index, 1024),
            }
        )
    elif profile_id == "H14":
        expected["owner-allow-bytes"] = 8 + 2 * index
    return expected


def check_rows(profile_id: str, rows: list[dict], group: str = "fit") -> dict:
    expected = expected_rows(profile_id, group)
    observed: dict[str, list[int]] = {}
    for row in rows:
        observed.setdefault(row["case_id"], []).append(row["value"])
    errors = []
    for name, reference in expected.items():
        from .population import yield_count

        count = yield_count(group) if name == "yield-latency-ns" else 1
        values = observed.get(name, [])
        if len(values) != count:
            errors.append(f"{name}: expected {count} complete observations; received {len(values)}")
        if any(
            not (reference[0] <= x <= reference[1]) if isinstance(reference, tuple) else x != reference
            for x in values
        ):
            errors.append(f"{name}: observed values violate the prespecified reference")
    if set(observed) - set(expected):
        errors.append("unexpected observation identities")
    return {
        "outcome": "passed" if not errors else "failed",
        "violations": errors,
        "reference": expected,
        "reference_role": "independent POSIX/Linux contract and prepared fixture byte/status oracle; no target assertion bits",
    }


def trace_observations(text: str) -> dict:
    text = text.replace("\r\n", "\n")
    trace = re.search(r"AC_TRACE_BEGIN\n(.*?)AC_TRACE_END", text, re.S)
    stats = re.findall(r"AC_TRACE_STATS_BEGIN=([^\n]+)\n(.*?)AC_TRACE_STATS_END", text, re.S)
    if trace is None or not stats:
        return {"outcome": "unavailable", "reason": "complete trace and per-CPU loss counters unavailable"}
    counters = []
    for cpu, body in stats:
        values = {
            name: int(value)
            for name, value in re.findall(
                r"^(entries|overrun|commit overrun|dropped events|read events):\s*([0-9]+)$", body, re.M
            )
        }
        if not {"entries", "overrun", "commit overrun", "dropped events"}.issubset(values):
            return {
                "outcome": "inconclusive",
                "reason": "trace loss counter schema incomplete",
                "raw_stats": stats,
            }
        counters.append({"cpu": cpu, **values})
    events = len(re.findall(r"sched_switch:", trace[1]))
    workload = len(re.findall(r"sched_switch:.*(?:prev_comm=os-matrix|next_comm=os-matrix)", trace[1]))
    lost = sum(row["overrun"] + row["commit overrun"] + row["dropped events"] for row in counters)
    return {
        "outcome": "passed" if events > 0 and workload > 0 and lost == 0 else "failed",
        "sched_switch_events": events,
        "workload_events": workload,
        "recorded_loss": lost,
        "per_cpu": counters,
        "clock_domain": "inner-Linux-ftrace-local-default; no affine outer clock mapping admitted",
        "units": {"sched_switch_events": "events", "workload_events": "events", "recorded_loss": "events"},
    }


def stimulus_reference(group: str, count: int = 128) -> list[int]:
    """Independent exact LCG stimulus schedule; observations come from syscalls."""
    state = 1009 + 1000 * GROUPS.index(group)
    result = []
    for _ in range(count):
        state = (state * 1664525 + 1013904223) % 2**32
        result.append(int((state >> 16) % 4 == 0))
    return result


def projection_observations(text: str, profile: str, group: str) -> dict:
    """Classify actual returns separately from exact fresh per-trial references."""
    from .population import CONTEXTS, h09_bytes

    prefix = {"H09": "AC_RATE=", "H11": "AC_ACCESS=", "H13": "AC_COMMAND=", "H14": "AC_POLICY="}.get(profile)
    if prefix is None:
        return {"outcome": "unsupported", "reason": "no binary projection for this profile"}
    rows = [json.loads(line[len(prefix) :]) for line in text.splitlines() if line.startswith(prefix)]
    count = 128 if profile == "H14" else 256
    if (
        len(rows) != count
        or any(not isinstance(row, dict) for row in rows)
        or [row.get("trial_id") for row in rows] != list(range(count))
    ):
        return {
            "outcome": "inconclusive",
            "reason": "missing, duplicated or unordered native trial receipts",
            "received": len(rows),
            "native_receipts": rows,
        }
    result = []
    expected_bytes = h09_bytes(group) if profile == "H09" else []
    for index, row in enumerate(rows):
        context = CONTEXTS[profile][0 if profile == "H14" else index // 128]
        if row.get("profile_id") != profile or type(row.get("trial_id")) is not int:
            raise ValueError("native projection schema/identity mismatch")
        if profile != "H14" and row.get("model_context") != context:
            raise ValueError("native trial context/order differs from prespecified population")
        observed, matches = None, False
        common = {"profile_id", "trial_id", "begin_ns", "end_ns"}
        if profile != "H14":
            common.add("model_context")
        integers = {"trial_id", "begin_ns", "end_ns"}
        if profile == "H09":
            keys = common | {"return_value", "errno", "byte"}
            integers |= {"return_value", "errno", "byte"}
            denied = context == "invalid_descriptor_read"
            reference = {
                "return_value": -1 if denied else 1,
                "error_errno": 9 if denied else None,
                "byte": None if denied else expected_bytes[index],
                "context": context,
            }
            if row.get("return_value") == -1 and row.get("errno") == 9:
                observed = 1
            elif row.get("return_value") == 1 and 0 <= row.get("byte", -1) <= 255:
                observed = 0
            matches = row.get("return_value") == reference["return_value"] and (
                row.get("errno") == 9 if denied else row.get("byte") == reference["byte"]
            )
            expected = int(denied)
        elif profile == "H11":
            keys = common | {
                "child_status",
                "access_kind",
                "parent_pid",
                "child_pid",
                "mapping_child_pid",
                "mapping_start_uint64",
                "mapping_bytes_uint64",
                "access_offset_uint64",
                "access_address_uint64",
                "observed_mapping_start_uint64",
                "observed_mapping_end_uint64",
                "mapping_permissions",
                "mapping_observed",
                "receipt_bytes",
                "expected_receipt_bytes",
            }
            integers |= {
                "child_status",
                "parent_pid",
                "child_pid",
                "mapping_child_pid",
                "receipt_bytes",
                "expected_receipt_bytes",
            }
            addresses = {}
            for key in (
                "mapping_start_uint64",
                "mapping_bytes_uint64",
                "access_offset_uint64",
                "access_address_uint64",
                "observed_mapping_start_uint64",
                "observed_mapping_end_uint64",
            ):
                value = row.get(key)
                if (
                    not isinstance(value, str)
                    or not re.fullmatch(r"0|[1-9][0-9]{0,19}", value)
                    or int(value) >= 2**64
                ):
                    raise ValueError("mapping identity requires exact decimal uint64 words")
                addresses[key] = int(value)
            start, size = addresses["mapping_start_uint64"], addresses["mapping_bytes_uint64"]
            identity = (
                type(row.get("mapping_observed")) is bool
                and row["mapping_observed"]
                and row.get("mapping_permissions") == "r--p"
                and row.get("child_pid") == row.get("mapping_child_pid")
                and 0 < row.get("parent_pid", 0) < 2**31
                and 0 < row.get("child_pid", 0) < 2**31
                and row.get("parent_pid") != row.get("child_pid")
                and row.get("receipt_bytes") == row.get("expected_receipt_bytes") == 40
                and 4096 <= size // (2 + GROUPS.index(group)) <= 65536
                and size % (2 + GROUPS.index(group)) == 0
                and (size // (2 + GROUPS.index(group))) & ((size // (2 + GROUPS.index(group))) - 1) == 0
                and addresses["access_offset_uint64"] == 11 + 17 * GROUPS.index(group)
                and addresses["access_address_uint64"] == start + addresses["access_offset_uint64"]
                and start > 0
                and start + size < 2**64
                and addresses["observed_mapping_start_uint64"] <= start
                and start + size <= addresses["observed_mapping_end_uint64"]
            )
            denied = context == "write_to_readonly"
            reference = {
                "child_status": -11 if denied else 0,
                "access_kind": "write" if denied else "read",
                "mapping_permissions": "r--p",
                "mapping_receipt_bytes": 40,
                "access_offset_bytes": 11 + 17 * GROUPS.index(group),
                "context": context,
            }
            observed = 1 if row.get("child_status") == -11 else 0 if row.get("child_status") == 0 else None
            matches = (
                identity
                and row.get("child_status") == reference["child_status"]
                and row.get("access_kind") == reference["access_kind"]
            )
            expected = int(denied)
        elif profile == "H13":
            keys = common | {"command_status", "errno", "opcode", "nsid", "device", "ioctl_request_uint64"}
            integers |= {"command_status", "errno", "opcode", "nsid"}
            denied = context == "invalid_admin_opcode"
            reference = {
                "command_status_low14": 1 if denied else 0,
                "errno": 0,
                "opcode": 255 if denied else 0,
                "nsid": 0 if denied else 1,
                "device": "/dev/nvme0" if denied else "/dev/nvme0n1",
                "ioctl_request_uint64": str(0xC0484E41 if denied else 0xC0484E43),
                "context": context,
            }
            observed = (
                1
                if row.get("command_status") in (1, 16385) and row.get("errno") == 0
                else 0
                if row.get("command_status") == 0 and row.get("errno") == 0
                else None
            )
            matches = observed == int(denied) and all(
                row.get(key) == reference[key]
                for key in ("errno", "opcode", "nsid", "device", "ioctl_request_uint64")
            )
            expected = int(denied)
        else:
            keys = common | {"open_return", "errno", "receipt_bytes", "child_status"}
            integers |= {"open_return", "errno", "receipt_bytes", "child_status"}
            reference = {"open_return": -1, "errno": 13, "receipt_bytes": 16, "child_status": 0}
            if row.get("receipt_bytes") == 16 and row.get("child_status") == 0:
                observed = (
                    1
                    if row.get("open_return", -1) >= 0
                    else 0
                    if row.get("open_return") == -1 and row.get("errno") == 13
                    else None
                )
            matches = all(row.get(key) == value for key, value in reference.items())
            expected = 0
        if (
            set(row) != keys
            or any(type(row.get(key)) is not int for key in integers)
            or row["begin_ns"] < 0
            or row["end_ns"] < row["begin_ns"]
        ):
            raise ValueError("native projection fields/types differ from admitted schema")
        result.append(
            {
                "trial_id": index,
                "model_context": context,
                "native": row,
                "reference": reference,
                "event_observed": observed,
                "event_reference": expected,
                "reference_matches": bool(matches),
                "event_units": "binary scoped native event",
                "missing_reason": "unclassified native outcome" if observed is None else None,
            }
        )
    failures = sum(not row["reference_matches"] for row in result)
    missing = sum(row["event_observed"] is None for row in result)
    return {
        "outcome": "failed" if failures else "inconclusive" if missing else "completed",
        "trials": result,
        "trials_observed": count - missing,
        "event_count": sum(row["event_observed"] for row in result if row["event_observed"] is not None),
        "reference_event_count": sum(row["event_reference"] for row in result),
        "native_reference_failures": failures,
        "native_reference_failure_fraction": failures / count,
        "reference_role": "independent exact per-trial Linux target ABI/context/prepared-byte/mapping/command oracle; wrong known observations remain observed disagreements",
        "projection_contract": "actual native observations and independent reference predicates remain separate",
        "independence_limitations": [
            "Within-context calls share target/runtime; posteriors never pool different native contexts"
        ],
    }
