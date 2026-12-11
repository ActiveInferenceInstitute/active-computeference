"""Read-only, explicit CAS admission and exports for native collector profiles."""

from __future__ import annotations

import csv
import hashlib
import html
import json
import platform
import re
from pathlib import Path

from ..evidence_references import validate_file_envelope
from ..store import digest


def _integer(value):
    if value is not None and (type(value) is not int or value < 0):
        raise ValueError("profiling quantities must be exact nonnegative integers or missing")
    return value


def load_profiles(store, selected):
    """Read only the ordered caller-selected receipts, including failed attempts."""
    if (
        not isinstance(selected, list)
        or not 1 <= len(selected) <= 64
        or any(not isinstance(key, str) for key in selected)
        or len(set(selected)) != len(selected)
    ):
        raise ValueError("select1..64 unique explicit collector profile receipt hashes")
    rows = []
    for key in selected:
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
            raise ValueError("profile receipt identities require exact SHA-256")
        receipt = store.artifact(key)
        if (
            digest(receipt) != key
            or receipt.get("schema_version") != "active-computeference.network-profile.v1"
        ):
            raise ValueError("native profile receipt identity or schema differs")
        if (
            receipt.get("executed") is not True
            or receipt.get("instrumented_development") is not True
            or receipt.get("scientific_qualification") is not False
        ):
            raise ValueError("native profile receipt does not preserve its development measurement scope")
        request = receipt["request"]
        mode = request["mode"]
        if mode not in ("baseline", "trace", "memory", "wall", "cpu", "flamegraph") or request[
            "group"
        ] not in ("fit-01", "fit-02"):
            raise ValueError("native profile request differs from the fixed development contract")
        measurement = receipt.get("measurement") or {}
        context = receipt["context"]
        timing, memory = measurement.get("timing", {}), measurement.get("memory") or {}
        runtime = measurement.get("runtime", {})
        if runtime and not runtime.get("version", "").startswith("3.15."):
            raise ValueError("collector profile runtime is not CPython3.15")
        native_key = receipt.get("native_collection_artifact")
        native = store.artifact(native_key) if native_key is not None else None
        if native is not None and (
            digest(native) != native_key
            or native.get("profile_id") != request["profile_id"]
            or native.get("group") != request["group"]
        ):
            raise ValueError("native collection differs from selected profile/group identity")
        if receipt["status"] == "completed" and (
            receipt["source_stable"] is not True
            or receipt["source_before"] != receipt["source_after"]
            or native is None
            or native.get("status") != "completed"
        ):
            raise ValueError("completed profile differs from its actual source/native outcome")
        for reference in receipt["raw_profile_artifacts"]:
            envelope = store.artifact(reference["artifact"])
            if digest(envelope) != reference["artifact"]:
                raise ValueError("raw native profiling artifact identity differs")
            validate_file_envelope(envelope)
        rows.append(
            {
                "receipt_artifact": key,
                "profile_id": request["profile_id"],
                "group": request["group"],
                "mode": mode,
                "status": receipt["status"],
                "reason": receipt.get("reason") or receipt.get("sampling_error"),
                "native_status": None if native is None else native["status"],
                "native_collection_artifact": native_key,
                "source_stable": receipt["source_stable"],
                "source_before_sha256": digest(receipt["source_before"]),
                "source_after_sha256": digest(receipt["source_after"]),
                "boot_id": context["boot_id"],
                "python_version": runtime.get("version"),
                "python_executable_sha256": context["executable_sha256"],
                "coverage_instrumented": context["coverage_instrumented"],
                "wall_ns": _integer(timing.get("wall_ns")),
                "process_cpu_ns": _integer(timing.get("process_cpu_ns")),
                "python_peak_bytes": _integer(memory.get("peak_bytes")),
                "observed_sampler_stacks": _integer((receipt.get("sampling") or {}).get("samples_total")),
                "raw_profile_artifacts": receipt["raw_profile_artifacts"],
                "trace_rows": measurement.get("trace", {}).get("rows", []),
                "measurement_contract": receipt["measurement_contract"],
            }
        )
    return rows


def write_profiles(rows, destination):
    """Export retained quantities; rendering never executes a profiler/workload."""
    try:
        from matplotlib import pyplot as plt
    except ImportError as error:
        raise RuntimeError("Native profile figures require uv sync --locked --extra reports") from error
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    fields = [
        "profile_id",
        "group",
        "mode",
        "status",
        "native_status",
        "reason",
        "python_version",
        "boot_id",
        "wall_ns",
        "process_cpu_ns",
        "python_peak_bytes",
        "observed_sampler_stacks",
        "source_stable",
        "coverage_instrumented",
        "python_executable_sha256",
        "source_before_sha256",
        "source_after_sha256",
        "receipt_artifact",
        "native_collection_artifact",
    ]
    with (destination / "collector-profiles.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    (destination / "evidence.json").write_text(
        json.dumps(rows, sort_keys=True, indent=2, allow_nan=False) + "\n"
    )

    def escape(value):
        return html.escape("missing" if value is None else str(value))

    columns = [
        "profile_id",
        "mode",
        "status",
        "native_status",
        "wall_ns",
        "process_cpu_ns",
        "python_peak_bytes",
        "observed_sampler_stacks",
        "reason",
    ]
    body = "".join(
        "<tr>" + "".join("<td>" + escape(row.get(name)) + "</td>" for name in columns) + "</tr>"
        for row in rows
    )
    limits = (
        "Instrumented development runs on one VM. Native workloads differ between profiles. "
        "One invocation per mode does not establish profiler overhead, speedup or independent machine replication. "
        "Missing values and observed zeros remain separate. Python profiles exclude internal native subprocess execution; "
        "sampler counts do not establish achieved Hz. Exact original nanoseconds and bytes are retained in CSV."
    )
    (destination / "index.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Native collector profiles</title><style>body{font:16px system-ui;max-width:1250px;margin:2rem auto;padding:1rem}table{border-collapse:collapse;width:100%}th,td{padding:.5rem;border:1px solid #bbb;text-align:left}figure img{max-width:100%}.scroll{overflow:auto}</style><h1>CPython3.15 native collector profiles</h1><p>'
        + escape(limits)
        + '</p><p><a href="collector-profiles.csv">Exact quantities CSV</a> · <a href="evidence.json">Admitted quantities, sources and function rows</a></p><div class="scroll"><table><caption>All selected attempts, including unsuccessful outcomes</caption><thead><tr>'
        + "".join('<th scope="col">' + escape(name) + "</th>" for name in columns)
        + "</tr></thead><tbody>"
        + body
        + "</tbody></table></div></html>"
    )
    plots = []
    for metric, scale, units, title in (
        ("wall_ns", 1e-9, "seconds", "Observed native collector invocation wall duration"),
        ("python_peak_bytes", 2**-20, "MiB", "Observed Python allocation peak; native memory excluded"),
        ("observed_sampler_stacks", 1, "observed stacks", "Observed CPython sampler attribution counts"),
    ):
        present = [row for row in rows if row[metric] is not None]
        if not present:
            continue
        figure, axis = plt.subplots(figsize=(11, max(3, len(present) * 0.3)))
        labels = [row["profile_id"] + " " + row["mode"] + " [" + row["status"] + "]" for row in present]
        axis.barh(
            labels,
            [row[metric] * scale for row in present],
            color=["#2d627b" if row["status"] == "completed" else "#a34d3b" for row in present],
        )
        axis.invert_yaxis()
        axis.set(xlabel=units, title=title)
        figure.text(
            0.01,
            0.005,
            "Different native workloads on one VM; descriptive instrumented observations, no speedup or overhead estimate.",
            fontsize=8,
        )
        figure.tight_layout(rect=(0, 0.025, 1, 1))
        for suffix in ("svg", "png", "pdf"):
            filename = metric + "." + suffix
            metadata = (
                {"Date": None}
                if suffix == "svg"
                else {"CreationDate": None, "ModDate": None}
                if suffix == "pdf"
                else {"Software": "Active_Computeference native profile renderer"}
            )
            with plt.rc_context({"svg.hashsalt": "active-computeference-native-profiles-v1"}):
                figure.savefig(destination / filename, dpi=160, metadata=metadata)
            plots.append(filename)
        plt.close(figure)
    path = destination / "index.html"
    path.write_text(
        path.read_text().replace(
            "</html>",
            "".join(
                '<figure><img alt="' + escape(name) + '" src="' + escape(name) + '"></figure>'
                for name in plots
                if name.endswith(".svg")
            )
            + "</html>",
        )
    )
    manifest = {
        "schema_version": "active-computeference.native-profile-report.v1",
        "selected_receipts": [row["receipt_artifact"] for row in rows],
        "renderer_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "rendering_runtime": {
            "python": platform.python_version(),
            "matplotlib": __import__("matplotlib").__version__,
        },
        "outputs": {
            file.name: {"sha256": hashlib.sha256(file.read_bytes()).hexdigest(), "bytes": file.stat().st_size}
            for file in sorted(destination.iterdir())
        },
        "scientific_qualification": False,
        "performance_improvement_claimed": False,
        "limits": limits,
    }
    (destination / "manifest.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
    return manifest
