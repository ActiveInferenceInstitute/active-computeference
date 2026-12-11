"""Independent exact request-to-event accounting for the pinned virtual target.

The unit remains one64-byte EDU DMA command. Fault records are correlated
sub-access witnesses, never extra Bernoulli trials. Historical logs without
the full queue/event/consumer records cannot satisfy this observer contract.
"""

from __future__ import annotations

import re


def fault_reference(destination: int, count: int, fault_type: int) -> list[list[int]]:
    """Derive raw SMMUv3 words from QEMU8.2.2's unassigned-access semantics.

    EDU submits one pci_dma_write(count). physmem's denied IOMMU translation
    uses io_mem_unassigned; its unspecified max_access_size defaults to4.
    The write loop advances by that bounded aligned size and retries each
    translation. Full8word events encode write/RnW0 and stage2/S2=1.
    """
    if (
        type(destination) is not int
        or not 0 <= destination < (1 << 64) - 64
        or destination % 4
        or type(count) is not int
        or count != 64
        or type(fault_type) is not int
        or fault_type not in {16, 19}
    ):
        raise ValueError("only the admitted aligned64-byte stage2 fault request is supported")
    return [
        [fault_type, 8, 0, 1 << 7, address & 0xFFFFFFFF, address >> 32, 0, 0]
        for address in range(destination, destination + count, 4)
    ]


def _records(text: str, label: str, width: int) -> list[tuple[int, list[int]]]:
    found = []
    for index, line in enumerate(text.splitlines()):
        if line.startswith(label + "="):
            value = line[len(label) + 1 :]
            if not re.fullmatch(r"[0-9a-f]{" + str(width * 16) + r"}", value):
                raise ValueError("malformed full SMMU queue/event/consumer record")
            found.append((index, [int(value[n : n + 16], 16) for n in range(0, len(value), 16)]))
    return found


def audit_event_transcript(text: str, attempts: list[list[int]]) -> list[dict]:
    """Require exact complete attributed events and explicit queue ownership.

    Full producer/consumer words retain wrap and overflow bits. A full16entry
    ring is permitted only when all16 independently expected records exist;
    GERROR/GERRORN must stay zero and explicit consumer acknowledgements must
    empty it before the next command. No inferred or missing entry is admitted.
    """
    if not isinstance(text, str) or len(text) > 65536 or len(attempts) != 5:
        raise ValueError("bounded complete five-command SMMU transcript required")
    queues = _records(text, "AC_DMA_QUEUE_RECORD", 12)
    events = _records(text, "AC_DMA_EVENT_RECORD", 12)
    consumes = _records(text, "AC_DMA_CONSUME_RECORD", 8)
    operations = _records(text, "AC_DMA_ATTEMPT_RECORD", 12)
    if len(queues) != 5 or len(consumes) != 2 or [row for _, row in operations] != attempts:
        raise ValueError("complete queue and consumer records required for every DMA command")
    if [row[:2] for _, row in consumes] != [[2, 2], [3, 3]]:
        raise ValueError("only the two denied commands own consumer acknowledgements")
    expected_events = []
    expected_consumes = []
    output = []
    previous_producer = previous_consumer = 0
    for index, (queue_position, queue) in enumerate(queues):
        expected_request = (
            [0, 1, 0x1000000, 0x40000, 64, 0, 0]
            if index == 0
            else [index, index, 0x40000, (0x1000080, 0x10000C0, 0x1000100, 0x1000180)[index - 1], 64, 2, 2]
        )
        if len(attempts[index]) != 12 or attempts[index][:7] != expected_request:
            raise ValueError("actual DMA request identity/epoch/length/direction/completion differs")
        attempt, epoch, _, destination, count, _, _, before, after, kind, sid, iova = attempts[index]
        denied = index in (2, 3)
        expected_kind = {2: 19, 3: 16}.get(index, 0)
        reference = fault_reference(destination, count, expected_kind) if denied else []
        expected_after = (previous_producer + len(reference)) & 31
        if queue != [
            attempt,
            epoch,
            previous_producer,
            previous_consumer,
            expected_after,
            previous_consumer,
            0,
            0,
            0,
            0,
            0x40230004,
            13,
        ]:
            raise ValueError(
                "SMMU producer/consumer/wrap/error/base/config differs from exact request accounting"
            )
        if (before, after, kind, sid, iova) != (
            previous_producer,
            expected_after,
            expected_kind,
            8 if denied else 0,
            destination if denied else 0,
        ):
            raise ValueError("DMA summary differs from full attributed event accounting")
        operation_position = operations[index][0]
        if queue_position >= operation_position:
            raise ValueError("queue capture must precede completion summary")
        for ordinal, words in enumerate(reference):
            expected_events.append([attempt, epoch, ordinal, (previous_producer + ordinal) & 15, *words])
        selected = [(position, row) for position, row in events if row[0] == attempt]
        if any(not queue_position < position < operation_position for position, _ in selected):
            raise ValueError("fault event capture is outside its completed command bracket")
        if index < 4 and operation_position >= queues[index + 1][0]:
            raise ValueError("DMA commands are not causally ordered")
        if denied:
            expected_consumes.append(
                [attempt, epoch, expected_after, previous_consumer, expected_after, expected_after, 0, 0]
            )
            consume_position = consumes[index - 2][0]
            if not operation_position < consume_position < queues[index + 1][0]:
                raise ValueError("consumer acknowledgement is outside its mapping lifetime")
            previous_consumer = expected_after
        previous_producer = expected_after
        output.append(
            {
                "request_ordinal": attempt,
                "mapping_epoch": epoch,
                "fault_type": expected_kind,
                "native_fault_records": len(reference),
                "access_stride_bytes": 4 if denied else None,
                "producer_before": before,
                "producer_after": after,
                "consumer_after_ack": previous_consumer,
            }
        )
    if [row for _, row in events] != expected_events:
        raise ValueError("complete ordered raw fault words differ from independent SID/access/IOVA reference")
    if [row for _, row in consumes] != expected_consumes:
        raise ValueError("consumer acknowledgement state differs from exact ring ownership")
    return output
