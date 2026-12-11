"""Real, bounded libc.read trial events, collected only inside the admitted VM."""

from __future__ import annotations

import errno
import hashlib
import math
import os
import platform
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from pydantic import Field, StrictInt

from ..inference.models import bounded_integer
from ..lab import is_guest
from ..stack.events import ClockStamp, Event, TypedValue
from ..store import digest
from ..trial_evidence.contracts import (
    Contract,
    EventBatch,
    ProjectionMapping,
    TrialPlan,
    instant,
    mapping_identity,
    plan_identity,
)

COLLECTOR_ID = "active_computeference.native.syscall_trials.v1"
WORKLOAD_ID = "H09-read-mixture-v1"


class SyscallConfiguration(Contract):
    invalid_descriptor_probability: float = Field(default=0.25, ge=0, le=1)
    read_size: StrictInt = Field(default=8, ge=1, le=256)
    stale_errno_before_success: StrictInt = Field(default=errno.EBUSY, ge=0, le=4095)


def syscall_collector_identity() -> dict:
    return {
        "collector_id": COLLECTOR_ID,
        "collector_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "workload_id": WORKLOAD_ID,
    }


def syscall_configuration_identity(configuration=None) -> dict:
    value = SyscallConfiguration.model_validate({} if configuration is None else configuration).model_dump()
    return {"configuration": value, "workload_configuration_sha256": digest(value)}


def syscall_errno_mapping() -> dict:
    return ProjectionMapping.model_validate(
        {
            "mapping_id": "H09-read-EBADF-v1",
            "profile_id": "H09",
            "query_description": "Workload-conditioned probability that libc.read returns -1 with EBADF; successful returns ignore stale errno",
            "native_clause": "POSIX.1-2024 read(): return -1 and EBADF for an invalid file descriptor; errno has no failure meaning after a successful return",
            "event_kind": "syscall.return",
            "source": "libc.read",
            "destination": "H09-rate-observer",
            "semantics": "syscall_errno_v1",
            "field": "errno",
            "value_kind": "uint",
            "width_bits": 32,
            "units": "POSIX errno",
            "return_field": "return_value",
            "return_width_bits": 64,
            "return_units": "bytes",
            "selected_errnos": [errno.EBADF],
            "assumptions": [
                "Controlled valid-pipe/invalid-descriptor mixture; its incidence is not an estimate of a production workload's natural error rate",
                "Conditional exchangeability is a model assumption; independent collection groups and native/oracle validation remain separate obligations",
            ],
        }
    ).model_dump()


def collect_syscall_trials(
    plan: dict, mapping: dict, *, group: str, trials=64, seed=0, configuration=None
) -> dict:
    """Retain actual native return/errno values, including stale-success errno.

    The configured invalid-descriptor probability controls a workload mixture, not
    the recorded outcomes. Every observation comes from a real libc.read call.
    """
    protocol = TrialPlan.model_validate(plan)
    rule = ProjectionMapping.model_validate(mapping)
    config = SyscallConfiguration.model_validate({} if configuration is None else configuration)
    bounded_integer(trials, "trials", 1, 4096)
    bounded_integer(seed, "seed", 0, 2**32 - 1)
    if not isinstance(group, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", group):
        raise ValueError("collection group must be a bounded identifier")
    if mapping_identity(mapping) != protocol.mapping_sha256:
        raise ValueError("collector mapping differs from the admitted protocol")
    identity = syscall_collector_identity()
    if (
        protocol.collector_id != identity["collector_id"]
        or protocol.collector_source_sha256 != identity["collector_source_sha256"]
    ):
        raise ValueError("collector source differs from the prespecified protocol")
    if protocol.workload_id != WORKLOAD_ID or protocol.target_kind != "virtual":
        raise ValueError("collector supports only its named read workload on the admitted virtual target")
    if (
        rule.semantics,
        rule.event_kind,
        rule.source,
        rule.destination,
        rule.field,
        rule.return_field,
        rule.value_kind,
        rule.width_bits,
        rule.units,
        rule.return_width_bits,
        rule.return_units,
        rule.address_space,
        rule.endianness,
    ) != (
        "syscall_errno_v1",
        "syscall.return",
        "libc.read",
        "H09-rate-observer",
        "errno",
        "return_value",
        "uint",
        32,
        "POSIX errno",
        64,
        "bytes",
        None,
        None,
    ):
        raise ValueError("this collector requires the declared libc.read return/errno mapping")
    if not is_guest():
        return {
            "status": "unavailable",
            "executed": False,
            "error": {
                "code": "native_guest_required",
                "message": "Native syscall trials require the admitted dedicated VM",
            },
        }
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    if protocol.boot_id != boot:
        raise ValueError("protocol targets a different VM boot; admit a fresh protocol")
    started_at = datetime.now(timezone.utc).isoformat()
    if instant(started_at) < instant(protocol.admitted_at):
        raise ValueError("collection cannot precede protocol admission")
    import ctypes
    import random

    if ctypes.sizeof(ctypes.c_ssize_t) * 8 != rule.return_width_bits:
        raise ValueError("native ssize_t width differs from the admitted syscall return contract")
    libc = ctypes.CDLL(None, use_errno=True)
    read = libc.read
    read.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_size_t]
    read.restype = ctypes.c_ssize_t
    random_source = random.Random(seed)
    run_id, batch_id = str(uuid.uuid4()), str(uuid.uuid4())
    payload = bytes(index % 251 for index in range(config.read_size))
    clock_resolution = max(1, math.ceil(time.clock_getres(time.CLOCK_MONOTONIC) * 1_000_000_000))
    events, references = [], []
    error = None
    for index in range(trials):
        invalid = random_source.random() < config.invalid_descriptor_probability
        reader = writer = None
        try:
            if invalid:
                descriptor = -1
            else:
                reader, writer = os.pipe()
                if os.write(writer, payload) != len(payload):
                    raise OSError("bounded fixture pipe write was incomplete")
                os.close(writer)
                writer = None
                descriptor = reader
            buffer = ctypes.create_string_buffer(config.read_size)
            ctypes.set_errno(0 if invalid else config.stale_errno_before_success)
            before = time.monotonic_ns()
            returned = int(read(descriptor, buffer, config.read_size))
            native_errno = ctypes.get_errno()
            after = time.monotonic_ns()
            transaction_id = run_id + ":read:" + str(index)
            observed_bytes = buffer.raw[:returned] if returned >= 0 else b""
            event = Event(
                event_id=transaction_id + ":return",
                source=rule.source,
                destination=rule.destination,
                kind=rule.event_kind,
                transaction_id=transaction_id,
                sequence=index,
                clock=ClockStamp(
                    "CLOCK_MONOTONIC/ns",
                    f"{before + after}/2",
                    f"{after - before + 2 * clock_resolution}/2",
                    "empirical",
                ),
                payload={
                    "return_value": TypedValue("sint", returned, 64, "bytes"),
                    "errno": TypedValue("uint", native_errno, 32, "POSIX errno"),
                    "syscall_name": TypedValue("text", "read"),
                    "pid": TypedValue("uint", os.getpid(), 32),
                    "read_size": TypedValue("uint", config.read_size, 32, "bytes"),
                    "observed_bytes_sha256": TypedValue("text", hashlib.sha256(observed_bytes).hexdigest()),
                    "fixture_context": TypedValue("text", "invalid-descriptor" if invalid else "valid-pipe"),
                    "bracket_start_ns": TypedValue("uint", before, 64, "ns"),
                    "bracket_end_ns": TypedValue("uint", after, 64, "ns"),
                },
                outcome="returned",
            )
            events.append(event.to_dict())
            references.append(
                {
                    "transaction_id": transaction_id,
                    "oracle_kind": "prespecified source-level contract and exact fixture bytes; not an independent runtime implementation",
                    "expected_return_value": -1 if invalid else config.read_size,
                    "expected_errno_if_failed": errno.EBADF if invalid else None,
                    "expected_success_bytes_sha256": None if invalid else hashlib.sha256(payload).hexdigest(),
                }
            )
        except OSError as caught:
            error = {"type": type(caught).__name__, "errno": caught.errno, "message": str(caught)[:1000]}
            break
        finally:
            for descriptor in (reader, writer):
                if descriptor is not None:
                    os.close(descriptor)
    configuration_value = config.model_dump()
    batch = EventBatch.model_validate(
        {
            "batch_id": batch_id,
            "run_id": run_id,
            "target_id": protocol.target_id,
            "target_kind": "virtual",
            "boot_id": boot,
            "workload_id": WORKLOAD_ID,
            "workload_configuration_sha256": digest(configuration_value),
            "group": group,
            "protocol_sha256": plan_identity(plan),
            "started_at": started_at,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "collector_id": COLLECTOR_ID,
            "collector_source_sha256": identity["collector_source_sha256"],
            "raw_artifacts": {"native_events": digest(events), "source_level_references": digest(references)},
            "expected_counts": {rule.event_kind: trials},
            "trace_complete": error is None and len(events) == trials,
            "events": events,
            "metadata": {
                "configuration": configuration_value,
                "seed": seed,
                "process_id": os.getpid(),
                "kernel": platform.release(),
                "architecture": platform.machine(),
                "libc": list(platform.libc_ver()),
                "lab_marker": Path("/etc/active-computeference-lab").read_text().strip(),
                "clock_resolution_ns": clock_resolution,
                "event_clock_semantics": "native call return bracket, including observer overhead; no latency qualification",
                "source_level_references": references,
                "oracle_independence": "not established by this collector",
                "collection_error": error,
                "collection_matches_baseline_configuration": digest(configuration_value)
                == protocol.workload_configuration_sha256,
            },
        }
    ).model_dump()
    return {
        "status": "completed" if batch["trace_complete"] else "failed",
        "executed": True,
        "batch": batch,
        "batch_sha256": digest(batch),
        "scope": "actual libc.read results in a controlled guest workload; no production incidence, physical timing or whole-layer qualification",
        "probe_verdicts_used_as_observations": False,
    }
