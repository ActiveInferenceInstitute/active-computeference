"""Lossless typed Ethernet/application projection and six retained controls."""

from __future__ import annotations

from collections import Counter

from active_computeference.campaigns.trace_controls import controls
from active_computeference.stack.events import ClockStamp, Event, TypedValue

from ..request_composition import _app_events


def composition_controls(raw: dict, assessment: dict, dependencies: dict) -> dict:
    events, fields, clocks = [], {}, {}
    source = "request.actual-Ethernet-observer"
    domain = "PCAP.CLOCK_REALTIME/ns"
    clocks[source] = {"domains": [domain], "kinds": ["empirical"]}
    for packet in assessment.get("capture", {}).get("packets", []):
        protocol = packet.get("ip_protocol")
        kind = (
            "request.ethernet.ipv4.tcp"
            if protocol == 6
            else "request.ethernet.ipv4.udp"
            if protocol == 17
            else "request.ethernet.other"
        )
        payload = {
            "ethertype": TypedValue("uint", packet["ethertype"], 16, "EtherType code"),
            "frame_bytes": TypedValue("uint", packet["frame_bytes"], 32, "byte"),
            "source_mac": TypedValue("text", packet["source_mac"], units="Ethernet MAC address"),
            "destination_mac": TypedValue("text", packet["destination_mac"], units="Ethernet MAC address"),
        }
        if protocol in (6, 17):
            payload.update(
                {
                    "source_port": TypedValue("uint", packet["source_port"], 16, "port"),
                    "destination_port": TypedValue("uint", packet["destination_port"], 16, "port"),
                    "source_ip": TypedValue("text", packet["source_ip"], units="IPv4 address"),
                    "destination_ip": TypedValue("text", packet["destination_ip"], units="IPv4 address"),
                }
            )
        ordinal = packet["packet_index"]
        event = Event(
            source + ":" + str(ordinal),
            source,
            "request.trace-observer",
            kind,
            raw.get("experiment_id", "missing"),
            ordinal,
            ClockStamp(domain, packet["realtime_ns"], packet["timestamp_resolution_ns"], "empirical"),
            payload,
            outcome="observed",
        )
        events.append(event.to_dict())
        fields[kind] = {
            name: {key: value for key, value in typed.to_dict().items() if key != "value"}
            for name, typed in payload.items()
        }
    for event in _app_events(
        assessment.get("server_rows", []), raw.get("boot_id", "missing"), raw.get("experiment_id", "missing")
    ):
        events.append(event.to_dict())
        clocks[event.source] = {"domains": [event.clock.domain], "kinds": [event.clock.kind]}
        rule = {
            name: {key: value for key, value in typed.to_dict().items() if key != "value"}
            for name, typed in event.payload.items()
        }
        # Some native records legitimately omit an optional ledger sequence.
        # The required intersection is fixed by this event-kind projection;
        # every retained optional field still passes exact Event decoding.
        fields[event.kind] = {
            name: value for name, value in rule.items() if name in fields.get(event.kind, rule)
        }
    selected = "request.ethernet.ipv4.tcp"
    contract = {
        "payload_contracts": fields,
        "source_clocks": clocks,
        "expected_counts": dict(Counter(event["kind"] for event in events)),
        "dependency_identities": dependencies,
    }
    if not any(event["kind"] == selected for event in events):
        return {
            "outcome": "inconclusive",
            "controls": [],
            "reason": "actual retained TCP Ethernet packets absent",
            "contract": contract,
        }
    return controls(
        {"events": events, "dependency_identities": raw.get("dependency_identities", {})},
        contract,
        selected_kind=selected,
        selected_field="source_port",
    )
