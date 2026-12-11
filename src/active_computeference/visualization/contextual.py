"""Read-only context-factor comparisons, preserving failed historical responses."""

from __future__ import annotations

import csv
import hashlib
import html
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from ..files import read_regular


def load_contextual_comparisons(root, catalogue):
    root = Path(root).resolve()
    raw = read_regular(catalogue, 65536)
    index = json.loads(raw)
    if not isinstance(index, list) or not 1 <= len(index) <= 32:
        raise ValueError("select 1..32 explicit retained comparison files")
    rows, sources = [], []
    seen = set()
    for entry in index:
        if set(entry) != {"label", "case", "path", "sha256"}:
            raise ValueError("each comparison needs an exact label/case/path/hash identity")
        if any(not isinstance(entry[key], str) or not entry[key].strip() for key in entry):
            raise ValueError("comparison identities require substantive strings")
        identity = (entry["label"], entry["case"])
        if identity in seen:
            raise ValueError("comparison label/case duplicated")
        seen.add(identity)
        path = root / entry["path"]
        if not path.resolve().is_relative_to(root) or path.is_symlink():
            raise ValueError("retained comparison must stay within the project")
        body = read_regular(path, 16 * 1024 * 1024)
        if hashlib.sha256(body).hexdigest() != entry["sha256"]:
            raise ValueError("retained comparison hash differs")
        value = json.loads(body)
        if value.get("family") != "contextual_beta_bernoulli":
            raise ValueError("contextual native comparison required")
        if set(value.get("results", {})) != {"analytic", "rxinfer", "numpyro"}:
            raise ValueError("retain all three originally selected backend responses")
        sources.append(
            {
                **entry,
                "execution_source": value.get("target", {}).get("execution_source", {}).get("sha256"),
                "boot_id": value.get("target", {}).get("boot_id"),
                "semantic_sha256": value.get("semantic_sha256"),
                "status": value["status"],
                "agreement": value.get("numerical_agreement"),
                "run_id": value.get("run_id"),
            }
        )
        for backend in ("rxinfer", "numpyro"):
            response = value["results"][backend]
            factors = response.get("context_results", [])
            reference = value["results"]["analytic"].get("context_results", [])
            if not reference or len(reference) != len(factors):
                raise ValueError("native and reference context inventories differ")
            agreements = value.get("agreements", {}).get(backend, {}).get("contexts", [])
            for context, factor in enumerate(factors):
                agreement = agreements[context] if context < len(agreements) else {}
                ratios = []
                for metric in agreement.get("metrics", {}).values():
                    error, tolerance = metric.get("absolute_error"), metric.get("tolerance")
                    if (
                        type(error) in (float, int)
                        and type(tolerance) in (float, int)
                        and math.isfinite(error)
                        and math.isfinite(tolerance)
                        and tolerance > 0
                    ):
                        ratios.append(error / tolerance)
                rows.append(
                    {
                        "label": entry["label"],
                        "case": entry["case"],
                        "context_index": context,
                        "backend": backend,
                        "status": factor["status"],
                        "executed": factor["executed"],
                        "actual_backend": factor.get("used_backend"),
                        "algorithm": factor.get("algorithm"),
                        "precision": factor.get("diagnostics", {}).get("precision"),
                        "agreement": agreement.get("status", "not_assessed"),
                        "maximum_error_ratio": max(ratios) if ratios else None,
                        "error": factor.get("error"),
                        "reference": reference[context].get("posterior"),
                        "posterior": factor.get("posterior"),
                        "metrics": agreement.get("metrics", {}),
                    }
                )
    return {
        "catalogue_sha256": hashlib.sha256(raw).hexdigest(),
        "sources": sources,
        "rows": rows,
        "scope": "retained numerical development only; no layer, whole-stack or physical qualification",
    }


def render_contextual_comparisons(root, catalogue, destination):
    """Render exact retained agreements; do not run inference or fit any model."""
    data = load_contextual_comparisons(root, catalogue)
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    (destination / "inputs").mkdir()
    for source in data["sources"]:
        payload = read_regular(Path(root) / source["path"], 16 * 1024 * 1024)
        if hashlib.sha256(payload).hexdigest() != source["sha256"]:
            raise ValueError("retained comparison changed before publication")
        source["export_path"] = "inputs/" + source["sha256"] + ".json"
        (destination / source["export_path"]).write_bytes(payload)
    (destination / "input-catalogue.json").write_bytes(read_regular(catalogue, 65536))
    (destination / "renderer-source.py").write_bytes(Path(__file__).read_bytes())
    (destination / "evidence.json").write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    scalar_keys = [key for key in data["rows"][0] if key not in ("reference", "posterior", "metrics")]
    with (destination / "comparisons.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=scalar_keys)
        writer.writeheader()
        for row in data["rows"]:
            writer.writerow({key: row[key] for key in scalar_keys})
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    matplotlib.rcParams.update(
        {"svg.hashsalt": "computeference-contextual-v1", "svg.fonttype": "none", "pdf.fonttype": 42}
    )

    labels = list(dict.fromkeys(row["label"] for row in data["rows"]))
    cases = list(dict.fromkeys((row["case"], row["context_index"]) for row in data["rows"]))
    figure, axes = plt.subplots(
        1, len(labels), figsize=(7 * len(labels), 7.8), squeeze=False, layout="constrained", sharey=True
    )
    try:
        for axis, label in zip(axes.flat, labels, strict=True):
            for backend, offset, color, marker in [
                ("rxinfer", -0.12, "#0072B2", "o"),
                ("numpyro", 0.12, "#D55E00", "s"),
            ]:
                for row in [r for r in data["rows"] if r["label"] == label and r["backend"] == backend]:
                    y = cases.index((row["case"], row["context_index"])) + offset
                    if row["maximum_error_ratio"] is None:
                        axis.text(
                            0.03, y, backend + ": " + row["status"], va="center", color="#8E3426", fontsize=9
                        )
                    else:
                        axis.scatter(
                            row["maximum_error_ratio"],
                            y,
                            color=color,
                            marker=marker,
                            s=48,
                            label=backend if y == cases.index(cases[0]) + offset else None,
                            zorder=3,
                        )
            axis.axvline(1, color="#536674", ls="--", lw=1)
            axis.set(xlim=(-0.04, 1.15), title=label, xlabel="Maximum retained |error| / declared tolerance")
            axis.set_yticks(range(len(cases)), [case + " / context " + str(index) for case, index in cases])
            axis.grid(axis="x", alpha=0.25)
            axis.spines[["top", "right"]].set_visible(False)
        axes.flat[0].invert_yaxis()
        axes.flat[0].legend(loc="lower right", frameon=False)
        figure.suptitle(
            "Separate GNN context factors: native agreement and retained unsupported history", fontsize=14
        )
        for extension in ("png", "pdf", "svg"):
            metadata = {"Creator": "Active_Computeference retained-result renderer"}
            if extension == "pdf":
                stamp = datetime(2000, 1, 1, tzinfo=timezone.utc)
                metadata.update(CreationDate=stamp, ModDate=stamp)
            elif extension == "svg":
                metadata["Date"] = "2000-01-01T00:00:00Z"
            figure.savefig(
                destination / ("contextual-backend-agreement." + extension), dpi=180, metadata=metadata
            )
    finally:
        plt.close(figure)

    def escape(value):
        return html.escape("unassessed" if value is None else str(value))

    table = "".join(
        "<tr>"
        + "".join(
            "<td>" + escape(row[key]) + "</td>"
            for key in (
                "label",
                "case",
                "context_index",
                "backend",
                "status",
                "agreement",
                "maximum_error_ratio",
            )
        )
        + "</tr>"
        for row in data["rows"]
    )
    document = (
        """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>GNN conditional backend evidence</title><style>body{font:16px system-ui;max-width:1200px;margin:36px auto;padding:0 20px;color:#172b3a}img{width:100%}table{border-collapse:collapse;width:100%;font-size:14px}th,td{padding:8px;border-bottom:1px solid #dbe1e5;text-align:left}input{padding:8px;width:50%}.scope{background:#edf3f7;padding:16px}</style><h1>GNN conditional backend evidence</h1><p class="scope">Numerical development comparisons, with failed and unsupported history preserved. These computations qualify no computing-stack profile. The strict gate remains unsuccessful until all required evidence passes.</p><img src="contextual-backend-agreement.png" alt="Retained per-context native agreement including unsupported prior-only history"><p>Each point is the maximum retained component error divided by its original exact or Monte Carlo tolerance. The dashed line is the declared numerical limit. Missing points remain explicitly labelled; no posterior is substituted.</p><label>Filter rows <input id="filter" placeholder="case, backend or status"></label><table><thead><tr><th>Source cut</th><th>Case</th><th>Context</th><th>Backend</th><th>Execution</th><th>Agreement</th><th>Error/limit</th></tr></thead><tbody>"""
        + table
        + """</tbody></table><p><a href="evidence.json">Complete retained identities and metrics</a> · <a href="comparisons.csv">CSV</a> · <a href="contextual-backend-agreement.pdf">Vector PDF</a> · <a href="contextual-backend-agreement.svg">SVG</a></p><script>document.querySelector('#filter').addEventListener('input',e=>{const q=e.target.value.toLowerCase();document.querySelectorAll('tbody tr').forEach(r=>r.hidden=!r.textContent.toLowerCase().includes(q))})</script></html>"""
    )
    (destination / "index.html").write_text(document)
    outputs = {
        str(path.relative_to(destination)): {
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "bytes": path.stat().st_size,
        }
        for path in sorted(destination.rglob("*"))
        if path.is_file()
    }
    manifest = {
        "schema_version": "active-computeference.contextual-visualization.v1",
        "status": "completed",
        "inputs": data["sources"],
        "catalogue_sha256": data["catalogue_sha256"],
        "outputs": outputs,
        "renderer_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "scope": data["scope"],
        "host_experiments_executed": False,
        "qualification": False,
    }
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest
