"""Independent bounded classic-PCAP/Ethernet/IPv4/UDP/TCP observation reader."""

from __future__ import annotations

import hashlib
import ipaddress
import struct


def _dns(payload: bytes) -> dict:
    if len(payload) < 12:
        raise ValueError("truncated DNS wire observation")
    identity, flags, questions = struct.unpack("!3H", payload[:6])
    if questions != 1:
        raise ValueError("one observed DNS question required")
    labels, offset = [], 12
    while True:
        if offset >= len(payload):
            raise ValueError("DNS name is truncated")
        width = payload[offset]
        offset += 1
        if not width:
            break
        if width > 63 or offset + width > len(payload):
            raise ValueError("compressed/oversized observed DNS question unsupported")
        labels.append(payload[offset : offset + width].decode("ascii"))
        offset += width
    if offset + 4 > len(payload):
        raise ValueError("DNS question type/class absent")
    return {
        "transaction_id": identity,
        "response": bool(flags & 0x8000),
        "rcode": flags & 15,
        "hostname": ".".join(labels).lower(),
    }


def ethernet_observations(payload: bytes) -> dict:
    if not isinstance(payload, bytes) or not 24 <= len(payload) <= 4 * 1024 * 1024:
        raise ValueError("bounded complete PCAP bytes required")
    magic = {
        b"\xd4\xc3\xb2\xa1": ("<", 1000),
        b"\xa1\xb2\xc3\xd4": (">", 1000),
        b"\x4d\x3c\xb2\xa1": ("<", 1),
        b"\xa1\xb2\x3c\x4d": (">", 1),
    }
    if payload[:4] not in magic:
        raise ValueError("only classic microsecond/nanosecond PCAP is admitted")
    endian, scale = magic[payload[:4]]
    major, minor, zone, accuracy, snaplen, link_type = struct.unpack(endian + "HHIIII", payload[4:24])
    if (major, minor, link_type) != (2, 4, 1) or not 14 <= snaplen <= 65535:
        raise ValueError("PCAP version/snaplen/Ethernet link type differs")
    offset, frames = 24, []
    while offset < len(payload):
        if offset + 16 > len(payload) or len(frames) >= 4096:
            raise ValueError("PCAP record framing/count budget exceeded")
        seconds, fraction, captured, original = struct.unpack(endian + "4I", payload[offset : offset + 16])
        offset += 16
        if (
            captured != original
            or not 14 <= captured <= snaplen
            or offset + captured > len(payload)
            or fraction * scale >= 10**9
        ):
            raise ValueError("PCAP packet is truncated or has invalid width/time")
        frame = payload[offset : offset + captured]
        offset += captured
        item = {
            "packet_index": len(frames),
            "realtime_ns": str(seconds * 10**9 + fraction * scale),
            "timestamp_resolution_ns": scale,
            "source_mac": frame[6:12].hex(":"),
            "destination_mac": frame[:6].hex(":"),
            "ethertype": int.from_bytes(frame[12:14], "big"),
            "frame_bytes": original,
            "frame_sha256": hashlib.sha256(frame).hexdigest(),
        }
        if item["ethertype"] == 0x0800:
            ip = frame[14:]
            if len(ip) < 20 or ip[0] >> 4 != 4:
                raise ValueError("IPv4 header absent")
            width, total = (ip[0] & 15) * 4, int.from_bytes(ip[2:4], "big")
            if not 20 <= width <= total <= len(ip) or int.from_bytes(ip[6:8], "big") & 0x3FFF:
                raise ValueError("IPv4 length/fragment contract differs")
            item.update(
                source_ip=str(ipaddress.IPv4Address(ip[12:16])),
                destination_ip=str(ipaddress.IPv4Address(ip[16:20])),
                ip_protocol=ip[9],
            )
            transport = ip[width:total]
            if ip[9] in (6, 17):
                if len(transport) < (20 if ip[9] == 6 else 8):
                    raise ValueError("transport header absent")
                item.update(
                    source_port=int.from_bytes(transport[:2], "big"),
                    destination_port=int.from_bytes(transport[2:4], "big"),
                )
                if ip[9] == 6:
                    header = (transport[12] >> 4) * 4
                    if not 20 <= header <= len(transport):
                        raise ValueError("TCP data offset invalid")
                    data = transport[header:]
                    item.update(
                        tcp_flags=transport[13],
                        tcp_sequence=int.from_bytes(transport[4:8], "big"),
                        tcp_ack=int.from_bytes(transport[8:12], "big"),
                        payload_bytes=len(data),
                        tls_record_type=data[0]
                        if len(data) >= 5 and data[0] in (20, 21, 22, 23) and data[1] == 3
                        else None,
                    )
                else:
                    length = int.from_bytes(transport[4:6], "big")
                    if length != len(transport):
                        raise ValueError("UDP wire length differs")
                    item.update(payload_bytes=length - 8, dns=_dns(transport[8:]))
        frames.append(item)
    if not frames:
        raise ValueError("actual Ethernet packet observations absent")
    return {
        "pcap_sha256": hashlib.sha256(payload).hexdigest(),
        "link_type": "Ethernet",
        "clock_domain": "PCAP CLOCK_REALTIME",
        "timestamp_resolution_ns": scale,
        "packets": frames,
        "trace_complete": True,
    }
