"""Pure TLS evidence codecs and independent bounded socket correlation.

These predicates consume retained observations. They perform no native TLS,
network operation, credential verification, or workload execution themselves.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re

_SOCKET_TIMEOUT_NS = 4_000_000_000
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")


def context_record(context, *, role, factory, certificate_sha256, trust_anchor_sha256, runtime):
    """Describe actual configured context attributes without changing any flags."""
    value = {
        "role": role,
        "factory": factory,
        "protocol": int(context.protocol),
        "minimum_version": int(context.minimum_version),
        "maximum_version": int(context.maximum_version),
        "verify_mode": int(context.verify_mode),
        "verify_flags": int(context.verify_flags),
        "check_hostname": context.check_hostname,
        "certificate_sha256": certificate_sha256,
        "trust_anchor_sha256": trust_anchor_sha256,
        "openssl_runtime": runtime,
    }
    value["sha256"] = _digest(value)
    return value


def error_record(error):
    """Keep native TLS verification distinct from transport and local errors."""
    return {
        "type": type(error).__name__,
        "reason": getattr(error, "reason", None),
        "library": getattr(error, "library", None),
        "errno": getattr(error, "errno", None),
        "verify_code": getattr(error, "verify_code", None),
        "verify_message": getattr(error, "verify_message", None),
        "message": str(error),
    }


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _hash(value):
    return isinstance(value, str) and _SHA256.fullmatch(value) is not None


def _context(value, role, factory, certificate, anchor, hostname):
    if not isinstance(value, dict):
        return False
    payload = {key: item for key, item in value.items() if key != "sha256"}
    return (
        value.get("sha256") == _digest(payload)
        and value.get("role") == role
        and value.get("factory") == factory
        and all(
            type(value.get(key)) is int
            for key in ("protocol", "minimum_version", "maximum_version", "verify_mode")
        )
        and value.get("protocol") == (16 if role == "live-client" else 17)
        and value.get("minimum_version") == value.get("maximum_version") == 772
        and value.get("verify_mode") == 2
        and type(value.get("verify_flags")) is int
        # Prospective target-policy candidates, not observations. Admission
        # requires a separate actual VM factory/runtime configuration probe.
        # This predicate never changes the native context's verification flags.
        and value["verify_flags"] == (557088 if role == "live-client" else 32768)
        and value.get("check_hostname") is hostname
        and "certificate_sha256" in value
        and value["certificate_sha256"] == certificate
        and value.get("trust_anchor_sha256") == anchor
        and _hash(anchor)
        and (certificate is None or _hash(certificate))
        and isinstance(value.get("openssl_runtime"), str)
        and bool(value["openssl_runtime"])
    )


def _bytes(value):
    if not isinstance(value, str):
        raise ValueError("explicit base64 text required")
    decoded = base64.b64decode(value, validate=True)
    if base64.b64encode(decoded).decode() != value:
        raise ValueError("canonical strict base64 required")
    return decoded


def _authenticated_records(value):
    """Check complete TLS1.3 application ciphertext framing, not cryptography."""
    offset = 0
    if not value:
        return False
    while offset < len(value):
        if len(value) - offset < 5 or value[offset : offset + 3] != b"\x17\x03\x03":
            return False
        length = int.from_bytes(value[offset + 3 : offset + 5], "big")
        if not 17 <= length <= 16640 or offset + 5 + length > len(value):
            return False
        offset += 5 + length
    return offset == len(value)


def replay_evidence(value):
    """Require positive plaintext, exact retained record and terminal TLS failure."""
    try:
        # This is the independently declared application payload, not a hash
        # trusted merely because both producer fields happen to agree.
        expected = b"computeference-controlled-record"
        expected_hash = hashlib.sha256(expected).hexdigest()
        first = _bytes(value["first_plaintext_b64"])
        first_record = _bytes(value["first_ciphertext_b64"])
        record = _bytes(value["replayed_ciphertext_b64"])
        error = value["replay_error"]
        handshake = value["handshake"]
        passed = (
            handshake["outcome"] == "accepted"
            and handshake["version"] == "TLSv1.3"
            and handshake["error"] is None
            and type(value["written"]) is int
            and value["written"] == len(expected)
            and first == expected
            and value["reference_plaintext_sha256"] == expected_hash
            and value["first_plaintext_sha256"] == hashlib.sha256(first).hexdigest() == expected_hash
            and first_record == record
            and _authenticated_records(record)
            and value["first_ciphertext_sha256"]
            == value["replayed_ciphertext_sha256"]
            == hashlib.sha256(record).hexdigest()
            and type(value["first_input_written"]) is type(value["replay_input_written"]) is int
            and value["first_input_written"] == value["replay_input_written"] == len(record)
            and value["replay_read_outcome"] == "terminal-error"
            and value["second_plaintext_b64"] is None
            and isinstance(error, dict)
            and error.get("type") == "SSLError"
            and type(error.get("errno")) is int
            and error["errno"] == 1
            and error.get("library") == "SSL"
            and error.get("reason")
            in {"DECRYPTION_FAILED_OR_BAD_RECORD_MAC", "BAD_RECORD_MAC", "RECORD_LAYER_FAILURE"}
            and isinstance(error.get("message"), str)
            and bool(error["message"])
        )
        return {"passed": bool(passed), "ciphertext_bytes": len(record), "terminal_error": error}
    except (KeyError, TypeError, ValueError, AttributeError, binascii.Error):
        return {"passed": False, "ciphertext_bytes": None, "terminal_error": None}


def _endpoint(value):
    return (
        isinstance(value, list)
        and len(value) == 2
        and value[0] == "127.0.0.1"
        and type(value[1]) is int
        and 1 <= value[1] <= 65535
    )


def _time(value):
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal() or len(value) > 20:
        raise ValueError("bounded exact monotonic nanoseconds required")
    result = int(value)
    if result > 2**64 - 1:
        raise ValueError("monotonic nanoseconds exceed the declared uint64 domain")
    return result


def _correlated(attempt, event, ready):
    begin, end = _time(attempt["begin_ns"]), _time(attempt["end_ns"])
    start, finish = _time(event["begin_ns"]), _time(event["end_ns"])
    return (
        attempt.get("service_run_id") == ready["run_id"] == event.get("service_run_id")
        and type(event.get("pid")) is int
        and event["pid"] == ready["pid"]
        and event.get("clock") == attempt.get("clock") == "CLOCK_MONOTONIC/ns"
        and _endpoint(attempt.get("local_endpoint"))
        and _endpoint(attempt.get("peer_endpoint"))
        and _endpoint(event.get("local_endpoint"))
        and _endpoint(event.get("peer_endpoint"))
        and attempt["local_endpoint"] == event.get("peer_endpoint")
        and attempt["peer_endpoint"] == event.get("local_endpoint")
        and attempt["peer_endpoint"] == ["127.0.0.1", ready["https_port"]]
        and 0 <= begin <= start <= end
        and start <= finish <= end + _SOCKET_TIMEOUT_NS
        and finish - start <= _SOCKET_TIMEOUT_NS
        and event.get("cleanup_confirmed") is True
        and attempt.get("cleanup_confirmed") is True
    )


def negative_client_evidence(raw):
    """Require two independently logged server verification refusals.

    A reset/EOF/client alert alone is insufficient. A unique server connection
    must match the owned client's endpoints, monotonic interval, configured
    credential and test-CA identities. Unmatched transport failures fail closed.
    """
    try:
        negatives = raw["live_negative_client_credentials"]
        attempts = raw["live_request_attempts"]
        service = raw["service"]
        ready, events = service["ready"], service["events"]
        certificates = raw["pki"]["public_certificates"]
        ca, server, rogue = (certificates[name]["sha256"] for name in ("ca.crt", "server.crt", "rogue.crt"))
        if (
            type(ready.get("pid")) is not int
            or not 0 < ready["pid"] <= 2**31 - 1
            or type(ready.get("https_port")) is not int
            or not 1 <= ready["https_port"] <= 65535
            or len(negatives) != 2
            or {row["credential"] for row in negatives} != {"anonymous", "wrong-ca"}
            or service.get("cleanup_confirmed") is not True
            or type(service.get("returncode")) is not int
            or service["returncode"] != 0
            or not _context(
                ready["tls_context"], "live-server", "SSLContext(PROTOCOL_TLS_SERVER)", server, ca, False
            )
            or any(type(event["sequence"]) is not int for event in events)
            or [event["sequence"] for event in events] != list(range(len(events)))
        ):
            return {"passed": False, "matches": []}
        matches = []
        for row in negatives:
            credential = row["credential"]
            found = [attempt for attempt in attempts if attempt.get("attempt_id") == row["attempt_id"]]
            if len(found) != 1:
                return {"passed": False, "matches": matches}
            attempt = found[0]
            error = attempt.get("error") or {}
            client_certificate = None if credential == "anonymous" else rogue
            if (
                row["response"] is not None
                or row.get("completed") is not True
                or attempt.get("outcome") != "error"
                or attempt["response"] is not None
                or not error
                or not (
                    error.get("type") == "SSLError"
                    and type(error.get("errno")) is int
                    and error["errno"] == 1
                    and error.get("library") == "SSL"
                    and error.get("reason")
                    in (
                        {"TLSV13_ALERT_CERTIFICATE_REQUIRED"}
                        if credential == "anonymous"
                        else {"TLSV1_ALERT_UNKNOWN_CA"}
                    )
                    or error.get("type") == "ConnectionResetError"
                    and type(error.get("errno")) is int
                    and error["errno"] == 104
                    or error.get("type") == "BrokenPipeError"
                    and type(error.get("errno")) is int
                    and error["errno"] == 32
                    or error.get("type") == "RemoteDisconnected"
                )
                or not _context(
                    attempt["tls_context"],
                    "live-client",
                    "create_default_context",
                    client_certificate,
                    ca,
                    True,
                )
                or "credential" not in attempt
                or attempt["credential"] != (None if credential == "anonymous" else "rogue")
            ):
                return {"passed": False, "matches": matches}
            candidates = []
            for event in events:
                if event.get("kind") != "tls.handshake.rejected" or not _correlated(attempt, event, ready):
                    continue
                native = event.get("error") or {}
                expected = (
                    native.get("type") == "SSLError"
                    and native.get("reason") == "PEER_DID_NOT_RETURN_A_CERTIFICATE"
                    and "verify_code" in native
                    and native["verify_code"] is None
                    if credential == "anonymous"
                    else native.get("type") == "SSLCertVerificationError"
                    and native.get("reason") == "CERTIFICATE_VERIFY_FAILED"
                    and type(native.get("verify_code")) is int
                    and native["verify_code"] in {18, 19, 20, 21}
                )
                starts = [
                    item
                    for item in events
                    if item.get("kind") == "tls.handshake.begin"
                    and item.get("connection_id") == event.get("connection_id")
                ]
                terminals = [
                    item
                    for item in events
                    if item.get("connection_id") == event.get("connection_id")
                    and item.get("kind") != "tls.handshake.begin"
                ]
                paired = (
                    len(terminals) == 1
                    and terminals[0] is event
                    and len(starts) == 1
                    and type(starts[0].get("pid")) is int
                    and _endpoint(starts[0].get("local_endpoint"))
                    and _endpoint(starts[0].get("peer_endpoint"))
                    and starts[0]["sequence"] < event["sequence"]
                    and all(
                        starts[0].get(key) == event.get(key)
                        for key in (
                            "service_run_id",
                            "pid",
                            "clock",
                            "begin_ns",
                            "peer_endpoint",
                            "local_endpoint",
                            "tls_context_sha256",
                        )
                    )
                )
                if (
                    expected
                    and paired
                    and type(native.get("errno")) is int
                    and native["errno"] == 1
                    and native.get("library") == "SSL"
                    and event.get("tls_context_sha256") == ready["tls_context"]["sha256"]
                ):
                    candidates.append(event)
            if len(candidates) != 1 or candidates[0]["connection_id"] in {
                match["connection_id"] for match in matches
            }:
                return {"passed": False, "matches": matches}
            matches.append(
                {
                    "attempt_id": row["attempt_id"],
                    "credential": credential,
                    "connection_id": candidates[0]["connection_id"],
                    "server_sequence": candidates[0]["sequence"],
                    "native_error": candidates[0]["error"],
                }
            )
        return {"passed": True, "matches": matches}
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return {"passed": False, "matches": []}
