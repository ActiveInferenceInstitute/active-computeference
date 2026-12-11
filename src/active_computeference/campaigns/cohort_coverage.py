"""Verify retained real coverage reports and remerge their unchanged source arcs."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import tempfile
from pathlib import Path

from coverage.exceptions import CoverageException

from ..coverage_gate import MEASURED_SQLITE_BYTES, RECEIPT_BYTES, combine
from ..json_codec import loads
from ..store import digest


def _bytes(value: dict, *, path="coverage.data", maximum=MEASURED_SQLITE_BYTES) -> bytes:
    if (
        value.get("encoding") != "base64"
        or value.get("path") != path
        or not {"bytes", "sha256", "payload"} <= value.keys()
    ):
        raise ValueError("exact retained coverage bytes require a base64 envelope")
    if len(value["payload"]) > 4 * ((maximum + 2) // 3):
        raise ValueError("coverage base64 envelope exceeds its byte budget")
    body = base64.b64decode(value["payload"], validate=True)
    if (
        len(body) > maximum
        or len(body) != value["bytes"]
        or hashlib.sha256(body).hexdigest() != value["sha256"]
    ):
        raise ValueError("coverage raw byte identity differs")
    return body


def _receipt_projection(wrapped):
    return wrapped if "original_receipt" in wrapped else wrapped.get("receipt", wrapped)


def _exact_receipt_bytes(value):
    return _bytes(value, path="coverage-receipt.json", maximum=RECEIPT_BYTES)


def verify_input_selection(store, receipts, audited):
    """Compare receipt/SQL pairs, with raw-only verification for retained historical rows."""
    retained_raw, retained_pairs = [], []
    for key in receipts:
        wrapped = store.artifact(key)
        raw = store.artifact(wrapped["data_artifact"])
        sqlite = raw["sha256"], raw["bytes"]
        retained_raw.append(sqlite)
        receipt = _receipt_projection(wrapped)
        if "original_receipt" in receipt:
            payload = _exact_receipt_bytes(receipt["original_receipt"])
            retained_pairs.append((hashlib.sha256(payload).hexdigest(), len(payload), *sqlite))
    if sorted(retained_raw) != sorted((row["raw"]["sha256"], row["raw"]["bytes"]) for row in audited):
        raise ValueError("retained inputs differ from the audited raw SQLite inputs")
    if retained_pairs and sorted(retained_pairs) != sorted(
        (row["receipt"]["sha256"], row["receipt"]["bytes"], row["raw"]["sha256"], row["raw"]["bytes"])
        for row in audited
    ):
        raise ValueError("retained receipt bytes differ from the audited receipt and SQLite pairs")


def _arcs(path: Path) -> dict:
    from coverage import CoverageData

    data = CoverageData(basename=str(path))
    data.read()
    if not data.has_arcs():
        raise ValueError("actual branch coverage SQL is required")
    result = {}
    for filename in data.measured_files():
        marker = "src/active_computeference/"
        if marker not in filename:
            raise ValueError("combined coverage contains an unadmitted source filename")
        relative = marker + filename.rsplit(marker, 1)[1]
        if ".." in Path(relative).parts or "/_vendor/" in relative or "/resources/" in relative:
            raise ValueError("combined first-party coverage includes a forbidden source")
        if relative in result:
            raise ValueError("combined coverage contains an ambiguous source alias")
        result[relative] = sorted(tuple(arc) for arc in data.arcs(filename) or [])
    return result


def _totals(report: dict) -> dict:
    names = (
        "covered_lines",
        "num_statements",
        "num_branches",
        "covered_branches",
        "num_partial_branches",
        "missing_lines",
        "excluded_lines",
        "percent_covered",
    )
    totals = report["totals"]
    return {name: totals[name] for name in names if name in totals}


def audit_coverage(store, record_id, source: dict) -> dict:
    reasons, artifacts = [], []
    if record_id is None:
        return {
            "outcome": "unavailable",
            "reasons": ["current source-bound measured coverage evidence is absent"],
            "artifacts": [],
        }
    try:
        item = store.record(record_id)
        if item["kind"] != "SourceCoverage":
            raise ValueError("coverage must be a retained SourceCoverage record")
        body = item["record"]
        artifacts.append(item["digest"])
        if (
            body.get("schema_version") != "active-computeference.coverage-qualification.v1"
            or body.get("source_sha256") != source["sha256"]
        ):
            raise ValueError("coverage record source/schema differs from current cohort source")
        gate = store.artifact(body["gate_artifact"])
        report = store.artifact(body["coverage_json_artifact"])
        raw = _bytes(store.artifact(body["coverage_data_artifact"]))
        artifacts.extend(
            body[name] for name in ("gate_artifact", "coverage_json_artifact", "coverage_data_artifact")
        )
        if (
            gate.get("source_before") != source
            or gate.get("source_after") != source
            or gate.get("source_stable") is not True
        ):
            raise ValueError("coverage gate is stale or does not retain exact current source identities")
        percentage = gate.get("percent_covered")
        if (
            type(percentage) not in (int, float)
            or not math.isfinite(percentage)
            or not 90 <= percentage <= 100
            or gate.get("threshold") != 90
            or gate.get("status") != "completed"
            or gate.get("outcome") != "passed"
        ):
            raise ValueError("actual current first-party branch coverage has not passed90percent")
        expected = {
            name
            for name in source["files"]
            if name.startswith("src/active_computeference/")
            and name.endswith(".py")
            and "/_vendor/" not in name
            and "/resources/" not in name
        }
        actual_files = {}
        for name, value in report.get("files", {}).items():
            marker = "src/active_computeference/"
            if marker not in name:
                raise ValueError("coverage report contains an unadmitted source alias")
            relative = marker + name.rsplit(marker, 1)[1]
            if relative in actual_files:
                raise ValueError("coverage report duplicates a source denominator")
            actual_files[relative] = value
        if set(actual_files) != expected:
            raise ValueError("coverage denominator omits or adds current first-party modules")
        inputs = body.get("input_receipt_artifacts", [])
        if not 1 <= len(inputs) <= 64 or len(inputs) != len(set(inputs)):
            raise ValueError("complete unique measured coverage input receipts are required")
        with tempfile.TemporaryDirectory(prefix="computeference-cohort-coverage-") as temporary:
            directory = Path(temporary)
            paths, input_hashes = [], []
            for index, (sha, admitted) in enumerate(zip(inputs, gate["inputs"], strict=True)):
                wrapped = store.artifact(sha)
                artifacts.append(sha)
                projection = _receipt_projection(wrapped)
                if "receipt_sha256" in admitted:
                    receipt_bytes = _exact_receipt_bytes(projection["original_receipt"])
                    if (
                        len(receipt_bytes) != admitted["receipt_bytes"]
                        or hashlib.sha256(receipt_bytes).hexdigest() != admitted["receipt_sha256"]
                    ):
                        raise ValueError("retained receipt bytes differ from the original gate input")
                    receipt = loads(receipt_bytes)
                    if receipt["data_sha256"] != projection.get("data_sha256"):
                        raise ValueError("measured input SQL differs from its original source receipt")
                    augmented = {"data_artifact", "original_receipt", "evidence_references"}
                    if receipt.keys() - augmented != projection.keys() - augmented or any(
                        receipt[name] != projection[name] for name in receipt.keys() - augmented
                    ):
                        raise ValueError("retained receipt fields differ from the admitted original bytes")
                else:
                    receipt = dict(projection)
                data_sha = wrapped.get("data_artifact")
                if data_sha is None:
                    raise ValueError("coverage input receipt lacks its retained raw SQL artifact")
                artifacts.append(data_sha)
                data = _bytes(store.artifact(data_sha))
                if hashlib.sha256(data).hexdigest() != receipt["data_sha256"]:
                    raise ValueError("measured input SQL differs from its original source receipt")
                if "data_bytes" in admitted and len(data) != admitted["data_bytes"]:
                    raise ValueError("measured input SQL size differs from the original gate input")
                receipt.pop("data_artifact", None)
                receipt["data"] = "input-" + str(index) + ".data"
                (directory / receipt["data"]).write_bytes(data)
                path = directory / ("receipt-" + str(index) + ".json")
                path.write_text(json.dumps(receipt))
                paths.append(str(path))
                input_hashes.append(receipt["data_sha256"])
            if sorted(input_hashes) != sorted(entry["data_sha256"] for entry in gate["inputs"]):
                raise ValueError("coverage gate input inventory differs from retained measured receipts")
            recomputed = combine(paths, directory / "combined")
            if recomputed["outcome"] != "passed" or recomputed["percent_covered"] != percentage:
                raise ValueError("measured branch remerge does not reproduce the original coverage gate")
            derived_report = json.loads((directory / "combined/coverage.json").read_text())
            if _totals(derived_report) != _totals(report):
                raise ValueError("coverage report totals differ from actual measured remerge")
            derived_files = {
                "src/active_computeference/" + name.rsplit("src/active_computeference/", 1)[1]: details
                for name, details in derived_report["files"].items()
            }
            if actual_files != derived_files:
                raise ValueError("coverage per-file lines/branches differ from actual measured remerge")
            recorded = directory / "retained-coverage.data"
            recorded.write_bytes(raw)
            if _arcs(recorded) != _arcs(directory / "combined/coverage.data"):
                raise ValueError("retained combined SQL arcs differ from admitted measured input arcs")
            for original, rerun in zip(gate["inputs"], recomputed["inputs"], strict=True):
                if any(
                    original.get(name) != rerun.get(name)
                    for name in ("data_sha256", "scope", "included", "excluded_stale")
                ):
                    raise ValueError("coverage per-file source admission differs from recomputation")
        return {
            "outcome": "passed",
            "reasons": [],
            "percent_covered": percentage,
            "artifacts": sorted(set(artifacts)),
            "source_sha256": source["sha256"],
            "denominator_sha256": digest(sorted(expected)),
            "scope": "Measured current first-party source branches only; independent of scientific qualification",
        }
    except (ValueError, KeyError, TypeError, OSError, IndexError, AttributeError, CoverageException) as error:
        reasons.append(type(error).__name__ + ": " + str(error))
    return {
        "outcome": "failed",
        "reasons": reasons,
        "artifacts": sorted(set(artifacts)),
        "scope": "No fabricated or stale arcs were admitted",
    }
