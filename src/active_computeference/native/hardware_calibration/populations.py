"""Pure native observation units and context-specific numerical projections.

These functions never run a process or turn a conformance verdict into data.
Packed tuples are lossless fixed-width representations; their schema is public.
Absent fields do not acquire zero values or successful classifications.
"""

from __future__ import annotations

import base64
import hashlib
import re
from collections import Counter

CONTEXTS = {
    "H02": ("aarch64", "x86_64"),
    "H03": ("o3-classic", "o3-ruby"),
    "H06": ("normal-descriptor", "malformed-head", "queue-overflow"),
    "H07": ("translated-write", "read-only-write", "revoked-write", "remapped-write"),
}
REPEATS = {"H04": 16, "H05": 16, "H06": 64, "H07": 64, "H08": 16, "S15": 16}
HANDOFF_FIELDS = (
    "AC_STALE_MAP_STATUS",
    "AC_EXIT_BOOT_STATUS",
    "AC_HANDOFF_MAP_STATUS",
    "AC_HANDOFF_MAP_VERSION",
    "AC_KERNEL_MAP_COUNT",
    "AC_KERNEL_MAP_CHECKSUM",
    "AC_ACPI_ENABLED_CPUS",
    "AC_KERNEL_ACPI_ENABLED_CPUS",
    "AC_BOOT_SERVICES_CALLS_AFTER_EXIT",
)


def uint(value, bits=64):
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
        value = int(value)
    if type(value) is not int or not 0 <= value < 1 << bits:
        raise ValueError("exact unsigned native value differs from tuple width")
    return value


def pack(values, bits=64):
    """Word0 occupies the least significant bits; no hash or lossy reduction."""
    return sum(uint(value, bits) << (bits * index) for index, value in enumerate(values))


def receipt_complete(receipt, *, successful=True):
    return bool(
        isinstance(receipt, dict)
        and type(receipt.get("returncode")) is int
        and (not successful or receipt["returncode"] == 0)
        and receipt.get("termination_reason") is None
        and receipt.get("output_truncated") is False
        and receipt.get("executable_unchanged") is True
        and re.fullmatch(r"[0-9a-f]{64}", receipt.get("executable_sha256") or "")
    )


def records(text, label, words):
    return [
        [int(value[at : at + 16], 16) for at in range(0, 16 * words, 16)]
        for value in re.findall(r"(?m)^" + label + r"=([0-9a-f]{" + str(16 * words) + r"})\r?$", text)
    ]


def raw_scalars(item, names):
    """Check selected cached scalars against unique retained UART fields."""
    text = item["target"]["stdout"]
    for name in names:
        observed = re.findall(r"(?m)^" + name + r"=([0-9a-f]{16})\r?$", text)
        if len(observed) != 1 or int(observed[0], 16) != uint(item["actual_observables"][name]):
            raise ValueError("raw UART scalar identity/extent differs: " + name)


def handoff_pair(item):
    from .contracts import firmware_descriptors

    values = item["actual_observables"]
    raw_scalars(item, [*HANDOFF_FIELDS, "AC_HANDOFF_MAP_SIZE", "AC_HANDOFF_MAP_STRIDE", "AC_HANDOFF_MAP_KEY"])
    text = item["target"]["stdout"].replace("\r\n", "\n")
    fresh = firmware_descriptors(
        text.replace("AC_MAP_RECORD=", "AC_INITIAL_MAP_RECORD=").replace(
            "AC_HANDOFF_MAP_RECORD=", "AC_MAP_RECORD="
        )
    )
    descriptors = [[int(value) for value in row] for row in fresh["descriptors_uint64"]]
    checksum = 0
    for kind, physical, pages, _ in descriptors:
        checksum ^= kind ^ physical ^ pages
    cpus = uint(item["cpus"])
    reference = [0x8000000000000002, 0, 0, 1, len(descriptors), checksum, cpus, cpus, 0]
    actual = [uint(values[field]) for field in HANDOFF_FIELDS]
    size, stride = uint(values["AC_HANDOFF_MAP_SIZE"]), uint(values["AC_HANDOFF_MAP_STRIDE"])
    # Extent/stride are retained exact raw fields and compared to this independent
    # descriptor inventory, rather than treating an initial map as the handed map.
    actual.extend(
        [size, stride, text.count("AC_KERNEL_ENTRY=1\n"), item["target"]["returncode"] & ((1 << 64) - 1)]
    )
    reference.extend([len(descriptors) * stride, stride, 1, 0])
    uint(values["AC_HANDOFF_MAP_KEY"])  # Opaque EFI map key: zero is not inherently invalid.
    if stride < 40 or size % stride:
        raise ValueError("fresh handoff map format is not admitted")
    return {
        "value": pack(actual),
        "reference": pack(reference),
        "tuple_schema": [
            *HANDOFF_FIELDS,
            "map_size",
            "map_stride",
            "entry_marker_count",
            "qemu_returncode_twos_complement64",
        ],
    }


def descriptor_samples(item):
    label = item.get("configuration")
    if label not in {"normal", "completed-reset", "malformed-head", "queue-overflow"}:
        return []
    values, text = item["actual_observables"], item["target"]["stdout"]
    if not receipt_complete(item["target"]) or text.count("AC_MATRIX_COMPLETE=1") != 1:
        return []
    status, epoch = uint(values["AC_STATUS_BEFORE_RESET"]), uint(values["AC_QUEUE_EPOCH_BEFORE_RESET"])
    raw_scalars(
        item,
        [
            "AC_STATUS_BEFORE_RESET",
            "AC_QUEUE_EPOCH_BEFORE_RESET",
            "AC_USED_INDEX",
            "AC_AVAILABLE_INDEX",
            "AC_SUBMITTED_HEAD",
            "AC_QUEUE_CAPACITY",
        ],
    )
    submitted = records(text, "AC_SUBMISSION_RECORD", 6)
    used = records(text, "AC_USED_RECORD", 7)
    count, size = uint(item["descriptor_count"]), uint(item["buffer_bytes"])
    from .contracts import descriptor_layout

    layout = item["descriptor_reference"]
    decoded = descriptor_layout(base64.b64decode(layout["elf_base64"], validate=True), count, size)
    if decoded != layout or layout["elf_sha256"] != item["elf_sha256"]:
        raise ValueError("descriptor independent ELF/address reference identity differs")
    if len(submitted) != count or [row[0] for row in submitted] != list(range(count)) or epoch != 1:
        raise ValueError("complete unique descriptor submissions/epoch required")
    if label in {"malformed-head", "queue-overflow"}:
        # One queue publication is one operation. A timeout without attributed
        # completion/error is censored, never an implicit non-error observation.
        expected_avail = 1 if label == "malformed-head" else 9
        expected_head = 8 if label == "malformed-head" else 0
        actual = [
            status & 64,
            uint(values["AC_USED_INDEX"]),
            uint(values["AC_AVAILABLE_INDEX"]),
            uint(values["AC_SUBMITTED_HEAD"]),
            uint(values["AC_QUEUE_CAPACITY"]),
            epoch,
        ]
        reference = [0, 0, expected_avail, expected_head, 8, 1]
        if not status & 64:
            return []
        return [
            {
                "value": pack(actual),
                "reference": pack(reference),
                "model_context": label,
                "native_operation": "one attributed terminal queue-publication notification",
            }
        ]
    if (
        uint(values["AC_USED_INDEX"]) != len(used)
        or len(used) != count
        or [row[0] for row in used] != list(range(count))
    ):
        return []
    occurrences = Counter(row[1] for row in used)
    samples = []
    for ordinal, descriptor_id, length, address, flags, next_id, used_epoch in used:
        wanted_id = descriptor_id if descriptor_id < count else 0
        actual = [
            descriptor_id,
            length,
            address,
            flags,
            next_id,
            used_epoch,
            occurrences[descriptor_id],
            status & 64,
        ]
        expected_address = decoded["expected_addresses_uint64"][descriptor_id] if descriptor_id < count else 0
        reference = [wanted_id, size, expected_address, 2, 0, 1, 1, 0]
        samples.append(
            {
                "value": pack(actual),
                "reference": pack(reference),
                "model_context": "normal-descriptor",
                "descriptor_id": descriptor_id,
                "used_ordinal": ordinal,
                "native_operation": "one actual used-ring descriptor completion",
            }
        )
    return samples


def dma_samples(item):
    if item.get("configuration") != "smmuv3-stage2-edu-map-revoke-recover":
        return []
    text = item["target"]["stdout"]
    if not receipt_complete(item["target"]) or text.count("AC_SMMU_DMA_COMPLETE=1") != 1:
        return []
    attempts = records(text, "AC_DMA_ATTEMPT_RECORD", 12)
    if len(attempts) != 5 or [row[0] for row in attempts] != list(range(5)):
        raise ValueError("five distinct DMA commands (setup plus four writes) required")
    if attempts[0] != [0, 1, 0x1000000, 0x40000, 64, 0, 0, 0, 0, 0, 0, 0]:
        raise ValueError("the RAM-to-device setup load is not the admitted request")
    from .smmu_events import audit_event_transcript

    event_witnesses = audit_event_transcript(text, attempts)
    byte_fields = {
        name: value for name, value in re.findall(r"(?m)^(AC_DMA_[A-Z_]+_BYTES)=([0-9a-f]{128})\r?$", text)
    }
    from .dma_composition import dma_reference

    reference = dma_reference(uint(item["seed"]), 0)
    if byte_fields.get("AC_DMA_INPUT_BYTES") != reference["input_bytes"]:
        raise ValueError("actual DMA setup bytes differ from the independent input pattern")
    samples = []
    names = (
        "AC_DMA_OUTPUT_BYTES",
        "AC_DMA_PERMISSION_BYTES",
        "AC_DMA_REVOKED_BYTES",
        "AC_DMA_RECOVERED_BYTES",
    )
    previous_after = attempts[0][8]
    for index, row in enumerate(attempts[1:]):
        attempt, epoch, source, destination, count, direction, status, before, after, kind, sid, iova = row
        expected_destination = (0x1000080, 0x10000C0, 0x1000100, 0x1000180)[index]
        if (attempt, epoch, source, destination, count, direction, status) != (
            index + 1,
            index + 1,
            0x40000,
            expected_destination,
            64,
            2,
            2,
        ):
            raise ValueError("DMA request/completion identity differs from declared operation")
        if before != previous_after:
            raise ValueError("DMA event producer is not causally contiguous")
        previous_after = after
        # The full event/consumer audit admits every correlated4-byte fault
        # witness. They remain one completed64-byte DMA operation here.
        if names[index] not in byte_fields:
            raise ValueError("DMA destination bytes absent")
        expected_bytes = reference["input_bytes"] if index in (0, 3) else reference["denied_bytes"]
        if byte_fields[names[index]] != expected_bytes:
            raise ValueError("DMA destination byte witness differs from the declared request")
        samples.append(
            {
                "value": kind,
                "model_context": CONTEXTS["H07"][index],
                "request_ordinal": attempt,
                "mapping_epoch": epoch,
                "destination_bytes": byte_fields[names[index]],
                "native_fault_records": event_witnesses[index + 1]["native_fault_records"],
                "access_stride_bytes": event_witnesses[index + 1]["access_stride_bytes"],
            }
        )
    return samples


def select_samples(profile, item):
    """Return actual selected numerical samples; malformed/missing stays absent."""
    values = item.get("actual_observables", {})
    if profile == "H01":
        if not receipt_complete(item.get("target")):
            return []
        snapshots = item.get("observed_scalars", [])
        if not snapshots or any(len(row) != 38 for row in snapshots):
            return []
        from ..spike import parse_debug_values

        if parse_debug_values(item["target"].get("stderr", ""), len(snapshots)) != snapshots:
            raise ValueError("instruction snapshots differ from retained Spike scalar transcript")
        return [{"value": uint(row[35], 32) if row[0] == 0x80000800 else 0xFFFFFFFF} for row in snapshots]
    if profile == "H02":
        from .contracts import exact_words, integer_reference

        if not receipt_complete(item.get("target")):
            return []
        context = {"aarch64": "aarch64", "x86-64": "x86_64"}[item["configuration"]]
        actual = item["observed_uint64"]
        if len(actual) != 6:
            return []
        if exact_words(item["target"]["stdout"], 6) != [uint(value) for value in actual]:
            raise ValueError("architectural program state differs from raw target words")
        reference = integer_reference(*[uint(value) for value in item["operands_uint64"]])
        return [{"value": pack(actual), "reference": pack(reference), "model_context": context}]
    if profile == "H03":
        windows = item.get("retirement_windows")
        if (
            item.get("configuration") not in CONTEXTS["H03"]
            or not windows
            or not receipt_complete(item.get("target"))
        ):
            return []
        from ..microarchitecture import _guest_exit
        from .simulation import retirement_windows

        if not _guest_exit(item["target"])["accepted"]:
            return []

        trace = item["retirement_trace"]
        if (
            not isinstance(trace, str)
            or hashlib.sha256(trace.encode()).hexdigest() != item["retirement_trace_sha256"]
            or retirement_windows(trace, windows["clock_period_ticks"], windows["window_cycles"]) != windows
        ):
            raise ValueError("retirement windows differ from retained raw timestamp trace")
        return [
            {
                "value": uint(delta),
                "model_context": item["configuration"],
                "simulation_tick": windows["first_tick"]
                + index * windows["clock_period_ticks"] * windows["window_cycles"],
            }
            for index, delta in enumerate(windows["retirement_deltas"])
        ]
    if profile == "H04":
        from ..microarchitecture import _guest_exit

        if item.get("configuration") != "two-core-ArmO3CPU-CHI-Ruby-store-buffering-litmus":
            return []
        if not receipt_complete(item.get("target")) or not _guest_exit(item["target"])["accepted"]:
            return []
        pair, words = (
            values["completed_litmus_pair"],
            [uint(value) for value in values["architectural_words"]],
        )
        actual_words = [
            int(value, 16) for value in re.findall(r"(?m)^([0-9a-f]{16})\r?$", item["target"]["stdout"])
        ]
        if actual_words != words or len(words) != 6 or words[:2] != pair:
            raise ValueError("actual litmus pair/completion differs from retained native words")
        store = uint(item["store_value"])
        allowed = sorted(
            [int(a), int(b)]
            for a, b in re.findall(
                r"(?im)^0:X4=([0-9]+); 1:X4=([0-9]+);?$", item["independent_reference_run"].get("stdout", "")
            )
        )
        if (
            not receipt_complete(item.get("target"))
            or not _guest_exit(item["target"])["accepted"]
            or not receipt_complete(item.get("independent_reference_run"))
            or allowed != [[0, 0], [0, store], [store, 0], [store, store]]
            or allowed != item["herd_allowed_outcomes"]
            or pair not in allowed
            or words != [*pair, store, store, store, 1]
        ):
            return []
        return [{"value": 2 * int(pair[0] == store) + int(pair[1] == store)}]
    if profile == "H05":
        if "AC_EXIT_BOOT_STATUS" not in values or not receipt_complete(item.get("target"), successful=False):
            return []
        return [handoff_pair(item)]
    if profile == "H06":
        return descriptor_samples(item)
    if profile == "H07":
        return dma_samples(item)
    if profile == "H08":
        receipts, transcripts, recording = item["raw_receipts"], item["serial_transcripts"], item["recording"]
        raw = base64.b64decode(recording["payload"], validate=True)
        if (
            recording["status"] != "retained"
            or not raw
            or len(raw) != recording["bytes"]
            or hashlib.sha256(raw).hexdigest() != recording["sha256"]
            or any(
                not receipt_complete(receipts[name])
                or transcripts[name].get("error")
                or transcripts[name]["stdout"].count("AC_STATE_COMPLETE=1") != 1
                for name in ("record", "replay")
            )
        ):
            return []
        for name in ("record", "replay"):
            states = re.findall(r"(?m)^AC_STATE_AFTER=([0-9a-f]{16})\r?$", transcripts[name]["stdout"])
            if len(states) != 1 or int(states[0], 16) != uint(values[name], 32):
                raise ValueError("recorded/replayed state differs from retained UART transcript")
        return [{"value": uint(values["replay"], 32), "reference": uint(values["record"], 32)}]
    if profile == "S15":
        if item.get("configuration") != "kvm-native-state" or not receipt_complete(
            item.get("target"), successful=False
        ):
            return []
        if not receipt_complete(item.get("admission")):
            return []
        from .replay import state_reference

        text = item["serial_transcript"]["stdout"]
        if item["serial_transcript"].get("error"):
            return []
        states = re.findall(r"(?m)^AC_STATE_AFTER=([0-9a-f]{16})\r?$", text)
        if len(states) != 1 or int(states[0], 16) != uint(values["guest_state"], 32):
            raise ValueError("KVM operation state differs from actual UART result")
        native = [
            uint(values["guest_state"], 32),
            item["target"]["returncode"] & ((1 << 32) - 1),
            text.count("AC_STATE_COMPLETE=1"),
        ]
        reference = [state_reference(item["seed"], bytes.fromhex(item["input_hex"])), 0, 1]
        return [{"value": pack(native, 32), "reference": pack(reference, 32)}]
    raise ValueError("unknown hardware population")
