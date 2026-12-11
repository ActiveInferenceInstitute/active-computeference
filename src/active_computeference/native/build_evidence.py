"""Portable native build inputs/logs, selected explicitly from fixed receipts."""

from __future__ import annotations

import hashlib
from pathlib import Path

from .os_runtime.artifacts import publish_file


def publish_build_evidence(store, receipt):
    """Retain source archives, build logs, locks and produced executable bytes.

    This does not interpret arbitrary receipt strings as paths. Dependency files
    outside these explicit roles retain identities in the original manifest.
    """
    selected = {}
    for path, expected in receipt.get("source_archives", {}).items():
        selected[Path(path)] = ("native-build-source-archive", expected)
    for row in receipt.get("downloads", []):
        selected[Path(row["path"])] = ("native-build-source-archive", row["sha256"])
    for row in receipt.get("commands", []):
        if row.get("log"):
            selected[Path(row["log"])] = ("native-build-command-log", None)
    if receipt.get("manifest_path"):
        path = Path(receipt["manifest_path"])
        if path.exists():
            selected[path] = ("native-build-original-manifest", None)
    for key in ("packetdrill", "k6", "python", "dnsmasq", "oci"):
        if receipt.get("paths", {}).get(key):
            path = Path(receipt["paths"][key]).resolve()
            selected[path] = ("native-build-produced-" + key, receipt.get("outputs", {}).get(str(path)))
    if receipt.get("tools_directory"):
        for name in ("requirements.lock", "service-protobuf.lock"):
            path = Path(receipt["tools_directory"]) / name
            if path.exists():
                selected[path] = ("native-build-dependency-lock", receipt.get("outputs", {}).get(str(path)))
    references, errors = [], []
    for path, (role, expected) in sorted(selected.items()):
        try:
            if expected is not None and hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise ValueError("bytes differ from original build receipt")
            references.append(publish_file(store, path, role))
        except (OSError, ValueError) as error:
            errors.append({"path": str(path), "reason": str(error)})
    return {
        "schema_version": "active-computeference.native-build-custody.v1",
        "outcome": "passed" if not errors and references else "failed",
        "errors": errors,
        "scope": "explicit source archives, command logs, dependency locks, selected produced executables and original build manifest; other installed distribution files retain manifest identities",
        "evidence_references": {"schema_version": "1.0.0", "artifacts": references, "files": []},
    }
