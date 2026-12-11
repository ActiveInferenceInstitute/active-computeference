"""Strict bounded fixed-container framing and explicit immutable byte custody."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import stat
from pathlib import Path

SCHEMA = "active-computeference.fixed-container-output.v2"
PAYLOAD_BYTES = 16 * 1024 * 1024
CHUNK_BYTES = 256 * 1024
WIRE_BYTES = 24 * 1024 * 1024
STDERR_BYTES = 262144
RESERVED = {
    "action_receipt",
    "evidence_references",
    "native_measurement_complete",
    "container_output_manifest",
    "observations",
    "expected_primary_observations",
    "primary_trace_complete",
    "identity_error",
    "projection_error",
}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _pairs(pairs):
    value = {}
    for key, child in pairs:
        if key in value:
            raise ValueError("duplicate native JSON member")
        value[key] = child
    return value


def _load(body):
    def unsupported(_value):
        raise ValueError("nonfinite native JSON value")

    return json.loads(
        body.decode("utf-8", errors="strict"), object_pairs_hook=_pairs, parse_constant=unsupported
    )


def _hash(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def decode(wire, *, group, boot_id, helper_sha256):
    """Decode every complete native row; partial or contradictory frames fail."""
    if not isinstance(wire, bytes) or not 0 < len(wire) <= WIRE_BYTES or not wire.endswith(b"\n"):
        raise ValueError("complete bounded native container framing required")
    lines = wire.splitlines()
    if not 3 <= len(lines) <= 66 or any(not line or len(line) > 2 * CHUNK_BYTES for line in lines):
        raise ValueError("container frame count or line bound differs")
    manifest = _load(lines[0])
    fields = {
        "schema_version",
        "type",
        "group",
        "run_id",
        "boot_id",
        "helper_sha256",
        "payload_sha256",
        "payload_bytes",
        "payload_keys",
        "chunk_bytes",
        "chunks",
        "limits",
    }
    if (
        not isinstance(manifest, dict)
        or set(manifest) != fields
        or manifest["schema_version"] != SCHEMA
        or manifest["type"] != "manifest"
        or manifest["group"] != group
        or manifest["boot_id"] != boot_id
        or manifest["helper_sha256"] != helper_sha256
        or not _hash(helper_sha256)
        or not isinstance(manifest["run_id"], str)
        or not re.fullmatch(r"[0-9a-f]{32}", manifest["run_id"])
        or not _hash(manifest["payload_sha256"])
        or type(manifest["payload_bytes"]) is not int
        or not 0 < manifest["payload_bytes"] <= PAYLOAD_BYTES
        or type(manifest["chunk_bytes"]) is not int
        or manifest["chunk_bytes"] != CHUNK_BYTES
        or not isinstance(manifest["limits"], dict)
        or set(manifest["limits"]) != {"payload_bytes", "chunk_bytes", "wire_bytes"}
        or any(type(item) is not int for item in manifest["limits"].values())
        or manifest["limits"]
        != {"payload_bytes": PAYLOAD_BYTES, "chunk_bytes": CHUNK_BYTES, "wire_bytes": WIRE_BYTES}
        or not isinstance(manifest["chunks"], list)
        or len(manifest["chunks"]) != (manifest["payload_bytes"] + CHUNK_BYTES - 1) // CHUNK_BYTES
        or len(lines) != len(manifest["chunks"]) + 2
    ):
        raise ValueError("container manifest identity or prespecified bounds differ")
    blocks = []
    for index, (part, line) in enumerate(zip(manifest["chunks"], lines[1:-1], strict=True)):
        frame = _load(line)
        if (
            not isinstance(part, dict)
            or set(part) != {"index", "bytes", "sha256"}
            or type(part["index"]) is not int
            or part["index"] != index
            or type(part["bytes"]) is not int
            or not 0 < part["bytes"] <= CHUNK_BYTES
            or (index < len(manifest["chunks"]) - 1 and part["bytes"] != CHUNK_BYTES)
            or not _hash(part["sha256"])
            or not isinstance(frame, dict)
            or set(frame) != {"schema_version", "type", "run_id", "index", "bytes", "sha256", "data_base64"}
            or frame["schema_version"] != SCHEMA
            or frame["type"] != "chunk"
            or frame["run_id"] != manifest["run_id"]
            or any(type(frame[key]) is not int or frame[key] != part[key] for key in ("index", "bytes"))
            or frame["sha256"] != part["sha256"]
            or not isinstance(frame["data_base64"], str)
        ):
            raise ValueError("container chunk identity/order differs")
        block = base64.b64decode(frame["data_base64"], validate=True)
        if (
            len(block) != part["bytes"]
            or hashlib.sha256(block).hexdigest() != part["sha256"]
            or base64.b64encode(block).decode("ascii") != frame["data_base64"]
        ):
            raise ValueError("container chunk content differs")
        blocks.append(block)
    body = b"".join(blocks)
    terminal = _load(lines[-1])
    expected = {
        "schema_version": SCHEMA,
        "type": "complete",
        "run_id": manifest["run_id"],
        "manifest_sha256": hashlib.sha256(canonical(manifest)).hexdigest(),
        "payload_sha256": manifest["payload_sha256"],
        "payload_bytes": len(body),
        "chunks": len(blocks),
    }
    if (
        terminal != expected
        or type(terminal.get("chunks")) is not int
        or type(terminal.get("payload_bytes")) is not int
        or len(body) != manifest["payload_bytes"]
        or hashlib.sha256(body).hexdigest() != manifest["payload_sha256"]
    ):
        raise ValueError("container terminal/hash/length closure differs")
    result = _load(body)
    if (
        not isinstance(result, dict)
        or bool(RESERVED.intersection(result))
        or canonical(result) != body
        or sorted(result) != manifest["payload_keys"]
        or result.get("group") != group
        or result.get("id") != manifest["run_id"]
        or result.get("boot_id") != boot_id
        or result.get("helper_sha256") != helper_sha256
    ):
        raise ValueError("complete native container result identity differs")
    return result, manifest


def retain_file(path: Path, publish, *, role, maximum, references=None):
    """Retain actual bytes in bounded explicit CAS chunks, never delete originals."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or before.st_size > maximum:
            raise ValueError("native byte custody exceeds declared bound; original retained")
        digest, count, parts = hashlib.sha256(), 0, []
        while block := os.read(descriptor, CHUNK_BYTES):
            if count + len(block) > maximum:
                raise ValueError("native byte custody changed/exceeded bound; original retained")
            key = publish(
                {
                    "schema_version": "1.0.0",
                    "kind": "NativeCommandByteChunk",
                    "role": role,
                    "offset_bytes": count,
                    "bytes": len(block),
                    "sha256": hashlib.sha256(block).hexdigest(),
                    "encoding": "base64",
                    "data_base64": base64.b64encode(block).decode("ascii"),
                }
            )
            reference = {"sha256": key, "role": role + " exact byte chunk at offset " + str(count)}
            parts.append(reference)
            if references is not None:
                references.append(reference)
            count += len(block)
            digest.update(block)
        fields = ("st_dev", "st_ino", "st_mode", "st_uid", "st_gid", "st_size", "st_mtime_ns", "st_ctime_ns")
        after, current = os.fstat(descriptor), path.lstat()
        if count != before.st_size or any(
            getattr(before, key) != getattr(after, key) or getattr(after, key) != getattr(current, key)
            for key in fields
        ):
            raise ValueError(
                "native byte custody changed during retention; originals and partial CAS retained"
            )
        return {"bytes": count, "sha256": digest.hexdigest(), "chunks": parts, "original_file": str(path)}
    finally:
        os.close(descriptor)
