"""Independently admit the bounded S08 cache-expiry probe from retained observations."""

from __future__ import annotations

import re

from .contracts import DNS_EXPIRY_DESIGN, GROUP_SEEDS
from .oracles import dns_a_response_reference

_DNS_A = re.compile(r"^(\S+)[ \t]+([0-9]{1,10})[ \t]+IN[ \t]+A[ \t]+(\S+)[ \t]*$", re.MULTILINE)
_DNS_OK = re.compile(r"^;; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: [0-9]+[ \t]*$", re.MULTILINE)


def _require(value, reason):
    if not value:
        raise ValueError(reason)


def _ns(value):
    _require(type(value) is str and re.fullmatch(r"[1-9][0-9]{0,18}", value), "invalid monotonic time receipt")
    return int(value)


def _packet(wire):
    _require(type(wire) is str and 24 <= len(wire) <= 8192 and re.fullmatch(r"(?:[0-9a-f]{2})+", wire),
             "complete bounded DNS wire receipt required")
    return bytes.fromhex(wire)


def _origin_times(ledger, name, bounds, ttl):
    _require(type(ledger) is list and len(ledger) <= 4096, "bounded DNS origin ledger required")
    by_probe = [[] for _ in bounds]
    previous = 0
    for origin in ledger:
        _require(isinstance(origin, dict), "DNS origin record must be an object")
        origin_name = origin.get("name")
        if origin_name != name:
            _require(not isinstance(origin_name, str) or not origin_name.startswith("expiry-"),
                     "foreign expiry hostname in this isolated origin ledger")
            continue
        received = _ns(origin["received_monotonic_ns"])
        replied = _ns(origin["response_sent_monotonic_ns"])
        _require(previous < received <= replied, "DNS origin receipts overlap or have inconsistent ordering")
        previous = replied
        positions = [i for i, (start, stop) in enumerate(bounds) if start <= received <= replied < stop]
        _require(len(positions) == 1, "DNS origin exchange lies outside its one client query interval")
        answer = dns_a_response_reference(_packet(origin["query_hex"]), _packet(origin["response_hex"]),
                                          expected_name=name)
        _require(answer["address"] == "127.0.0.1" and answer["ttl_seconds"] == ttl == origin["ttl_seconds"],
                 "origin A answer or actual wire TTL differs from registered expiry design")
        by_probe[positions[0]].append(replied)
    return by_probe


def _check_answer(query, name, ttl, sent, window):
    start, stop = window
    process = query["dig"]
    stdout = process["stdout"]
    _require(type(stdout) is str and 0 < len(stdout) <= 65536 and isinstance(process, dict)
             and type(process["returncode"]) is int and process["returncode"] == 0
             and process["outcome"] == "passed" and process["output_truncated"] is False
             and process["executable_unchanged"] is True and process["termination_reason"] is None
             and type(process["elapsed_ns"]) is int and 0 < process["elapsed_ns"] <= stop - start,
             "bounded successful dig process and elapsed clock receipt required")
    answers = _DNS_A.findall(stdout)
    _require(len(answers) == 1 and len(_DNS_OK.findall(stdout)) == 1, "exact one complete NOERROR dig A answer required")
    owner, served_ttl, address = answers[0]
    served_ttl = int(served_ttl)
    age = stop - sent
    _require(owner.removesuffix(".").lower() == name and address == "127.0.0.1" and 0 < served_ttl <= ttl
             and query["decoded"] == {"rcode": 0, "addresses": [address]}
             and served_ttl == query["answer_ttl_seconds"] and ttl == query["origin_ttl_seconds"]
             and _ns(query["origin_response_monotonic_ns"]) == sent and query["origin_age_ns"] == str(age)
             and (0 <= age < ttl * 1_000_000_000) and query["freshness_admitted"] is True,
             "dig answer or origin freshness receipt disagrees with the independent expiry evidence")


def cache_expiry_reference(raw):
    """Recompute the fixed miss/hit/miss predicate and its admitted time bracket.

    Assessment under the new design requires the new evidence. Older TTL-one
    results remain interpretable with their retained original source and receipt.
    """
    design = raw["configuration"]["dns_cache_expiry"]
    _require(design == DNS_EXPIRY_DESIGN, "S08 cache-expiry evidence uses a different protocol")
    probes = raw["expiry"]
    _require(type(probes) is list and len(probes) == 3, "exactly three DNS expiry query receipts required")
    _require(all(isinstance(probe, dict) for probe in probes), "expiry query receipt must be an object")
    name = probes[0]["hostname"]
    seed = GROUP_SEEDS[raw["group"]]
    nonce = r"[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}"
    _require(isinstance(name, str) and re.fullmatch(rf"expiry-{seed}-{nonce}\.gnn\.test", name)
             and all(probe["hostname"] == name for probe in probes),
             "expiry queries do not bind to the original group hostname and fresh UUIDv4 scope")
    bounds = [(_ns(probe["query_start_monotonic_ns"]), _ns(probe["query_end_monotonic_ns"])) for probe in probes]
    (prime_start, prime_end), (warm_start, warm_end), (cold_start, cold_end) = bounds
    _require(prime_start < prime_end <= warm_start < warm_end <= cold_start < cold_end,
             "expiry query time receipts do not form three ordered intervals")

    ttl = design["origin_ttl_seconds"]
    by_probe = _origin_times(raw["upstream"], name, bounds, ttl)
    counts = [len(rows) for rows in by_probe]
    _require(all(type(probe["upstream_query_count"]) is int for probe in probes)
             and counts == [probe["upstream_query_count"] for probe in probes],
             "client upstream counts disagree with the exact origin ledger")
    _require(bool(by_probe[0]), "DNS prime has no authoritative origin response")
    sent = by_probe[0][-1]
    for query, origin_times, window in zip(probes, by_probe, bounds, strict=True):
        if origin_times:
            sent = origin_times[-1]
        _check_answer(query, name, ttl, sent, window)

    warm_age = warm_end - by_probe[0][-1]
    cold_delay = cold_start - prime_end
    observed = {"origin_ttl_seconds": ttl, "upstream_query_counts": counts,
                "warm_completed_after_prime_origin_ns": warm_age, "cold_started_after_prime_end_ns": cold_delay}
    expected = {"origin_ttl_seconds": ttl, "upstream_query_counts": [1, 0, 1],
                "warm_completed_max_after_prime_origin_ns": design["warm_completion_max_after_origin_ns"],
                "cold_start_after_prime_end_interval_ns": [design["cold_start_min_after_prime_end_ns"],
                                                          design["cold_start_max_after_prime_end_ns"]]}
    lower, upper = expected["cold_start_after_prime_end_interval_ns"]
    admitted = (counts == expected["upstream_query_counts"]
                and 0 < warm_age <= expected["warm_completed_max_after_prime_origin_ns"]
                and lower <= cold_delay <= upper)
    return observed, expected, admitted
