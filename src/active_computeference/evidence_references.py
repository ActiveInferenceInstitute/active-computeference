"""Explicit, bounded references for portable evidence; hashes alone are not links.

New result and record producers can include ``evidence_references`` containing a
``ReferenceSet``.  The compatibility registry below names older, public record
fields deliberately.  Neither arbitrary SHA strings nor suffixes are searched.
"""

from __future__ import annotations

import base64
import hashlib
from collections import deque
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .files import read_project_regular
from .store import canonical, digest

MAX_REFERENCES = 4096
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_CLOSURE_BYTES = 256 * 1024 * 1024
# A 512 MiB native-file inventory can exceed the export cap after base64 encoding.
MAX_CLOSURE_AUDIT_BYTES = 768 * 1024 * 1024


class ArtifactReference(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    role: str = Field(min_length=1, max_length=128)


class FileReference(ArtifactReference):
    path: str = Field(min_length=1, max_length=4096)
    bytes: int = Field(ge=0, le=MAX_FILE_BYTES)


class ReferenceSet(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal["1.0.0"] = "1.0.0"
    artifacts: list[ArtifactReference] = Field(default_factory=list, max_length=MAX_REFERENCES)
    files: list[FileReference] = Field(default_factory=list, max_length=MAX_REFERENCES)


# Frozen version 1 compatibility rules. Adding a field requires a policy version
# change and tests; a renamed field cannot silently acquire reference semantics.
RECORD_ARTIFACT_FIELDS = {
    "AnalyticVMAPICustody": ("receipt_artifact",),
    "HistoricalKernelFixtureControls": ("archive_artifact",),
    "NativeCompositionCustody": ("archive_artifact", "manifest_artifact", "public_result_artifact"),
    "NativeLanguageCustody": ("archive_artifact",),
    "NativeLanguageTrialReceipt": ("result_artifact",),
    "SoftwareValidationReceipt": ("archive_manifest_artifact", "receipt_artifact"),
    "SourceBoundPythonCoverage": ("gate_artifact",),
    "StandalonePackageReceipt": (
        "audit_manifest_artifact",
        "installed_smoke_artifact",
        "wheel_audit_artifact",
    ),
}
RECORD_FILE_FIELDS = {
    "AnalyticVMAPICustody": ("archive", "receipt"),
    "SoftwareValidationReceipt": ("archive", "junit", "receipt", "stdout"),
    "SourceBoundPythonCoverage": ("gate", "portable_archive"),
    "StandalonePackageReceipt": ("audit_archive", "complete_source_companion", "wheel"),
}
REFERENCE_POLICY = {
    "schema_version": "1.0.0",
    "explicit_field": "evidence_references",
    "legacy_artifact_list": "artifacts",
    "selected_run_original_result_artifact": "artifact",
    "record_artifact_fields": RECORD_ARTIFACT_FIELDS,
    "record_file_fields": RECORD_FILE_FIELDS,
    "maximum_references": MAX_REFERENCES,
    "maximum_file_bytes": MAX_FILE_BYTES,
}


def references(value, kind: str | None = None) -> ReferenceSet:
    """Read only declared reference locations, never arbitrary nested values."""
    if not isinstance(value, dict):
        return ReferenceSet()
    result = ReferenceSet.model_validate(value.get("evidence_references", {}))
    artifact_fields = ("artifacts", *RECORD_ARTIFACT_FIELDS.get(kind, ()))
    for name in artifact_fields:
        if name not in value:
            continue
        selected = value[name]
        # Native raw outputs also use an artifacts *mapping* for inline bytes.
        # It is not the older CAS-reference list and remains opaque here.
        if name == "artifacts" and isinstance(selected, dict):
            continue
        keys = selected if isinstance(selected, list) else [selected]
        for key in keys:
            result.artifacts.append(ArtifactReference(sha256=key, role=name))
    for name in RECORD_FILE_FIELDS.get(kind, ()):
        selected = value.get(name)
        # Historical versions used strings for descriptive paths, rather than
        # a declared path/length/hash file reference. Do not guess their bytes.
        if isinstance(selected, dict):
            result.files.append(FileReference.model_validate({**selected, "role": name}))
    if len(result.artifacts) + len(result.files) > MAX_REFERENCES:
        raise ValueError("artifact reference limit exceeded")
    return result


def read_referenced_file(root: Path, reference: FileReference) -> bytes:
    """Read an explicitly selected project file; refuse external and alias paths."""
    root = root.resolve()
    path = Path(reference.path)
    if ".." in path.parts or "\\" in reference.path:
        raise ValueError("file reference must not contain traversal or backslashes")
    path = path if path.is_absolute() else root / path
    try:
        relative = path.relative_to(root)
    except ValueError as error:
        raise ValueError("file reference is outside the project root") from error
    if any(
        (root / Path(*relative.parts[:index])).is_symlink() for index in range(1, len(relative.parts) + 1)
    ):
        raise ValueError("file reference refuses symlinks")
    payload = read_project_regular(root, relative, reference.bytes)
    if len(payload) != reference.bytes or hashlib.sha256(payload).hexdigest() != reference.sha256:
        raise ValueError("file reference integrity failure")
    return payload


def validate_file_envelope(value) -> None:
    """Check retained base64 file envelopes without extracting or executing them."""
    if not isinstance(value, dict) or value.get("encoding") != "base64":
        return
    names = [name for name in ("payload", "base64") if name in value]
    if not names or not {"sha256", "bytes", "path"} <= value.keys():
        return  # an unrelated document, not a legacy retained-file envelope
    if len(names) != 1:
        raise ValueError("ambiguous retained file envelope")
    reference = FileReference.model_validate(
        {key: value[key] for key in ("sha256", "bytes", "path")} | {"role": "retained-file"}
    )
    try:
        payload = base64.b64decode(value[names[0]], validate=True)
    except (ValueError, TypeError) as error:
        raise ValueError("invalid retained file base64") from error
    if len(payload) != reference.bytes or hashlib.sha256(payload).hexdigest() != reference.sha256:
        raise ValueError("retained file envelope integrity failure")


def evidence_closure(
    runs: list[dict],
    records: list[dict],
    load_artifact,
    load_file,
    *,
    maximum_bytes: int = MAX_CLOSURE_BYTES,
    maximum_artifact_bytes: int = MAX_CLOSURE_BYTES,
    retain_payloads: bool = True,
) -> dict:
    """Resolve selected roots and explicit references, retaining each exact edge.

    Loaders can read the Store/project during export or in-memory ZIP members
    during read-only verification. There is no scan of other records or files.
    Byte budgets count each retained canonical artifact and unique file payload
    once. File sizes are admitted before loading; artifact loaders must bound
    their own individual reads, as Store.artifact and ZIP verification do.

    Record-only verification can discard each checked payload while retaining
    the same typed reference audit. Its separate aggregate I/O limit does not
    enlarge the payload-retaining export limit.
    """
    if type(retain_payloads) is not bool or (not retain_payloads and runs):
        raise ValueError("payload-free evidence verification requires retained record roots only")
    aggregate_limit = MAX_CLOSURE_BYTES if retain_payloads else MAX_CLOSURE_AUDIT_BYTES
    if (
        type(maximum_bytes) is not int
        or not 0 <= maximum_bytes <= aggregate_limit
        or type(maximum_artifact_bytes) is not int
        or not 0 <= maximum_artifact_bytes <= MAX_CLOSURE_BYTES
    ):
        raise ValueError("closure byte budgets must be bounded nonnegative integers")
    total_bytes = 0

    def admit_bytes(size):
        nonlocal total_bytes
        if total_bytes + size > maximum_bytes:
            raise ValueError("evidence closure exceeds its aggregate byte budget")
        total_bytes += size

    queue = deque()
    edges = []
    files = {}
    artifacts = {}
    file_ids = set()
    artifact_ids = set()
    file_references = []
    visited = set()
    checked_files = set()
    result_bindings = []
    cancellation_bindings = []
    run_result_keys = set()
    expanded_run_artifacts = set()

    def enqueue(origin, key, role, kind=None):
        reference = ArtifactReference(sha256=key, role=role)
        if len(edges) >= MAX_REFERENCES * 4:
            raise ValueError("artifact reference edge limit exceeded")
        edges.append({"origin": origin, **reference.model_dump()})
        queue.append((key, kind))

    def visit(value, origin, kind=None):
        selected = references(value, kind)
        for reference in selected.artifacts:
            enqueue(origin, reference.sha256, reference.role)
        for reference in selected.files:
            if len(file_references) >= MAX_REFERENCES:
                raise ValueError("file reference limit exceeded")
            identity = (reference.path, reference.sha256, reference.bytes)
            if identity not in checked_files:
                if reference.sha256 not in file_ids:
                    admit_bytes(reference.bytes)
                payload = load_file(reference)
                if len(payload) != reference.bytes or hashlib.sha256(payload).hexdigest() != reference.sha256:
                    raise ValueError("file reference integrity failure")
                file_ids.add(reference.sha256)
                if retain_payloads:
                    files[reference.sha256] = payload
                del payload
                checked_files.add(identity)
            file_references.append({"origin": origin, **reference.model_dump()})

    for record in records:
        if digest(record["record"]) != record["digest"]:
            raise ValueError("record artifact digest differs from retained record")
        enqueue("record:" + record["id"], record["digest"], "record", record["kind"])
    for run in runs:
        result = run.get("result") or {}
        if result.get("artifact"):
            expected = {key: value for key, value in result.items() if key != "artifact"}
            # Store.finish replaces an operation's optional artifact field with
            # the final result CAS ID. The CAS retains that original field, so
            # compare the remaining result fields rather than inventing bytes.
            result_bindings.append((result["artifact"], expected))
            run_result_keys.add(result["artifact"])
            enqueue("run:" + run["id"], result["artifact"], "result")
        if run.get("cancellation_artifact"):
            enqueue("run:" + run["id"], run["cancellation_artifact"], "cancellation")
            # Bind every cancellation edge to its execution, even when a legacy
            # selected run omits the convenience body. Body presence is separate
            # from null: a supplied body must reproduce the retained JSON exactly.
            cancellation_bindings.append(
                (run["id"], run["cancellation_artifact"], "cancellation" in run, run.get("cancellation"))
            )
        elif run.get("cancellation") is not None:
            raise ValueError("run cancellation body lacks its retained artifact")
        if run["operation"] in ("record", "review-discrepancy") and "record" in result:
            kind = (
                "Discrepancy" if run["operation"] == "review-discrepancy" else run["request"]["record_type"]
            )
            visit(result["record"], "run-record:" + run["id"], kind)
    while queue:
        key, kind = queue.popleft()
        if (key, kind) in visited:
            continue
        visited.add((key, kind))
        if key in artifacts:
            value = artifacts[key]
        else:
            first = key not in artifact_ids
            if first and len(artifact_ids) >= MAX_REFERENCES:
                raise ValueError("artifact reference limit exceeded")
            value = load_artifact(key)
            payload = canonical(value)
            if hashlib.sha256(payload).hexdigest() != key:
                raise ValueError("artifact checksum mismatch")
            if len(payload) > maximum_artifact_bytes:
                raise ValueError("evidence closure artifact exceeds its individual byte budget")
            if first:
                admit_bytes(len(payload))
                validate_file_envelope(value)
                artifact_ids.add(key)
            if retain_payloads:
                artifacts[key] = value
            del payload
        # Only a selected run's result CAS has Store.finish's documented
        # operation-artifact edge. The same field in arbitrary nested data is
        # not granted reference semantics.
        if key in run_result_keys and key not in expanded_run_artifacts:
            expanded_run_artifacts.add(key)
            original = artifacts[key]
            if isinstance(original, dict) and original.get("artifact") is not None:
                enqueue("artifact:" + key, original["artifact"], "operation-result-artifact")
        visit(value, "artifact:" + key, kind)
        del value
    for key, expected in result_bindings:
        retained = artifacts[key]
        if (
            not isinstance(retained, dict)
            or canonical({name: value for name, value in retained.items() if name != "artifact"})
            != canonical(expected)
        ):
            raise ValueError("run result differs from its retained artifact")
    for run_id, key, has_body, expected in cancellation_bindings:
        retained = artifacts[key]
        if (
            not isinstance(retained, dict)
            or retained.get("execution_id") != run_id
            or ("run_id" in retained and retained["run_id"] != run_id)
        ):
            raise ValueError("run cancellation identity differs from its selected execution")
        if has_body and canonical(retained) != canonical(expected):
            raise ValueError("run cancellation differs from its retained artifact")
    audit = {
        "schema_version": "1.0.0",
        "policy_sha256": digest(REFERENCE_POLICY),
        "artifacts": sorted(artifact_ids),
        "edges": sorted(edges, key=canonical),
        "files": sorted(file_references, key=canonical),
        "closed": True,
        "scope": "Explicit selected reference integrity; no experiment replay or scientific qualification.",
    }
    return {"artifacts": artifacts, "files": files, "audit": audit}
