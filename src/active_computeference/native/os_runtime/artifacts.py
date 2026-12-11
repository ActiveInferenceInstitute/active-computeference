"""Explicit portable byte closure for admitted native sources and recordings."""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path

from active_computeference.store import Store

CHUNK_BYTES = 16 * 1024 * 1024


def publish_file(store: Store, path: Path, role: str) -> dict:
    """Retain exact file bytes in bounded independently hashed CAS chunks."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 256 * 1024 * 1024:
        raise ValueError("native companion must be a bounded regular file")
    chunks, whole, length = [], hashlib.sha256(), 0
    with path.open("rb") as stream:
        while body := stream.read(CHUNK_BYTES):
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
            chunks.append({"sha256": key, "role": role + "-chunk"})
    manifest = {
        "schema_version": "active-computeference.native-file.v1",
        "origin_path": str(path),
        "file_sha256": whole.hexdigest(),
        "file_bytes": length,
        "ordered_chunks": [entry["sha256"] for entry in chunks],
        "evidence_references": {"schema_version": "1.0.0", "artifacts": chunks, "files": []},
    }
    return {"sha256": store.publish(manifest), "role": role}


def portable_companions(store: Store, directory: Path, raw: dict) -> dict:
    """Select predefined generated files; do not scan unrelated guest state."""
    paths = set()
    for parent in (directory, directory / "abi", directory / "csmith", directory / "alive2"):
        if parent.is_dir():
            for pattern in ("*.c", "*.h", "*.java", "*.class", "*.opt", "*.wat", "*.jfr"):
                paths.update(parent.glob(pattern))
    paths.update(directory.rglob("source.tar.gz"))
    if raw.get("profile_id") == "S01":
        from .population import CONTEXTS

        for context in CONTEXTS["S01"]:
            paths.update(
                path
                for path in (directory / "abi" / context, directory / "abi" / (context + ".o"))
                if path.is_file()
            )
    fixture = raw.get("fixture", {})
    for key in ("kernel", "initramfs", "binary"):
        if fixture.get(key):
            paths.add(Path(fixture[key]))
    ltp = raw.get("additional", {}).get("ltp", {}).get("installation", {})
    if ltp.get("archive", {}).get("path"):
        paths.add(Path(ltp["archive"]["path"]))
    paths.update(Path(path) for path in ltp.get("native_binaries", {}))
    paths.update(Path(command["log"]) for command in ltp.get("commands", []) if command.get("log"))
    if any(case.get("root_reference") for case in raw.get("additional", {}).get("ltp", {}).get("cases", [])):
        from active_computeference.paths import project_root

        from .root_reference import DEPLOYMENTS

        paths.update(project_root() / source for source in DEPLOYMENTS)
        paths.update(
            project_root() / name
            for name in ("provenance/ltp-root-reference-build.json", "provenance/LICENSE.ltp")
        )
    result = list(raw.get("evidence_references", {}).get("artifacts", []))
    for path in sorted(paths):
        result.append(publish_file(store, path, "native-source-recording-or-build-companion"))
    return {"schema_version": "1.0.0", "artifacts": result, "files": []}
