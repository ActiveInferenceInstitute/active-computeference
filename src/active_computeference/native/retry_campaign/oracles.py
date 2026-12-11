"""Independent finite invariants for native correlated retry histories."""

from __future__ import annotations

from collections import Counter


def assess(raw: dict) -> dict:
    clients = raw.get("clients", {})
    full = clients.get("full", {}).get("requests", [])
    events = [row for target in raw.get("targets", []) for row in target.get("events", [])]
    reasons, witnesses = [], {}
    receipt_rows = raw.get("rows", [])
    keys = [r[0] for r in receipt_rows]
    if len(keys) != len(set(keys)):
        reasons.append("native receipt key uniqueness violated")
    by_label = {r["input"]["mode"]: r for r in full}
    retry = [r for r in full if r["input"]["mode"] == "retry"]
    witnesses["retry:retries"] = (
        len(retry) == 3
        and [r["native_status"] for r in retry] == ["UNAVAILABLE", "OK", "OK"]
        and keys.count(retry[0]["input"]["key"]) == 1
    )
    witnesses["retry:backpressure"] = any(r["native_status"] == "RESOURCE_EXHAUSTED" for r in full) and any(
        e["kind"] == "request.backpressure" for e in events
    )
    cancel = by_label.get("cancel")
    witnesses["retry:cancellation"] = (
        bool(cancel)
        and cancel["native_status"] in ("CANCELLED", "DEADLINE_EXCEEDED")
        and cancel["input"]["key"] not in keys
        and any(
            e["kind"] == "request.cancellation-sent" and e["request_id"] == cancel["input"]["request_id"]
            for e in events
        )
    )
    skew = [r for r in full if r["input"]["mode"].startswith("skew")]
    witnesses["retry:database-aborts"] = (
        len(skew) == 2
        and sorted(r["native_status"] for r in skew) == ["ABORTED", "OK"]
        and any(e["kind"] == "database.completed" and "40001" in e["stderr"] for e in events)
    )
    witnesses["retry:contention"] = witnesses["retry:database-aborts"] and raw.get("slot_remaining_sum") == 1
    reset = raw.get("reset", {})
    recover = clients.get("recover", {}).get("requests", [])
    witnesses["retry:reset-races"] = (
        reset.get("observed_active_pg_sleep") is True
        and reset.get("killed_owned_group") is True
        and reset.get("receipt_absent_after_disconnect") is True
        and len(recover) == 2
        and all(r["native_status"] == "OK" for r in recover)
        and keys.count(recover[0]["input"]["key"]) == 1
    )
    jfr = raw.get("actor", {}).get("observations") or {}
    gc_requests = {
        r["input"]["request_id"]
        for r in full
        if r["input"]["operation"] == "gc" and r["native_status"] == "OK"
    }
    spans = jfr.get("requests", [])
    witnesses["retry:gc-pauses"] = (
        bool(gc_requests)
        and any(
            s["request_id"] in gc_requests and s["operation"] == "gc" and s["intersecting_gc_pauses"]
            for s in spans
        )
        and not jfr.get("data_loss_events", [])
    )
    brackets, bad = [], []
    for row in events:
        if row["kind"] != "actor.response":
            continue
        actor = row["actor"]
        left = int(row["outer_begin_ns"]) - int(actor["begin_ns"])
        right = int(row["outer_end_ns"]) - int(actor["end_ns"])
        item = {
            "request_id": row["request_id"],
            "minimum_offset_ns": str(left),
            "maximum_offset_ns": str(right),
            "uncertainty_width_ns": str(right - left),
            "clock_pair": "JVM nanoTime → guest CLOCK_MONOTONIC/ns",
            "assumption": "same clock rate during one short request, unknown offset bounded by request/response brackets",
        }
        brackets.append(item)
        if right < left or actor["request_id"] != row["request_id"]:
            bad.append(row["request_id"])
    witnesses["retry:uncertain-clocks"] = (
        bool(brackets) and not bad and all(int(v["uncertainty_width_ns"]) > 0 for v in brackets)
    )
    # Independent checksum is integer arithmetic, not the target's result or a
    # posterior. Native receipt values and request-correlated actor outputs both
    # have to agree with the fixed work/gc computation.
    expected = 500000 * 499999 // 2
    input_by_id = {
        r["input"]["request_id"]: r["input"]
        for client in clients.values()
        for r in client.get("requests", [])
    }
    checksum_ok = bool(receipt_rows)
    for row in receipt_rows:
        if len(row) != 3 or row[1] not in input_by_id:
            checksum_ok = False
            continue
        submitted = input_by_id[row[1]]
        wanted = expected + (63 if submitted["operation"] == "gc" else 0)
        checksum_ok &= row[0] == submitted["key"] and type(row[2]) is str and row[2] == str(wanted)
    for event in events:
        if event["kind"] == "actor.response":
            actor = event["actor"]
            submitted = input_by_id.get(event["request_id"])
            checksum_ok &= submitted is not None and actor.get("request_id") == event["request_id"]
            if submitted is not None:
                checksum_ok &= actor.get("op") == submitted["operation"] and actor.get("checksum") == str(
                    expected + (63 if submitted["operation"] == "gc" else 0)
                )
    for capability, present in witnesses.items():
        if not present:
            reasons.append(capability + " native witness absent or predicate failed")
    if not checksum_ok:
        reasons.append("independent exact checksum disagrees with native receipt")
    return {
        "outcome": "passed" if not reasons else "failed",
        "reasons": reasons,
        "capabilities": witnesses,
        "clock_brackets": brackets,
        "checksum_equal": checksum_ok,
        "receipt_count": len(receipt_rows),
        "native_status_counts": dict(Counter(r["native_status"] for r in full)),
        "independence_limits": [
            "Finite actual history checks do not enumerate all schedules",
            "Clock brackets assume equal clock rate over each bounded request, never zero offset",
            "Owned PostgreSQL abort/reset scope does not establish physical crash durability",
        ],
    }
