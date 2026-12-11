"""Bounded portable custody of the actual hardware composition scratch tree.

Origin paths describe the captured files; they are never portable FileReferences.
The original native result and its predicates remain separate from byte custody.
"""

from __future__ import annotations

import base64
import hashlib
import os
import stat
from pathlib import Path

from active_computeference.native.os_runtime.artifacts import CHUNK_BYTES
from active_computeference.store import digest

SCHEMA = "active-computeference.hardware-composition-file-custody.v1"
ROLE = "native-hardware-raw-file"
LIMITS = {
    # The Linux handoff fixture retains its bounded Python runtime tree too.
    # Manifest + chunk + index/custody nodes stay below the4096 CAS closure cap.
    "maximum_files": 1500,
    "maximum_tree_entries": 4096,
    "maximum_single_file_bytes": 256 * 1024 * 1024,
    "maximum_total_file_bytes": 512 * 1024 * 1024,
    "maximum_chunks": 1600,
    "chunk_bytes": CHUNK_BYTES,
}


def _unalias(path: Path) -> Path:
    path = path.absolute()
    if ".." in path.parts or any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError("hardware composition custody refuses symlink or traversal paths")
    return path


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _file(path: Path) -> tuple[dict, tuple]:
    """Hash a stable regular file, with an independent identity before/after."""
    path = _unalias(path)
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > LIMITS["maximum_single_file_bytes"]:
            raise ValueError("hardware composition file exceeds its bounded regular-file contract")
        whole, size = hashlib.sha256(), 0
        while block := stream.read(min(1024 * 1024, LIMITS["maximum_single_file_bytes"] - size + 1)):
            size += len(block)
            if size > LIMITS["maximum_single_file_bytes"]:
                raise ValueError("hardware composition file grew beyond its byte budget")
            whole.update(block)
        after = os.fstat(stream.fileno())
    current = _unalias(path).stat()
    if size != info.st_size or _identity(info) != _identity(after) or _identity(info) != _identity(current):
        raise ValueError("hardware composition file changed during custody")
    return {"path": str(path), "sha256": whole.hexdigest(), "bytes": size, "role": ROLE}, _identity(info)


def _inventory(directory: Path):
    directory = _unalias(directory)
    if not directory.is_dir():
        raise ValueError("original hardware composition scratch directory is missing")
    files, identities, nodes = [], {}, {".": _identity(directory.stat())}
    total = 0
    pending, paths = [directory], []
    while pending:
        with os.scandir(_unalias(pending.pop())) as children:
            for child in children:
                if len(paths) + 1 >= LIMITS["maximum_tree_entries"]:
                    raise ValueError("hardware composition scratch tree exceeds its entry budget")
                path = _unalias(Path(child.path))
                paths.append(path)
                if path.is_dir():
                    pending.append(path)
    for path in sorted(paths):
        info = path.stat()
        relative = str(path.relative_to(directory))
        nodes[relative] = _identity(info)
        if stat.S_ISDIR(info.st_mode):
            continue
        if len(files) >= LIMITS["maximum_files"]:
            raise ValueError("hardware composition scratch tree exceeds its file budget")
        entry, identity = _file(path)
        total += entry["bytes"]
        if total > LIMITS["maximum_total_file_bytes"]:
            raise ValueError("hardware composition scratch files exceed their total byte budget")
        files.append(entry)
        identities[entry["path"]] = identity
    return files, identities, nodes


def _publish_file(store, entry, identity, chunk_budget):
    """Use the native-file schema, with a bounded read and explicit partial prefix."""
    path = Path(entry["path"])
    chunks, whole, length, error = [], hashlib.sha256(), 0, None
    try:
        path = _unalias(path)
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            if _identity(os.fstat(stream.fileno())) != identity:
                raise ValueError("hardware composition file changed before publication")
            while length < entry["bytes"]:
                if len(chunks) >= chunk_budget:
                    raise ValueError("hardware composition file custody exceeds its chunk budget")
                body = stream.read(min(CHUNK_BYTES, entry["bytes"] - length))
                if not body:
                    raise ValueError("hardware composition file truncated during publication")
                whole.update(body)
                length += len(body)
                key = store.publish(
                    {
                        "schema_version": "active-computeference.native-file-chunk.v1",
                        "path": path.name + ".part" + str(len(chunks)),
                        "bytes": len(body),
                        "sha256": hashlib.sha256(body).hexdigest(),
                        "encoding": "base64",
                        "payload": base64.b64encode(body).decode(),
                    }
                )
                chunks.append({"sha256": key, "role": ROLE + "-chunk"})
            if stream.read(1):
                raise ValueError("hardware composition file grew during publication; bounded prefix retained")
            if (
                _identity(os.fstat(stream.fileno())) != identity
                or _identity(_unalias(path).stat()) != identity
            ):
                raise ValueError("hardware composition file changed during publication")
        if whole.hexdigest() != entry["sha256"]:
            raise ValueError("hardware composition bytes changed after original inventory")
    except (OSError, ValueError) as caught:
        error = type(caught).__name__ + ": " + str(caught)
    manifest = {
        "schema_version": "active-computeference.native-file.v1",
        "origin_path": str(path),
        "file_sha256": whole.hexdigest(),
        "file_bytes": length,
        "ordered_chunks": [entry["sha256"] for entry in chunks],
        "capture_complete": error is None,
        "capture_error": error,
        "evidence_references": {"schema_version": "1.0.0", "artifacts": chunks, "files": []},
    }
    return store.publish(manifest), error


def retain_composition_files(store, directory: Path) -> dict:
    """Retain exact selected bytes; preserve partial CAS on every observed failure."""
    entries, retained, errors, chunk_count = [], [], [], 0
    try:
        entries, identities, nodes = _inventory(directory)
        for entry in entries:
            key, error = _publish_file(
                store, entry, identities[entry["path"]], LIMITS["maximum_chunks"] - chunk_count
            )
            # Keep the actual manifest/chunks reachable even when their bytes do
            # not match the pre-publication identity or a later file disappears.
            retained.append({**entry, "file_artifact": key})
            manifest = store.artifact(key)
            chunk_count += len(manifest["ordered_chunks"])
            if error is not None:
                raise ValueError(error)
            if chunk_count > LIMITS["maximum_chunks"]:
                raise ValueError("hardware composition file custody exceeds its chunk budget")
            if manifest["file_sha256"] != entry["sha256"] or manifest["file_bytes"] != entry["bytes"]:
                raise ValueError("published hardware composition bytes differ from original file identity")
        final_entries, final_identities, final_nodes = _inventory(directory)
        if (entries, identities, nodes) != (final_entries, final_identities, final_nodes):
            raise ValueError("hardware composition scratch inventory changed during publication")
    except (OSError, ValueError, KeyError, TypeError) as error:
        errors.append(type(error).__name__ + ": " + str(error))
    index = store.publish(entries)  # An opaque descriptive index, never path-following references.
    result = {
        "schema_version": SCHEMA,
        "outcome": "failed" if errors else "passed",
        "origin_directory": str(directory.absolute()),
        "limits": dict(LIMITS),
        "file_index_artifact": index,
        "selected_file_count": len(entries),
        "selected_file_bytes": sum(entry["bytes"] for entry in entries),
        "retained_file_count": len(retained),
        "retained_chunk_count": chunk_count,
        "retained_files": retained,
        "errors": errors,
        "evidence_references": {
            "schema_version": "1.0.0",
            "artifacts": [{"sha256": index, "role": "native-hardware-file-closure"}]
            + [{"sha256": entry["file_artifact"], "role": ROLE} for entry in retained],
            "files": [],
        },
        "scope": "actual selected file bytes only; no native predicate or scientific qualification established",
        "custody_point": "after native collection; before final composition-result.json receipt is written",
    }
    store.publish(result)
    if not errors:
        verified = verify_composition_files(store, result)
        if verified["outcome"] != "passed":
            result["outcome"] = "failed"
            result["errors"] = verified["errors"]
            store.publish(result)
    return result


def verify_composition_files(store, custody) -> dict:
    """Independently discharge whole-file ordered chunk contracts using CAS only."""
    artifacts, errors, byte_count, chunk_count, count = set(), [], 0, 0, 0
    try:
        if (
            not isinstance(custody, dict)
            or custody.get("schema_version") != SCHEMA
            or custody.get("outcome") != "passed"
            or custody.get("errors") != []
            or custody.get("limits") != LIMITS
            or custody.get("evidence_references", {}).get("files") != []
            or any(
                type(custody.get(field)) is not int
                for field in (
                    "selected_file_count",
                    "selected_file_bytes",
                    "retained_file_count",
                    "retained_chunk_count",
                )
            )
        ):
            raise ValueError("complete versioned portable hardware file custody required")
        key = digest(custody)
        if store.artifact(key) != custody:
            raise ValueError("portable hardware file custody differs from retained CAS")
        artifacts.add(key)
        index_key = custody["file_index_artifact"]
        index = store.artifact(index_key)
        artifacts.add(index_key)
        files = custody["retained_files"]
        if (
            not isinstance(index, list)
            or not isinstance(files, list)
            or len(index) != len(files)
            or len(files) > LIMITS["maximum_files"]
            or custody["selected_file_count"] != len(files)
            or custody["retained_file_count"] != len(files)
            or len({item["path"] for item in index}) != len(index)
            or index
            != [{key: value for key, value in item.items() if key != "file_artifact"} for item in files]
        ):
            raise ValueError("portable hardware file index is missing, duplicated or incomplete")
        references = [{"sha256": index_key, "role": "native-hardware-file-closure"}]
        for item in files:
            if (
                set(item) != {"path", "sha256", "bytes", "role", "file_artifact"}
                or item["role"] != ROLE
                or type(item["bytes"]) is not int
                or not 0 <= item["bytes"] <= LIMITS["maximum_single_file_bytes"]
                or not isinstance(item["path"], str)
                or not Path(item["path"]).is_absolute()
            ):
                raise ValueError("portable hardware file index has invalid types, role or bounds")
            key = item["file_artifact"]
            manifest = store.artifact(key)
            artifacts.add(key)
            references.append({"sha256": key, "role": ROLE})
            ordered = manifest["ordered_chunks"]
            if (
                manifest.get("schema_version") != "active-computeference.native-file.v1"
                or manifest.get("capture_complete") is not True
                or manifest.get("capture_error") is not None
                or manifest.get("origin_path") != item["path"]
                or manifest.get("file_sha256") != item["sha256"]
                or manifest.get("file_bytes") != item["bytes"]
                or type(manifest.get("file_bytes")) is not int
                or not isinstance(ordered, list)
                or len(ordered) != (item["bytes"] + CHUNK_BYTES - 1) // CHUNK_BYTES
                or manifest.get("evidence_references")
                != {
                    "schema_version": "1.0.0",
                    "artifacts": [{"sha256": part, "role": ROLE + "-chunk"} for part in ordered],
                    "files": [],
                }
            ):
                raise ValueError("portable hardware ordered file manifest differs from original index")
            whole, size = hashlib.sha256(), 0
            for ordinal, chunk_key in enumerate(ordered):
                chunk_count += 1
                if chunk_count > LIMITS["maximum_chunks"]:
                    raise ValueError("portable hardware chunk count exceeds its budget")
                chunk = store.artifact(chunk_key)
                artifacts.add(chunk_key)
                if (
                    not isinstance(chunk.get("payload"), str)
                    or len(chunk["payload"]) > ((CHUNK_BYTES + 2) // 3) * 4
                ):
                    raise ValueError("portable hardware chunk payload exceeds its byte budget")
                body = base64.b64decode(chunk["payload"], validate=True)
                expected_bytes = min(CHUNK_BYTES, item["bytes"] - size)
                if (
                    chunk.get("schema_version") != "active-computeference.native-file-chunk.v1"
                    or chunk.get("encoding") != "base64"
                    or chunk.get("path") != Path(item["path"]).name + ".part" + str(ordinal)
                    or type(chunk.get("bytes")) is not int
                    or chunk["bytes"] != len(body)
                    or len(body) != expected_bytes
                    or chunk.get("sha256") != hashlib.sha256(body).hexdigest()
                ):
                    raise ValueError("portable hardware chunk is missing, reordered, truncated or corrupt")
                whole.update(body)
                size += len(body)
            if size != item["bytes"] or whole.hexdigest() != item["sha256"]:
                raise ValueError("portable hardware reconstructed whole-file identity differs")
            byte_count += size
            count += 1
            if byte_count > LIMITS["maximum_total_file_bytes"]:
                raise ValueError("portable hardware file bytes exceed their total budget")
        if (
            custody["evidence_references"]
            != {"schema_version": "1.0.0", "artifacts": references, "files": []}
            or custody["selected_file_bytes"] != byte_count
            or custody["retained_chunk_count"] != chunk_count
        ):
            raise ValueError("portable hardware byte/chunk/reference inventory differs")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        errors.append(type(error).__name__ + ": " + str(error))
    return {
        "outcome": "failed" if errors else "passed",
        "errors": errors,
        "files_verified": count,
        "file_bytes_verified": byte_count,
        "chunks_verified": chunk_count,
        "artifacts": sorted(artifacts),
        "scope": "portable byte custody only; no native or scientific qualification",
    }
