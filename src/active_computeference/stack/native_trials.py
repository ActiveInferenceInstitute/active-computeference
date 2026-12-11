"""Lossless extraction of measured native events; clocks remain observations."""

from __future__ import annotations

import heapq
import re
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

from .events import ClockMap, ClockStamp, Event, TypedValue


def causal_order(events: list[Event]) -> list[Event]:
    """Stable topological order using admitted edges, never measured clocks."""
    by_id = {event.event_id: (index, event) for index, event in enumerate(events)}
    if len(by_id) != len(events):
        raise ValueError("native event identities must be unique")
    counts, children = {}, {}
    for event in events:
        parents = set(event.causal_parents)
        if parents - by_id.keys():
            raise ValueError("native event references an absent causal parent")
        counts[event.event_id] = len(parents)
        for parent in parents:
            children.setdefault(parent, []).append(event.event_id)
    ready = [(index, event.event_id) for index, event in enumerate(events) if not counts[event.event_id]]
    heapq.heapify(ready)
    ordered = []
    while ready:
        _, identity = heapq.heappop(ready)
        ordered.append(by_id[identity][1])
        for child in children.get(identity, []):
            counts[child] -= 1
            if not counts[child]:
                heapq.heappush(ready, (by_id[child][0], child))
    if len(ordered) != len(events):
        raise ValueError("native causal correspondence contains a cycle")
    return ordered


def decimal_seconds(value: str) -> Fraction:
    if not re.fullmatch(r"[0-9]{1,20}(?:\.[0-9]{1,12})?", value):
        raise ValueError("bounded nonnegative decimal timestamp required")
    return Fraction(value)


def clock_sample() -> dict[str, str]:
    import time

    before = time.monotonic_ns()
    wall = time.time_ns()
    after = time.monotonic_ns()
    return {"monotonic_before_ns": str(before), "realtime_ns": str(wall), "monotonic_after_ns": str(after)}


def measured_clock_map(samples: list[dict[str, str]], boot_id: str) -> dict[str, Any]:
    """Intersect sampled wall→monotonic offsets; refuse a discontinuous clock."""
    if len(samples) < 2:
        return {"status": "inconclusive", "reason": "at least two clock samples are required"}
    lower, upper = None, None
    for sample in samples:
        before, wall, after = (
            int(sample[k]) for k in ("monotonic_before_ns", "realtime_ns", "monotonic_after_ns")
        )
        if before > after:
            raise ValueError("clock sample has reversed monotonic bounds")
        lo, hi = Fraction(before - wall, 10**9), Fraction(after - wall, 10**9)
        lower = lo if lower is None else max(lower, lo)
        upper = hi if upper is None else min(upper, hi)
    if lower > upper:
        return {
            "status": "inconclusive",
            "reason": "sampled offset intervals do not overlap; no constant-offset clock map admitted",
            "samples": samples,
        }
    mapping = ClockMap(
        f"linux.realtime:{boot_id}", f"linux.monotonic:{boot_id}", 1, (lower + upper) / 2, (upper - lower) / 2
    )
    return {
        "status": "measured",
        "source": mapping.source,
        "destination": mapping.destination,
        "scale": "1",
        "offset": str(mapping.offset),
        "uncertainty": str(mapping.uncertainty),
        "samples": samples,
        "limits": "sampled constant-offset interval only; no synchronization or drift qualification",
    }


@dataclass(frozen=True)
class SyscallObservation:
    pid: int
    name: str
    entry_time: Fraction
    exit_time: Fraction
    return_value: int | None
    errno_number: int | None
    descriptor: int | None
    endpoint_address: str | None
    endpoint_port: int | None
    duration: Fraction | None
    source_lines: tuple[int, ...]
    errno_name: str | None = None
    requested_count: int | None = None
    opened_path: str | None = None
    descriptor_path: str | None = None
    clock_uncertainty: Fraction = Fraction(1, 10**6)


_PREFIX = re.compile(r"^(?:(\d+)\s+)?([0-9]{1,20}\.[0-9]{1,12})\s+(.*)$")
_CALL = re.compile(
    r"^([a-z_][a-z_0-9]*)\((.*)\)\s+=\s+(-?0x[0-9a-fA-F]+|-?[0-9]+|\?)(?:\s+([A-Z][A-Z0-9_]+))?(?:.*)$"
)
_FD_CALLS = frozenset(
    (
        "read",
        "write",
        "close",
        "connect",
        "bind",
        "listen",
        "accept",
        "accept4",
        "sendto",
        "recvfrom",
        "sendmsg",
        "recvmsg",
        "getsockname",
        "getpeername",
        "setsockopt",
        "getsockopt",
        "shutdown",
        "fcntl",
        "fsync",
        "fdatasync",
    )
)
# The admitted Linux ARM64 lab uses asm-generic errno numbering. Never resolve
# native error names using the collector host's errno module (Darwin differs).
# Unknown names remain unmodeled rather than acquiring an invented number.
_LINUX_ERRNOS = dict(
    zip(
        (
            "EPERM ENOENT ESRCH EINTR EIO ENXIO E2BIG ENOEXEC EBADF ECHILD EAGAIN ENOMEM EACCES EFAULT ENOTBLK EBUSY EEXIST EXDEV ENODEV ENOTDIR EISDIR EINVAL ENFILE EMFILE ENOTTY ETXTBSY EFBIG ENOSPC ESPIPE EROFS EMLINK EPIPE EDOM ERANGE"
        ).split(),
        range(1, 35),
        strict=True,
    )
)
_LINUX_ERRNOS.update(
    {
        "EDEADLK": 35,
        "ENAMETOOLONG": 36,
        "ENOLCK": 37,
        "ENOSYS": 38,
        "ENOTEMPTY": 39,
        "ELOOP": 40,
        "EWOULDBLOCK": 11,
        "ENOMSG": 42,
        "EIDRM": 43,
        "EOVERFLOW": 75,
        "ENOTSOCK": 88,
        "EDESTADDRREQ": 89,
        "EMSGSIZE": 90,
        "EPROTOTYPE": 91,
        "ENOPROTOOPT": 92,
        "EPROTONOSUPPORT": 93,
        "ESOCKTNOSUPPORT": 94,
        "EOPNOTSUPP": 95,
        "EPFNOSUPPORT": 96,
        "EAFNOSUPPORT": 97,
        "EADDRINUSE": 98,
        "EADDRNOTAVAIL": 99,
        "ENETDOWN": 100,
        "ENETUNREACH": 101,
        "ENETRESET": 102,
        "ECONNABORTED": 103,
        "ECONNRESET": 104,
        "ENOBUFS": 105,
        "EISCONN": 106,
        "ENOTCONN": 107,
        "ESHUTDOWN": 108,
        "ETOOMANYREFS": 109,
        "ETIMEDOUT": 110,
        "ECONNREFUSED": 111,
        "EHOSTDOWN": 112,
        "EHOSTUNREACH": 113,
        "EALREADY": 114,
        "EINPROGRESS": 115,
        "ECANCELED": 125,
        "EOWNERDEAD": 130,
        "ENOTRECOVERABLE": 131,
    }
)


def parse_strace(
    text: str, *, default_pid: int | None = None
) -> tuple[list[SyscallObservation], list[dict[str, Any]]]:
    """Parse selected completed syscalls, retaining unfinished/unparsed missingness."""
    if len(text.encode()) > 16 * 1024 * 1024:
        raise ValueError("native trace exceeds16MiB parser budget")
    observations, missing, pending = [], [], {}
    for line_number, line in enumerate(text.splitlines(), 1):
        prefix = _PREFIX.match(line)
        if not prefix:
            if line.strip():
                missing.append({"line": line_number, "reason": "non-syscall or unsupported trace record"})
            continue
        pid_text, timestamp, body = prefix.groups()
        pid = int(pid_text) if pid_text else default_pid
        if pid is None or not 0 < pid < 2**32:
            missing.append({"line": line_number, "reason": "missing or invalid native process identity"})
            continue
        now = decimal_seconds(timestamp)
        if body.startswith(("--- ", "+++ ")):
            missing.append(
                {
                    "line": line_number,
                    "reason": "auxiliary native signal/process-lifetime record",
                    "affects_completeness": False,
                }
            )
            continue
        if body.endswith("<unfinished ...>"):
            if pid in pending:
                missing.append({"line": pending[pid][2], "reason": "overwritten unfinished syscall"})
            pending[pid] = (body.removesuffix("<unfinished ...>"), now, line_number)
            continue
        resumed = re.match(r"^<\.\.\. ([a-z_0-9]+) resumed>(.*)$", body)
        source_lines, entry = (line_number,), now
        if resumed:
            prior = pending.pop(pid, None)
            if prior is None or not prior[0].startswith(resumed.group(1) + "("):
                missing.append({"line": line_number, "reason": "unmatched resumed syscall"})
                continue
            body = prior[0] + resumed.group(2)
            entry, source_lines = prior[1], (prior[2], line_number)
        duration_match = re.search(r"\s+<([0-9]+\.[0-9]+)>$", body)
        duration_text = duration_match.group(1) if duration_match else None
        if duration_match:
            body = body[: duration_match.start()]
        match = _CALL.match(body)
        if match is None:
            missing.append({"line": line_number, "reason": "unsupported syscall syntax"})
            continue
        name, arguments, returned, error_name = match.groups()
        value = None if returned == "?" else int(returned, 16 if "x" in returned.lower() else 10)
        error_number = _LINUX_ERRNOS.get(error_name) if value == -1 and error_name else None
        descriptor_match = re.match(r"\s*(0x[0-9a-fA-F]+|[0-9]+)(?:[,<]|$)", arguments)
        descriptor = (
            int(descriptor_match.group(1), 16 if "x" in descriptor_match.group(1) else 10)
            if descriptor_match and name in _FD_CALLS
            else None
        )
        endpoint = re.search(r'sin_port=htons\(([0-9]+)\).*?sin_addr=inet_addr\("([0-9.]+)"\)', arguments)
        duration = decimal_seconds(duration_text) if duration_text else None
        raw_io = (
            re.fullmatch(
                r"\s*(?:0x[0-9a-fA-F]+|[0-9]+),\s*0x[0-9a-fA-F]+,\s*(0x[0-9a-fA-F]+|[0-9]+)\s*", arguments
            )
            if name in ("read", "write")
            else None
        )
        exit_time = now if resumed else entry + (duration or 0)
        clock_uncertainty = Fraction(1, 10 ** len(timestamp.split(".")[1]))
        if duration_text is not None and not resumed:
            clock_uncertainty += Fraction(1, 10 ** len(duration_text.split(".")[1]))
        returned_path = (
            re.search(r"\)\s+=\s+[0-9]+<([^>]+)>", body) if name in ("open", "openat", "openat2") else None
        )
        descriptor_path = re.match(r"\s*[0-9]+<([^>]+)>", arguments) if name in _FD_CALLS else None
        observations.append(
            SyscallObservation(
                pid,
                name,
                entry,
                exit_time,
                value,
                error_number,
                descriptor,
                endpoint.group(2) if endpoint else None,
                int(endpoint.group(1)) if endpoint else None,
                duration,
                source_lines,
                error_name if value == -1 else None,
                int(raw_io.group(1), 16 if "x" in raw_io.group(1) else 10) if raw_io else None,
                returned_path.group(1) if returned_path else None,
                descriptor_path.group(1) if descriptor_path else None,
                clock_uncertainty,
            )
        )
    missing.extend(
        {"line": value[2], "reason": "unfinished syscall has no retained completion"}
        for value in pending.values()
    )
    return observations, missing


def syscall_events(
    observations: list[SyscallObservation],
    *,
    transaction_id: str,
    component: str,
    boot_id: str,
    id_prefix: str,
) -> list[Event]:
    events = []
    previous: dict[int, str] = {}
    for index, observation in enumerate(observations):
        payload = {
            "syscall_name": TypedValue("text", observation.name),
            "pid": TypedValue("uint", observation.pid, 32),
            "layer_id": TypedValue("text", "H09"),
        }
        if observation.return_value is not None:
            payload["return_value"] = TypedValue("sint", observation.return_value, 64)
        if observation.errno_number is not None:
            payload["errno"] = TypedValue("uint", observation.errno_number, 32)
        if observation.errno_name is not None:
            payload["errno_name"] = TypedValue("text", observation.errno_name)
        if observation.descriptor is not None:
            payload["descriptor"] = TypedValue("uint", observation.descriptor, 32)
        if observation.requested_count is not None:
            payload["requested_count"] = TypedValue("uint", observation.requested_count, 64)
        if observation.endpoint_port is not None:
            payload["endpoint_port"] = TypedValue("uint", observation.endpoint_port, 16)
            payload["endpoint_address"] = TypedValue("text", observation.endpoint_address)
        if observation.duration is not None:
            payload["duration_seconds"] = TypedValue("rational", observation.duration, units="s")
        identity = f"{id_prefix}:{index}"
        event = Event(
            identity,
            component,
            "linux.kernel",
            "syscall.exit",
            transaction_id,
            index,
            ClockStamp(
                f"linux.realtime:{boot_id}", observation.exit_time, observation.clock_uncertainty, "empirical"
            ),
            payload,
            (previous[observation.pid],) if observation.pid in previous else (),
            outcome="observed" if observation.return_value is not None else "censored",
        )
        events.append(event)
        previous[observation.pid] = identity
    return events
