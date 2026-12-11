"""Publication exports computed only from retained run results and observations."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from .store import Store


def write_figures(store: Store, destination: Path | str) -> dict:
    try:
        import matplotlib

        matplotlib.use("Agg")
        from matplotlib import pyplot as plt
    except ImportError:
        return {
            "status": "unavailable",
            "reason": "install the reports extra for scientific figure exports",
            "figures": [],
        }
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    retained = []
    for run in store.runs(1000):
        if len(retained) >= 50:
            break
        result, request = run.get("result") or {}, run["request"]
        if run["operation"] not in ("calibrate", "compare") or not result.get("artifact"):
            continue
        # Verify the immutable result rather than trusting SQLite's cached rendering.
        source = store.artifact(result["artifact"])
        if run["operation"] == "calibrate" and not isinstance(source.get("metrics"), dict):
            continue
        figure, axis = plt.subplots(figsize=(7, 4), layout="constrained")
        try:
            if run["operation"] == "calibrate":
                groups = request["protocol"]["test_groups"]
                pairs = [
                    item
                    for item in request["observations"]
                    if item.get("group") in groups
                    and item.get("observed") is not None
                    and item.get("predicted") is not None
                ]
                if not pairs:
                    continue
                observed = np.asarray([item["observed"] for item in pairs], dtype=float)
                predicted = np.asarray([item["predicted"] for item in pairs], dtype=float)
                if not np.isfinite(observed).all() or not np.isfinite(predicted).all():
                    continue
                axis.scatter(observed, predicted, s=24, alpha=0.7)
                low, high = min(observed.min(), predicted.min()), max(observed.max(), predicted.max())
                axis.plot([low, high], [low, high], color="black", linestyle="--", linewidth=1)
                axis.set(
                    xlabel="Held-out observed value",
                    ylabel="Predicted value",
                    title=f"{source.get('protocol_id', 'Calibration')}: {source.get('status', 'unknown')}",
                )
                count = len(pairs)
            else:
                labels, ratios, counts = [], [], 0
                for backend, comparison in source.get("agreements", {}).items():
                    for metric, values in comparison.get("metrics", {}).items():
                        if "absolute_error" not in values:
                            continue
                        error = np.asarray(values["absolute_error"], dtype=float).reshape(-1)
                        tolerance = np.broadcast_to(
                            np.asarray(values["tolerance"], dtype=float),
                            np.asarray(values["absolute_error"]).shape,
                        ).reshape(-1)
                        for index, (actual, limit) in enumerate(zip(error, tolerance, strict=True)):
                            counts += 1
                            if len(labels) < 256 and limit > 0:
                                labels.append(f"{backend}.{metric}[{index}]")
                                ratios.append(float(actual / limit))
                if not labels:
                    continue
                axis.bar(
                    np.arange(len(labels)),
                    ratios,
                    color=["#a31c2f" if ratio > 1 else "#2365a3" for ratio in ratios],
                )
                axis.axhline(
                    1, color="black", linestyle="--", linewidth=1, label="Declared comparison tolerance"
                )
                axis.set(
                    xlabel="Retained metric index",
                    ylabel="Absolute error / tolerance",
                    title=f"{source.get('family', 'Backend comparison')}: {source.get('numerical_agreement', 'unknown')}",
                )
                axis.legend(fontsize=8)
                count = counts
            files = []
            for suffix in ("png", "pdf"):
                path = destination / f"{run['id']}.{suffix}"
                figure.savefig(path, dpi=180)
                files.append(
                    {"path": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                )
            retained.append(
                {
                    "run_id": run["id"],
                    "result_artifact": result["artifact"],
                    "files": files,
                    "observations_or_metrics": count,
                    "scope": "retained held-out predictions"
                    if run["operation"] == "calibrate"
                    else "first256 metric errors / declared tolerances",
                    "metric_labels": labels if run["operation"] == "compare" else [],
                }
            )
        finally:
            plt.close(figure)
    manifest = {
        "status": "completed",
        "figures": retained,
        "matplotlib_version": matplotlib.__version__,
        "qualification_claim": False,
    }
    (destination / "figures.json").write_text(json.dumps(manifest, indent=2, allow_nan=False))
    return manifest
