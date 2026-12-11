"""Typed retained-trace admission and explicit, non-adopted corruption controls.

This checks declared trace contracts. It neither authenticates measurements nor
establishes completeness beyond the independently admitted native denominator.
"""

from __future__ import annotations

import copy
from collections import Counter

from ..stack.events import Event
from ..stack.native_trials import causal_order
from ..store import digest

KINDS = ("types", "units", "ordering", "clocks", "trace_completeness", "dependency_identities")


def _unadmitted_marker(base, admitted):
    """Choose an actually different marker even when source data use our prefix."""
    for index in range(len(admitted) + 1):
        candidate = base if index == 0 else base + ":" + str(index)
        if candidate not in admitted:
            return candidate
    raise ValueError("no distinct control marker within its finite inventory")


def assess_trace(envelope: dict, contract: dict) -> dict:
    reasons, parsed = [], []
    try:
        if (
            set(envelope) != {"events", "dependency_identities"}
            or not isinstance(envelope["events"], list)
            or not 2 <= len(envelope["events"]) <= 100000
        ):
            raise ValueError("bounded retained trace with explicit dependency identities required")
        if envelope["dependency_identities"] != contract["dependency_identities"]:
            reasons.append("dependency identities differ from the admitted trace contract")
        for raw in envelope["events"]:
            event = Event.from_dict(raw)
            parsed.append(event)
            if event.kind not in contract["payload_contracts"]:
                reasons.append("unadmitted event kind")
                continue
            for field, required in contract["payload_contracts"][event.kind].items():
                value = event.payload.get(field)
                actual = (
                    {k: v for k, v in value.to_dict().items() if k != "value"} if value is not None else None
                )
                if actual != required:
                    reasons.append("native payload type/width/units/address domain differs: " + field)
            clock = contract["source_clocks"].get(event.source)
            if (
                clock is None
                or event.clock.domain not in clock["domains"]
                or event.clock.kind not in clock["kinds"]
            ):
                reasons.append("native clock domain/kind is outside admission")
        if dict(Counter(event.kind for event in parsed)) != contract["expected_counts"]:
            reasons.append("native trace count differs from the admitted denominator")
        order, ticks = {}, {}
        for event in parsed:
            key = (event.source, event.epoch)
            if key in order and event.sequence != order[key] + 1:
                reasons.append("per-source logical sequence is missing, reversed or duplicated")
            order[key] = event.sequence
            clock_key = (*key, event.clock.domain)
            if clock_key in ticks and event.clock.ticks < ticks[clock_key]:
                reasons.append("native local monotonic clock runs backwards")
            ticks[clock_key] = event.clock.ticks
        causal_order(parsed)
        if len({e.event_id for e in parsed}) != len(parsed):
            reasons.append("duplicate native event identity")
    except (ValueError, TypeError, KeyError) as error:
        reasons.append(type(error).__name__ + ": " + str(error))
    return {
        "outcome": "failed" if reasons else "passed",
        "reasons": sorted(set(reasons)),
        "native_events_checked": len(parsed),
        "contract_sha256": digest(contract),
        "authenticity_established": False,
    }


def controls(envelope: dict, contract: dict, *, selected_kind: str, selected_field: str) -> dict:
    baseline = assess_trace(envelope, contract)
    if baseline["outcome"] != "passed":
        return {
            "baseline": baseline,
            "controls": [],
            "outcome": "inconclusive",
            "reason": "a failed original trace cannot demonstrate valid corruption sensitivity",
        }
    rows, original_sha = [], digest(envelope)
    for kind in KINDS:
        changed = copy.deepcopy(envelope)
        event = next(row for row in changed["events"] if row["kind"] == selected_kind)
        if kind == "types":
            value = event["payload"][selected_field]
            value["kind"] = "bool" if value["kind"] == "text" else "text"
        elif kind == "units":
            value = event["payload"][selected_field]
            value["units"] = _unadmitted_marker("intentionally-wrong-unit", [value.get("units")])
        elif kind == "ordering":
            same = [
                i
                for i, row in enumerate(changed["events"])
                if row["source"] == event["source"] and row["epoch"] == event["epoch"]
            ]
            if len(same) < 2:
                raise ValueError("ordering negative control requires two actual same-source events")
            a, b = same[:2]
            changed["events"][a], changed["events"][b] = changed["events"][b], changed["events"][a]
        elif kind == "clocks":
            domains = contract["source_clocks"][event["source"]]["domains"]
            event["clock"]["domain"] = _unadmitted_marker("intentionally-unadmitted-clock", domains)
        elif kind == "trace_completeness":
            changed["events"].pop()
        else:
            # JSON object order has no semantic role. Canonical CAS serialization
            # sorts keys, so the same retained input must select the same target
            # before and after publication/readmission.
            key = sorted(changed["dependency_identities"])[0]
            identities = changed["dependency_identities"]
            identities[key] = _unadmitted_marker("intentionally-stale-identity", [identities[key]])
        result = assess_trace(changed, contract)
        changed_sha = digest(changed)
        mutation_applied = changed_sha != original_sha
        rows.append(
            {
                "kind": kind,
                "mutation_applied": mutation_applied,
                "detected": mutation_applied and result["outcome"] == "failed",
                "assessment": result,
                "mutated_trace": changed,
                "mutated_trace_sha256": changed_sha,
                "adoption": "intentional retained-trace negative control; empirical discrepancies are reviewed separately",
            }
        )
    return {
        "baseline": baseline,
        "controls": rows,
        "outcome": "passed" if all(row["detected"] for row in rows) else "failed",
        "contract": contract,
        "original_trace_sha256": original_sha,
        "limits": [
            "Contract checks cannot authenticate native measurements or discover unobserved events",
            "No global order is inferred between unrelated clock domains or independent sources",
        ],
    }


def batch_controls(batch: dict, mapping: dict) -> dict:
    """Apply explicit controls to a retained native rate-query trace.

    The original batch must already have been admitted under its native collector
    protocol. This derives structural checks, never an empirical accuracy claim.
    """
    from ..trial_evidence.contracts import EventBatch, ProjectionMapping

    admitted, rule = EventBatch.model_validate(batch), ProjectionMapping.model_validate(mapping)
    fields = {
        rule.field: {
            "kind": rule.value_kind,
            "width_bits": rule.width_bits,
            "units": rule.units,
            "address_space": rule.address_space,
            "endianness": rule.endianness,
        }
    }
    if rule.reference_field:
        fields[rule.reference_field] = dict(fields[rule.field])
    if rule.return_field:
        fields[rule.return_field] = {
            "kind": "sint",
            "width_bits": rule.return_width_bits,
            "units": rule.return_units,
            "address_space": None,
            "endianness": None,
        }
    clocks = {}
    for row in admitted.events:
        entry = clocks.setdefault(row["source"], {"domains": [], "kinds": []})
        for name, key in (("domains", "domain"), ("kinds", "kind")):
            if row["clock"][key] not in entry[name]:
                entry[name].append(row["clock"][key])
    dependencies = {
        key: getattr(admitted, key)
        for key in (
            "target_id",
            "boot_id",
            "workload_configuration_sha256",
            "collector_id",
            "collector_source_sha256",
            "protocol_sha256",
        )
    }
    contract = {
        "payload_contracts": {rule.event_kind: fields},
        "source_clocks": clocks,
        "expected_counts": admitted.expected_counts,
        "dependency_identities": dependencies,
    }
    return controls(
        {"events": admitted.events, "dependency_identities": dependencies},
        contract,
        selected_kind=rule.event_kind,
        selected_field=rule.field,
    )
