"""Public profiling requests select project workloads, never code, paths or PIDs."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class RuntimeProfileArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    workload: Literal[
        "gnn_compile",
        "layer_gnn_compile",
        "hmm_smoothing",
        "active_policy",
        "rv32i_transition",
        "causal_replay",
    ]
    iterations: int = Field(default=100, ge=1, le=1000)
    repetitions: int = Field(default=5, ge=3, le=15)
    sample_seconds: int = Field(default=2, ge=1, le=5)
    sampling_rate: Literal[250, 1000] = 1000
    sampling_consistency: Literal["blocking", "nonblocking"] = "blocking"
    cpu_sampling_consistency: Literal["blocking", "nonblocking"] = "nonblocking"


def comparison_admission(before: dict, after: dict) -> dict:
    """Different runtime, workload or machine conditions cannot support speedup claims."""
    required = (
        "workload_identity",
        "runtime_identity",
        "context_identity",
        "measurement_contract",
        "reader_identity",
    )
    missing = [
        name
        for name in required
        if any(not isinstance(receipt.get(name), dict) or not receipt[name] for receipt in (before, after))
    ]
    changed = [name for name in required if name in before and name in after and before[name] != after[name]]
    from ..store import digest

    invalid_receipts = []
    for label, receipt in (("before", before), ("after", after)):
        source = receipt.get("source_identity") or {}
        files = source.get("files") if isinstance(source, dict) else None
        valid_source = (
            isinstance(files, dict)
            and bool(files)
            and all(
                isinstance(path, str) and isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)
                for path, value in files.items()
            )
            and source.get("sha256") == digest(files)
        )
        if (
            receipt.get("status") != "completed"
            or receipt.get("source_stable") is not True
            or receipt.get("instrumented") is not False
            or not valid_source
        ):
            invalid_receipts.append(label)
    return {
        "status": "completed",
        "comparable": not missing and not changed and not invalid_receipts,
        "missing": missing,
        "changed": changed,
        "invalid_receipts": invalid_receipts,
        "source_changed": before.get("source_identity") != after.get("source_identity"),
        "scope": "condition admission only; source changes still require semantic validation and uncertainty",
    }
