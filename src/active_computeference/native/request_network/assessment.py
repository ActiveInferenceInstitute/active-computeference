"""Independent history, syscall and Ethernet correspondence predicates."""

from __future__ import annotations

import base64
import gzip
import hashlib
import io
import re


def decoded_artifacts(artifacts: dict) -> dict[str, bytes]:
    result, total = {}, 0
    for name, record in artifacts.items():
        if "/" in name or name in {"", ".", ".."} or record.get("encoding") != "gzip+base64":
            raise ValueError("bounded named gzip evidence artifact required")
        encoded = record["payload"]
        if len(encoded) > 4 * 1024 * 1024:
            raise ValueError("compressed raw artifact exceeds bound")
        compressed = base64.b64decode(encoded, validate=True)
        if hashlib.sha256(compressed).hexdigest() != record["compressed_sha256"]:
            raise ValueError("compressed raw artifact identity differs")
        with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as stream:
            payload = stream.read(2 * 1024 * 1024 + 1)
        total += len(payload)
        if (
            len(payload) > 2 * 1024 * 1024
            or total > 8 * 1024 * 1024
            or len(payload) != record["bytes"]
            or hashlib.sha256(payload).hexdigest() != record["sha256"]
        ):
            raise ValueError("complete bounded raw artifact identity differs")
        if b"PRIVATE KEY-----" in payload:
            raise ValueError("private credentials cannot enter raw evidence export")
        result[name] = payload
    return result


def wire_correspondence(trials: list[dict], rows: list[dict], capture: dict, ready: dict) -> dict:
    packets = capture["packets"]
    failures, links = [], []
    if capture.get("trace_complete") is not True:
        failures.append("complete actual packet trace absent")
    if (
        capture.get("clock_domain") != "PCAP CLOCK_REALTIME"
        or type(capture.get("timestamp_resolution_ns")) is not int
        or capture["timestamp_resolution_ns"] not in (1, 1000)
    ):
        failures.append("declared exact PCAP clock domain/precision units differ")
    expected_macs = {"192.0.2.1": "02:ac:00:00:00:01", "192.0.2.2": "02:ac:00:00:00:02"}
    for packet in packets:
        if any(
            type(packet.get(field)) is not int or not 0 <= packet[field] <= 65535
            for field in ("source_port", "destination_port")
            if field in packet
        ):
            failures.append("native transport port type/uint16 width differs")
        if packet.get("source_ip") in expected_macs and packet.get("destination_ip") in expected_macs:
            if (
                packet["source_mac"] != expected_macs[packet["source_ip"]]
                or packet["destination_mac"] != expected_macs[packet["destination_ip"]]
            ):
                failures.append("actual IPv4 Ethernet source/destination MAC identity differs")
    for trial in trials:
        dns = [packet for packet in packets if packet.get("dns", {}).get("hostname") == trial["hostname"]]
        queries = [
            packet
            for packet in dns
            if not packet["dns"]["response"]
            and packet.get("source_ip") == "192.0.2.1"
            and packet.get("destination_ip") == "192.0.2.2"
            and packet.get("destination_port") == ready["dns_port"]
        ]
        answers = [
            packet
            for packet in dns
            if packet["dns"]["response"]
            and packet.get("source_ip") == "192.0.2.2"
            and packet.get("destination_ip") == "192.0.2.1"
        ]
        matched_dns = (
            len(queries) == len(answers) == 1
            and queries[0]["dns"]["transaction_id"] == answers[0]["dns"]["transaction_id"]
            and queries[0]["source_port"] == answers[0]["destination_port"]
            and answers[0]["dns"]["rcode"] == trial.get("dns", {}).get("rcode")
        )
        if not matched_dns:
            failures.append(
                trial["case_id"] + ": exact actual DNS Ethernet query/response correspondence absent"
            )
        measured = trial.get("curl")
        if measured is None:
            continue
        client = (
            measured.get("local_ip"),
            measured.get("local_port"),
            measured.get("remote_ip"),
            measured.get("remote_port"),
        )
        forward = [
            packet
            for packet in packets
            if packet.get("ip_protocol") == 6
            and (
                packet.get("source_ip"),
                packet.get("source_port"),
                packet.get("destination_ip"),
                packet.get("destination_port"),
            )
            == client
        ]
        reverse = [
            packet
            for packet in packets
            if packet.get("ip_protocol") == 6
            and (
                packet.get("destination_ip"),
                packet.get("destination_port"),
                packet.get("source_ip"),
                packet.get("source_port"),
            )
            == client
        ]
        matched_tcp = (
            client[0] == "192.0.2.1"
            and client[2] == "192.0.2.2"
            and client[3] == ready["http_port"]
            and any(packet["tcp_flags"] & 0x12 == 2 for packet in forward)
            and any(packet["tcp_flags"] & 0x12 == 0x12 for packet in reverse)
            and sum(packet["payload_bytes"] for packet in forward) > 0
            and sum(packet["payload_bytes"] for packet in reverse) > 0
        )
        if not matched_tcp:
            failures.append(trial["case_id"] + ": actual TCP Ethernet handshake/duplex TLS bytes absent")
        else:
            syn = min(p["packet_index"] for p in forward if p["tcp_flags"] & 0x12 == 2)
            synack = min(p["packet_index"] for p in reverse if p["tcp_flags"] & 0x12 == 0x12)
            data = min(p["packet_index"] for p in forward + reverse if p["payload_bytes"] > 0)
            if not syn < synack < data:
                failures.append(
                    trial["case_id"] + ": observed TCP handshake/first-data receipt order differs"
                )
        tls = [
            row
            for row in rows
            if row.get("kind") == "tls.handshake"
            and row.get("peer_port") == client[1]
            and row.get("local_port") == client[3]
            and row.get("peer_ip") == client[0]
            and row.get("local_ip") == client[2]
        ]
        if measured.get("http_code") and (len(tls) != 1 or tls[0].get("tls_version") != "TLSv1.3"):
            failures.append(trial["case_id"] + ": actual TLS1.3 socket/PCAP tuple correspondence absent")
        links.append(
            {
                "case_id": trial["case_id"],
                "request_id": trial["request_id"],
                "native_four_tuple": list(client),
                "dns_packet_indices": [p["packet_index"] for p in dns],
                "tcp_packet_indices": [p["packet_index"] for p in forward + reverse],
                "matched_dns": matched_dns,
                "matched_tcp": matched_tcp,
                "basis": "actual DNS transaction/name/ports and curl/socket4tuple matched to independently decoded Ethernet/IP/TCP frames; no inference from clock proximity",
            }
        )
    return {
        "outcome": "passed" if not failures and links else "failed",
        "reference_failures": failures,
        "correlations": links,
        "oracle": "independent classicPCAP/Ethernet/IPv4/TCP/DNS parser and exact native socket/header/UUID correspondence; TLS plaintext is not inferred from encrypted PCAP",
    }


def capture_accounting(log: str, decoded_count: int) -> dict:
    """Require every received frame in this named veth capture to be retained."""
    if not isinstance(log, str) or type(decoded_count) is not int or decoded_count < 0:
        raise ValueError("bounded decoded capture count and native counter text required")
    counts = {}
    for field, suffix in (
        ("captured", "packets captured"),
        ("received", "packets received by filter"),
        ("dropped", "packets dropped by kernel"),
    ):
        matches = re.findall(r"(?m)^([0-9]{1,10}) " + suffix + r"$", log)
        counts[field] = int(matches[0]) if len(matches) == 1 else None
    complete = counts["dropped"] == 0 and counts["captured"] == decoded_count == counts["received"]
    return {
        "outcome": "passed" if complete else "failed",
        "native_counters": counts,
        "decoded_count": decoded_count,
        "predicate": "captured == received_by_filter == independently_decoded; kernel_dropped == 0",
        "scope": "this named Linux veth/AF_PACKET capture only; zero kernel drops alone does not establish completeness",
    }
