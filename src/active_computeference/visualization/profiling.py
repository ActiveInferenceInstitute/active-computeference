"""Read-only profiling receipt admission; no sampler or workload execution imports."""

from __future__ import annotations

import math
import statistics

from .data import SHA, _bound, _finite, _json


def load_profile_inventory(root, inventory: dict) -> dict:
    """Preserve exact identities and observed ranges, without estimating speedups or C stacks."""
    if inventory.get("schema_version") != "active-computeference.visual-profile-inventory.v1":
        raise ValueError("unsupported profiling inventory")
    references = inventory["receipts"]
    if not isinstance(references, list) or not 1 <= len(references) <= 32:
        raise ValueError("profiling inventory requires one to32 explicit receipts")
    rows, seen = [], set()
    for reference in references:
        if not isinstance(reference["label"], str) or not 1 <= len(reference["label"]) <= 80:
            raise ValueError("profiling receipt labels must be bounded strings")
        if reference["label"] in seen:
            raise ValueError("profiling receipt labels must be unique")
        seen.add(reference["label"])
        receipt = _json(_bound(root, reference))
        runtime, source = receipt["runtime_identity"], receipt["source_identity"]
        contract, workload = receipt["measurement_contract"], receipt["workload_identity"]
        if runtime["implementation"] != "CPython" or not runtime["version"].startswith("3.15."):
            raise ValueError("profiling panel requires the declared CPython3.15 runtime")
        if not SHA.fullmatch(source["sha256"]) or not SHA.fullmatch(runtime["executable_sha256"]):
            raise ValueError("profiling source/runtime identities require SHA-256")
        if receipt["source_stable"] is not True or receipt["target"]["source_stable_during_run"] is not True:
            raise ValueError("profiling source changed; no stable attribution figure can be rendered")
        if (
            receipt["target"]["kind"] != "virtual"
            or receipt["target"]["execution_source"]["sha256"] != source["sha256"]
        ):
            raise ValueError("profiling measurements are not bound to the declared VM source")
        if contract["workload"] != workload["name"] or contract["native_stack_unwinding"] is not False:
            raise ValueError("profiling workload or native-stack semantics differ")
        probes, modes = [], set()
        baseline = []
        for probe in receipt["probes"]:
            mode = probe["mode"]
            if mode in modes:
                raise ValueError("profiling modes must be unique within one receipt")
            modes.add(mode)
            measurement = probe.get("measurement") or {}
            if measurement and (
                measurement["runtime_identity"] != runtime or measurement["workload_identity"] != workload
            ):
                raise ValueError("profiling probe identities differ from the receipt")
            samples = []
            for sample in measurement.get("samples", []):
                count = sample["iterations"]
                if (
                    type(count) is not int
                    or count <= 0
                    or (mode in ("baseline", "trace", "memory") and count != contract["iterations"])
                ):
                    raise ValueError("profiling iteration accounting differs")
                wall, cpu = sample["wall_ns"], sample["process_cpu_ns"]
                if type(wall) is not int or type(cpu) is not int or min(wall, cpu) < 0:
                    raise ValueError("profiling clocks require exact nonnegative integers")
                samples.append(
                    {
                        "iterations": count,
                        "wall_ns": wall,
                        "process_cpu_ns": cpu,
                        "wall_ns_per_invocation": wall / count,
                        "cpu_ns_per_invocation": cpu / count,
                    }
                )
            if mode == "baseline":
                baseline = samples
            sampling = probe.get("sampling")
            if sampling:
                total = sampling["samples_total"]
                if type(total) is not int or total < 0 or (total == 0 and sampling["frames"]):
                    raise ValueError(
                        "sampling totals must be nonnegative observed counts with consistent frames"
                    )
                for frame in sampling["frames"]:
                    count = frame["self_samples"]
                    if (
                        type(count) is not int
                        or not 0 <= count <= total
                        or not math.isclose(
                            _finite(frame["self_fraction"]), count / total, rel_tol=1e-12, abs_tol=1e-15
                        )
                    ):
                        raise ValueError("sampling frame fractions disagree with observed counts")
                if (
                    sampling["complete"]
                    and sum(frame["self_samples"] for frame in sampling["frames"]) != total
                ):
                    raise ValueError("complete sampling frame counts do not conserve samples")
            for trace_row in measurement.get("trace", {}).get("rows", []):
                if min(_finite(trace_row["self_seconds"]), _finite(trace_row["cumulative_seconds"])) < 0:
                    raise ValueError("tracing durations cannot be negative")
            memory = measurement.get("memory")
            if memory and (
                any(
                    type(memory[key]) is not int or memory[key] < 0 for key in ("current_bytes", "peak_bytes")
                )
                or memory["peak_bytes"] < memory["current_bytes"]
            ):
                raise ValueError("Python allocation accounting is inconsistent")
            probes.append(
                {
                    "mode": mode,
                    "status": probe["status"],
                    "samples": samples,
                    "sampling": sampling,
                    "trace": measurement.get("trace"),
                    "memory": measurement.get("memory"),
                    "raw_artifact": probe.get("raw_artifact"),
                    "reason": probe.get("reason", probe.get("error")),
                }
            )
        summary = receipt.get("unprofiled_summary")
        if baseline:
            values = [sample["wall_ns_per_invocation"] for sample in baseline]
            if (
                len(values) != contract["repetitions"]
                or summary["repetitions"] != len(values)
                or summary["unit"] != "ns/workload-invocation"
            ):
                raise ValueError("baseline repetition accounting differs")
            if not all(
                math.isclose(_finite(summary[key]), value, rel_tol=1e-12)
                for key, value in (
                    ("minimum", min(values)),
                    ("maximum", max(values)),
                    ("median", statistics.median(values)),
                )
            ):
                raise ValueError("baseline summary differs from retained timing repetitions")
        rows.append(
            {
                "label": reference["label"],
                "reference": reference,
                "run_id": receipt["run_id"],
                "status": receipt["status"],
                "runtime_identity": runtime,
                "source_sha256": source["sha256"],
                "context_identity": receipt["context_identity"],
                "context_sha256": receipt["context_sha256"],
                "workload_identity": workload,
                "measurement_contract": contract,
                "unprofiled_summary": summary,
                "probes": probes,
                "evidence_references": receipt["evidence_references"],
                "performance_improvement": receipt["performance_improvement"],
            }
        )
    return {
        "status": "completed",
        "receipts": rows,
        "comparison_performed": False,
        "limits": [
            "Observed baseline ranges are not confidence intervals.",
            "Sampler counts are observations, not achieved sampling frequency.",
            "Synthetic <native> attribution does not unwind C stacks.",
            "Imports/warmup can occur in sampling windows; non-Python workers are excluded.",
            "Tracing and Python allocation probes are separately instrumented processes; RSS/native allocation totals are unassessed.",
        ],
    }
