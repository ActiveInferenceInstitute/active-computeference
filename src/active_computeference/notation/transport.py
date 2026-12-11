"""Reparse source snapshots before admitting caller-supplied compiled models."""

from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path

from .loader import MAX_GNN_BYTES, MAX_SIDECAR_BYTES, NotationError, load_model
from .parser_release import parser_release

MAX_COMPILED_BYTES = 4_000_000
_SNAPSHOT_KEYS = {"schema_version", "file_name", "sidecar_file_name", "gnn_text", "sidecar_text"}
_DERIVED_PROVENANCE = {"provenance", "original_provenance", "source_revalidation", "guest_revalidation"}


def _canonical(value) -> bytes:
    try:
        encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    except (ValueError, TypeError, RecursionError) as error:
        raise NotationError("Compiled GNN admission requires finite bounded JSON") from error
    if len(encoded) > MAX_COMPILED_BYTES:
        raise NotationError("Compiled GNN snapshot exceeds the bounded transport size")
    return encoded


def _filename(value) -> str:
    if (
        not isinstance(value, str)
        or not value
        or value in (".", "..")
        or len(value.encode()) > 255
        or any(char in value for char in ("/", "\\", "\x00"))
    ):
        raise NotationError("Source snapshot filenames must be safe single basenames")
    return value


def revalidate_compiled(compiled: dict) -> dict:
    """Rebuild every numeric/structural output; never trust a compiled-dict claim.

    The raw UTF-8 strings preserve exact source bytes. File paths in the original
    provenance remain descriptive metadata and are never opened by the guest.
    The function performs parsing/validation only, with no inference or evaluation.
    """
    if not isinstance(compiled, dict):
        raise NotationError("Compiled model must be a JSON object with a raw GNN snapshot")
    _canonical(compiled)
    snapshot = compiled.get("source_snapshot")
    if (
        not isinstance(snapshot, dict)
        or set(snapshot) != _SNAPSHOT_KEYS
        or snapshot["schema_version"] != "1.0"
    ):
        raise NotationError("Compiled model requires the exact raw GNN and sidecar snapshot schema")
    filename = _filename(snapshot["file_name"])
    sidecar_name = _filename(snapshot["sidecar_file_name"])
    if filename == sidecar_name:
        raise NotationError("GNN and sidecar snapshot filenames must be distinct")
    for name, limit in (("gnn_text", MAX_GNN_BYTES), ("sidecar_text", MAX_SIDECAR_BYTES)):
        text = snapshot[name]
        if not isinstance(text, str) or len(text.encode()) > limit:
            raise NotationError("Raw GNN/sidecar snapshot exceeds its UTF-8 source limit")
    original = compiled.get("original_provenance", compiled.get("provenance"))
    if not isinstance(original, dict) or "upstream_commit" not in original:
        raise NotationError("Original GNN provenance must retain its exact parser/source fields")
    try:
        release = parser_release(original.get("upstream_commit"))
    except ValueError as error:
        raise NotationError(f"Original parser/source provenance cannot be revalidated: {error}") from error
    with tempfile.TemporaryDirectory(prefix="computeference-gnn-admission-") as temporary:
        root = Path(temporary)
        source, sidecar = root / filename, root / sidecar_name
        source.write_bytes(snapshot["gnn_text"].encode())
        sidecar.write_bytes(snapshot["sidecar_text"].encode())
        rebuilt = load_model(source, sidecar_path=sidecar, _parser_release=release)
    supplied_outputs = {key: value for key, value in compiled.items() if key not in _DERIVED_PROVENANCE}
    rebuilt_outputs = {key: value for key, value in rebuilt.items() if key != "provenance"}
    if _canonical(supplied_outputs) != _canonical(rebuilt_outputs):
        raise NotationError("Supplied compiler outputs differ from the reparsed native GNN source")
    if set(original) != set(rebuilt["provenance"]):
        raise NotationError("Original GNN provenance must retain its exact parser/source fields")
    for key, name in (("gnn_path", filename), ("sidecar_path", sidecar_name)):
        path = original[key]
        if not isinstance(path, str) or len(path.encode()) > 4096 or Path(path).name != name:
            raise NotationError("Original source provenance filenames disagree with the raw snapshot")
    factual = {
        key: value for key, value in rebuilt["provenance"].items() if key not in ("gnn_path", "sidecar_path")
    }
    if _canonical({key: value for key, value in original.items() if key in factual}) != _canonical(factual):
        raise NotationError("Original parser/source provenance differs from guest revalidation")
    proof = {
        "status": "verified",
        "gnn_sha256": factual["gnn_sha256"],
        "sidecar_sha256": factual["sidecar_sha256"],
        "semantic_sha256": rebuilt["semantic_sha256"],
        "compiler_output_sha256": hashlib.sha256(_canonical(rebuilt_outputs)).hexdigest(),
        "file_name": filename,
        "sidecar_file_name": sidecar_name,
    }
    provenance = {
        **factual,
        "source_origin": "reparsed_raw_GNN_snapshot",
        "original_provenance": original,
        "source_revalidation": proof,
    }
    guest_provenance = {**provenance, "guest_revalidation": proof}
    if _canonical(compiled.get("provenance")) not in (
        _canonical(original),
        _canonical(provenance),
        _canonical(guest_provenance),
    ):
        raise NotationError("Supplied source provenance disagrees with its revalidated GNN snapshot")
    for key in ("source_revalidation", "guest_revalidation"):
        if key in compiled and _canonical(compiled[key]) != _canonical(proof):
            raise NotationError("Supplied source revalidation claim differs from actual source admission")
    rebuilt["original_provenance"] = original
    rebuilt["source_revalidation"] = proof
    from active_computeference.lab import is_guest

    if is_guest():
        rebuilt["guest_revalidation"] = proof
        provenance = guest_provenance
    rebuilt["provenance"] = provenance
    return rebuilt


def admit_compiled_models(operation: str, parameters: dict, compiled=None):
    """Bind operation-specific model maps to raw source before handlers run."""
    if operation in ("infer", "plan", "compare", "validate-model", "admit", "trial-fit"):
        return revalidate_compiled(compiled if compiled is not None else load_model(parameters["model"]))
    if operation == "control":
        models = (
            compiled
            if compiled is not None
            else {
                "agent": load_model(parameters["model"]),
                "process": load_model(parameters["process_model"]),
            }
        )
        if not isinstance(models, dict) or set(models) != {"agent", "process"}:
            raise NotationError("Control requires exactly source-bound agent and process GNN models")
        return {name: revalidate_compiled(model) for name, model in models.items()}
    if operation == "diagnose":
        models = (
            compiled
            if compiled is not None
            else {name: load_model(path) for name, path in parameters["models"].items()}
        )
        if not isinstance(models, dict) or set(models) != set(parameters["models"]):
            raise NotationError("Diagnosis model names must match their source-bound request")
        return {name: revalidate_compiled(model) for name, model in models.items()}
    return compiled
