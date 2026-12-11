"""Combine measured branches only for unchanged first-party source files."""

from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path
from typing import Callable

from .files import read_project_regular, read_regular
from .json_codec import loads
from .paths import project_root
from .provenance import source_identity

RECEIPT_BYTES = 1024 * 1024
MEASURED_SQLITE_BYTES = 64 * 1024 * 1024


def combine(
    receipts: list[str],
    destination: str | Path,
    *,
    retain_input: Callable[[dict, bytes, bytes], None] | None = None,
    max_input_bytes: int = MEASURED_SQLITE_BYTES,
) -> dict:
    """Merge arcs and optionally retain each admitted lane from the same bounded read."""
    from coverage import Coverage, CoverageData

    if not 1 <= len(receipts) <= 64 or len(set(receipts)) != len(receipts):
        raise ValueError("select 1..64 distinct source-bound coverage receipts")
    if type(max_input_bytes) is not int or not 0 < max_input_bytes <= MEASURED_SQLITE_BYTES:
        raise ValueError("coverage data limit exceeds its byte budget")
    root, destination = project_root(), Path(destination)
    if destination.exists() or destination.is_symlink():
        raise ValueError("preserving occupied coverage destination; select a new directory")
    destination.mkdir(parents=True, exist_ok=False)
    before = source_identity()
    measured: dict[str, set[tuple[int, int]]] = {}
    inputs = []
    for name in receipts:
        path = Path(name)
        receipt_bytes = read_regular(path, RECEIPT_BYTES)
        receipt = loads(receipt_bytes)
        if not isinstance(receipt, dict) or not isinstance(receipt.get("files"), dict):
            raise ValueError("coverage receipt must be an object with source file bindings")
        name = receipt.get("data")
        if (
            not isinstance(name, str) or not Path(name).parts
            or Path(name).is_absolute() or ".." in Path(name).parts
        ):
            raise ValueError("coverage data must stay inside its receipt directory")
        payload = read_project_regular(path.parent, name, max_input_bytes)
        if hashlib.sha256(payload).hexdigest() != receipt.get("data_sha256"):
            raise ValueError("coverage data integrity mismatch")
        included, excluded = [], []
        # Coverage's SQLite reader receives a disposable copy, preserving evidence.
        with tempfile.TemporaryDirectory(prefix="computeference-coverage-") as temporary:
            copy = Path(temporary) / "coverage.data"
            copy.write_bytes(payload)
            data = CoverageData(basename=str(copy))
            data.read()
            if not data.has_arcs():
                raise ValueError("branch coverage is required")
            for filename in sorted(data.measured_files()):
                marker = "src/active_computeference/"
                if marker not in filename:
                    continue
                relative = marker + filename.rsplit(marker, 1)[1]
                if ".." in Path(relative).parts or "/_vendor/" in relative or "/resources/" in relative:
                    continue
                if (
                    before["files"].get(relative) != receipt["files"].get(relative)
                    or relative not in before["files"]
                ):
                    excluded.append(relative)
                    continue
                measured.setdefault(str(root / relative), set()).update(
                    tuple(arc) for arc in data.arcs(filename) or []
                )
                included.append(relative)
        inputs.append(
            {
                "receipt": str(path.resolve()),
                "receipt_sha256": hashlib.sha256(receipt_bytes).hexdigest(),
                "receipt_bytes": len(receipt_bytes),
                "data_sha256": receipt["data_sha256"],
                "data_bytes": len(payload),
                "scope": receipt.get("scope", "unspecified"),
                "included": included,
                "excluded_stale": excluded,
            }
        )
        if retain_input is not None:
            retain_input(receipt, receipt_bytes, payload)
    percentage = 0.0
    if measured:
        merged = CoverageData(basename=str(destination / "coverage.data"))
        merged.add_arcs({filename: sorted(arcs) for filename, arcs in measured.items()})
        # Reporting pre-existing data does not discover unmeasured source files.
        # Count every current first-party module, including entirely unrun ones.
        merged.touch_files(
            {
                str(root / relative)
                for relative in before["files"]
                if relative.startswith("src/active_computeference/")
                and relative.endswith(".py")
                and "/_vendor/" not in relative
                and "/resources/" not in relative
            }
        )
        merged.write()
        report = Coverage(
            data_file=str(destination / "coverage.data"),
            config_file=False,
            source=[str(root / "src/active_computeference")],
            branch=True,
            omit=["*/_vendor/*", "*/resources/*"],
        )
        report.load()
        percentage = report.json_report(outfile=str(destination / "coverage.json"))
    after = source_identity()
    stable = before == after
    result = {
        "status": "completed" if stable and measured else "inconclusive",
        "outcome": "passed" if stable and percentage >= 90 else "failed",
        "percent_covered": percentage,
        "threshold": 90,
        "source_stable": stable,
        "source_before": before,
        "source_after": after,
        "inputs": inputs,
        "coverage_data": str((destination / "coverage.data").resolve()),
        "limitations": [
            "Code coverage is separate from native conformance and scientific qualification.",
            "Only exact current per-file source hashes contribute measured branches.",
        ],
    }
    (destination / "gate.json").write_text(json.dumps(result, indent=2, allow_nan=False))
    return result
