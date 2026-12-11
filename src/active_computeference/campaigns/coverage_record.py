"""Retain reproducible measured coverage and its exact original SQLite inputs."""

from __future__ import annotations

import base64
import hashlib
import uuid
from pathlib import Path

from ..coverage_gate import combine
from ..evidence_references import references as validate_references
from ..files import read_regular
from ..json_codec import loads
from ..paths import state_root
from ..store import Store


def _envelope(body, path):
    return {
        "encoding": "base64",
        "path": path,
        "bytes": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
        "payload": base64.b64encode(body).decode(),
    }


COVERAGE_AUDIT_BYTES = 64 * 1024 * 1024
RETAINED_SQLITE_BYTES = 32 * 1024 * 1024
MAX_COVERAGE_INPUTS = 64


def _read_audit(path):
    """Read one completed remerge audit; return its exact-byte digest and parsed body."""
    path = Path(path)
    if not path.is_absolute():
        raise ValueError("coverage audit must be an absolute path")
    payload = read_regular(path, COVERAGE_AUDIT_BYTES)
    audit = loads(payload)
    if not isinstance(audit, dict) or audit.get("status") != "completed":
        raise ValueError("coverage audit is not completed")
    rows = audit.get("input_receipts")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_COVERAGE_INPUTS:
        raise ValueError(f"coverage audit must select 1 to {MAX_COVERAGE_INPUTS} inputs")
    return hashlib.sha256(payload).hexdigest(), audit


def _read_coverage_report(path: Path):
    """Decode the generated report if the coverage gate had measured inputs."""
    return loads(path.read_bytes()) if path.is_file() else {}


def retain_coverage(receipts, *, store=None, coverage_audit=None):
    """Recombine only actual measured arcs; no qualification from input claims.

    With ``coverage_audit`` (the absolute path of a completed remerge audit), the record payload binds
    ``coverage_audit_sha256`` to those exact audit bytes after checking that the audit selects the same
    source and the same raw SQLite inputs; without it the field is explicitly ``None`` (unbound).
    """
    store = store or Store(state_root())
    audit_sha256, audit = _read_audit(coverage_audit) if coverage_audit is not None else (None, None)
    destination = store.root / "coverage" / str(uuid.uuid4())
    references = []

    def publish(body, role):
        sha = store.publish(body)
        references.append({"sha256": sha, "role": role})
        return sha

    inputs = []

    def retain_input(receipt, receipt_bytes, payload):
        retained_references = validate_references(
            {"evidence_references": receipt.get("evidence_references", {})}
        ).model_dump()
        data = publish(_envelope(payload, "coverage.data"), "original-measured-coverage-sqlite")
        retained_references["artifacts"].append(
            {"sha256": data, "role": "original-measured-coverage-sqlite"}
        )
        retained_references = validate_references(
            {"evidence_references": retained_references}
        ).model_dump()
        inputs.append(
            publish(
                {
                    **receipt,
                    "data_artifact": data,
                    "original_receipt": _envelope(receipt_bytes, "coverage-receipt.json"),
                    "evidence_references": retained_references,
                },
                "original-source-bound-coverage-receipt",
            )
        )

    gate = combine(
        receipts, destination, retain_input=retain_input, max_input_bytes=RETAINED_SQLITE_BYTES
    )
    if audit is not None:
        if audit.get("source_sha256") != gate["source_before"]["sha256"]:
            raise ValueError("coverage audit source differs from the measured source")
        measured_inputs = sorted(
            (row["receipt_sha256"], row["receipt_bytes"], row["data_sha256"], row["data_bytes"])
            for row in gate["inputs"]
        )
        audited_inputs = sorted(
            (row["receipt"]["sha256"], row["receipt"]["bytes"], row["raw"]["sha256"], row["raw"]["bytes"])
            for row in audit["input_receipts"]
        )
        if measured_inputs != audited_inputs:
            raise ValueError("coverage audit receipt or raw SQLite inputs differ from the admitted inputs")
    body = {
        "schema_version": "active-computeference.coverage-qualification.v1",
        "source_sha256": gate["source_before"]["sha256"],
        "gate_artifact": publish(gate, "actual-coverage-gate"),
        "coverage_json_artifact": publish(
            _read_coverage_report(destination / "coverage.json"), "actual-coverage-json"
        ),
        "coverage_data_artifact": publish(
            _envelope(
                read_regular(destination / "coverage.data", RETAINED_SQLITE_BYTES), "coverage.data"
            ),
            "combined-measured-coverage-sqlite",
        )
        if (destination / "coverage.data").is_file()
        else None,
        "input_receipt_artifacts": inputs,
        "coverage_audit_sha256": audit_sha256,
        "evidence_references": {"schema_version": "1.0.0", "artifacts": references, "files": []},
    }
    identity = store.add_record("SourceCoverage", body)
    return {
        "status": gate["status"],
        "outcome": gate["outcome"],
        "record_id": identity,
        "percent_covered": gate["percent_covered"],
        "threshold": 90,
        "source_sha256": body["source_sha256"],
        "coverage_audit_sha256": audit_sha256,
        "full_stack_qualified": False,
        "evidence_references": body["evidence_references"],
    }
