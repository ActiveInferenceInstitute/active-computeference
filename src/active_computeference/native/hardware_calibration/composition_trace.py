"""Typed projection of actual UART words; clocks are logical receipt ordinals."""

from __future__ import annotations

import re
from collections import Counter

from active_computeference.campaigns.trace_controls import controls
from active_computeference.stack.events import ClockStamp, Event, TypedValue


def composition_controls(campaign: str, raw: dict, dependencies: dict) -> dict:
    if campaign not in {"dma", "boot"}:
        raise ValueError("fixed native hardware composition required")
    events, fields, clocks = [], {}, {}

    def uart(source, text):
        clocks[source] = {"domains": [source + "/UART-line-ordinal"], "kinds": ["logical"]}
        sequence = 0
        for line_number, line in enumerate(text.splitlines()):
            match = re.fullmatch(r"(AC_[A-Z0-9_]+)=([0-9a-f]{16})", line)
            if not match:
                continue
            name, value = match.groups()
            kind = campaign + ".uart." + name
            address = (
                "IOVA"
                if "IOVA" in name
                else "guest physical"
                if name.endswith(("_GPA", "_POINTER", "_BASE"))
                else None
            )
            units = "byte address" if address else "exact native unsigned word"
            payload = {
                "field": TypedValue("text", name, units="native field name"),
                "value": TypedValue("uint", int(value, 16), 64, units, address),
            }
            events.append(
                Event(
                    source + ":" + str(sequence),
                    source,
                    "hardware.composition-observer",
                    kind,
                    source,
                    sequence,
                    ClockStamp(source + "/UART-line-ordinal", line_number, 0, "logical"),
                    payload,
                    outcome="observed",
                ).to_dict()
            )
            fields[kind] = {
                field: {key: val for key, val in typed.to_dict().items() if key != "value"}
                for field, typed in payload.items()
            }
            sequence += 1

    native = raw.get("native_observations", {})
    if campaign == "dma":
        uart(
            "dma.actual-inner-machine", native.get("composed_machine", {}).get("target", {}).get("stdout", "")
        )
        selected_kind = "dma.uart.AC_ABI_BRIDGE_STATE"
    else:
        for index, item in enumerate(native.get("firmware", {}).get("observations", [])):
            uart(
                "boot.firmware-machine." + str(index),
                item.get("target", {}).get("stdout", item.get("raw_uart", "")),
            )
        for index, item in enumerate(native.get("linux", [])):
            from .linux_boot import linux_boot_observations

            source = "boot.linux-machine." + str(index)
            domain = source + "/EFI-debug-record-ordinal"
            clocks[source] = {"domains": [domain], "kinds": ["logical"]}
            try:
                actual = linux_boot_observations(item.get("target", {}).get("stdout", ""))
            except ValueError:
                continue
            for ordinal, descriptor in enumerate(actual["efi_debug_descriptors"]):
                kind = "boot.linux-efi-descriptor"
                payload = {
                    "start": TypedValue(
                        "uint", int(descriptor["start_uint64"]), 64, "byte address", "guest physical"
                    ),
                    "end_inclusive": TypedValue(
                        "uint", int(descriptor["end_inclusive_uint64"]), 64, "byte address", "guest physical"
                    ),
                    "type": TypedValue("text", descriptor["type_name"], units="UEFI memory type name"),
                }
                events.append(
                    Event(
                        source + ":" + str(ordinal),
                        source,
                        "hardware.composition-observer",
                        kind,
                        source,
                        ordinal,
                        ClockStamp(domain, ordinal, 0, "logical"),
                        payload,
                        outcome="observed",
                    ).to_dict()
                )
                fields[kind] = {
                    field: {key: val for key, val in typed.to_dict().items() if key != "value"}
                    for field, typed in payload.items()
                }
        selected_kind = "boot.uart.AC_EXIT_BOOT_STATUS"
    contract = {
        "payload_contracts": fields,
        "source_clocks": clocks,
        "expected_counts": dict(Counter(item["kind"] for item in events)),
        "dependency_identities": dependencies,
    }
    if not any(event["kind"] == selected_kind for event in events):
        return {
            "outcome": "inconclusive",
            "controls": [],
            "reason": "required actual native UART event absent",
            "contract": contract,
        }
    return controls(
        {"events": events, "dependency_identities": raw.get("dependency_identities", {})},
        contract,
        selected_kind=selected_kind,
        selected_field="value",
    )
