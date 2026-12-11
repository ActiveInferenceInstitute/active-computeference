"""Lossless typed projection of native retry collector rows and explicit controls."""

from __future__ import annotations

from collections import Counter

from active_computeference.campaigns.trace_controls import controls
from active_computeference.stack.events import ClockStamp, Event, TypedValue


def trace_controls(raw, dependencies):
    events, clocks, fields = [], {}, {}
    for target_index, target in enumerate(raw.get("targets", [])):
        source, previous = "retry.target." + str(target_index), None
        clocks[source] = {"domains": ["guest.CLOCK_MONOTONIC/ns"], "kinds": ["empirical"]}
        for row in target.get("events", []):
            identifier = source + ":" + str(row["sequence"])
            payload = {"native_kind": TypedValue("text", row["kind"], units="native event kind")}
            if row["kind"] == "actor.response":
                payload["checksum"] = TypedValue(
                    "uint", int(row["actor"]["checksum"]), 64, "integer checksum"
                )
            if "request_id" in row:
                payload["request_id"] = TypedValue("text", row["request_id"], units="canonical request UUID")
            kind = "retry.actor-response" if row["kind"] == "actor.response" else "retry.target-event"
            event = Event(
                identifier,
                source,
                "retry.observer",
                kind,
                row.get("request_id", source),
                row["sequence"],
                ClockStamp("guest.CLOCK_MONOTONIC/ns", row["monotonic_ns"], 1, "empirical"),
                payload,
                (previous,) if previous else (),
                outcome="observed",
            )
            fields.setdefault(
                kind,
                {"native_kind": {k: v for k, v in payload["native_kind"].to_dict().items() if k != "value"}},
            )
            if kind == "retry.actor-response":
                fields[kind]["checksum"] = {
                    k: v for k, v in payload["checksum"].to_dict().items() if k != "value"
                }
            events.append(event.to_dict())
            previous = identifier
    contract = {
        "payload_contracts": fields,
        "source_clocks": clocks,
        "expected_counts": dict(Counter(e["kind"] for e in events)),
        "dependency_identities": dependencies,
    }
    return controls(
        {"events": events, "dependency_identities": dependencies},
        contract,
        selected_kind="retry.actor-response",
        selected_field="checksum",
    )
