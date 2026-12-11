"""Composable export orchestration and a thin command-line entry point."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
from pathlib import Path
from urllib.parse import quote

from ..files import read_regular
from .data import load_evidence
from .html import html_document
from .plots import write_plots


def render_evidence(root: Path | str, catalog: Path | str, destination: Path | str) -> dict:
    """Render admitted retained data without collecting observations or evaluating a model."""

    def renderer_sources():
        return {
            str(path.name): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(Path(__file__).parent.glob("*.py"))
        }

    source_before = renderer_sources()
    root, destination = Path(root).resolve(), Path(destination).absolute()
    if any(path.is_symlink() for path in (destination, *destination.parents)):
        raise ValueError("visualization output refuses symlink paths")
    if destination.exists():
        raise FileExistsError("preserving occupied visualization output; select a new directory")
    data = load_evidence(root, catalog)
    catalog_payload = read_regular(catalog, 128 * 1024)
    if hashlib.sha256(catalog_payload).hexdigest() != data["input_catalog_sha256"]:
        raise ValueError("visualization input catalog changed before export")
    destination.mkdir(parents=True, exist_ok=False)
    plots = write_plots(data, destination)

    def write(name, value):
        (destination / name).write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")

    write("evidence.json", data)
    (destination / "input-catalog.json").write_bytes(catalog_payload)
    for name, rows in (
        (
            "profiles.csv",
            [
                {
                    **row,
                    "required_capabilities": ";".join(row["required_capabilities"]),
                    "reasons": ";".join(row["reasons"]),
                }
                for row in data["profiles"]
            ],
        ),
        ("backend-metrics.csv", data["backend_rows"]),
    ):
        with (destination / name).open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    links = {
        key: quote(os.path.relpath(root / ref["path"], destination), safe="/")
        for key, ref in data["sources"].items()
    }
    profile_names = []
    if data["profiling"]["status"] == "completed":
        receipts = data["profiling"]["receipts"]
        for receipt in receipts:
            links["profile:" + receipt["label"]] = quote(
                os.path.relpath(root / receipt["reference"]["path"], destination), safe="/"
            )
        with (destination / "profiling-repetitions.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(
                stream,
                fieldnames=[
                    "label",
                    "workload",
                    "mode",
                    "repetition",
                    "iterations",
                    "wall_ns",
                    "process_cpu_ns",
                    "wall_ns_per_invocation",
                    "cpu_ns_per_invocation",
                ],
            )
            writer.writeheader()
            for receipt in receipts:
                for probe in receipt["probes"]:
                    for index, sample in enumerate(probe["samples"]):
                        writer.writerow(
                            {
                                "label": receipt["label"],
                                "workload": receipt["workload_identity"]["name"],
                                "mode": probe["mode"],
                                "repetition": index,
                                **sample,
                            }
                        )
        profile_names.append("profiling-repetitions.csv")
    (destination / "index.html").write_text(html_document(data, plots, destination, links))
    names = ["evidence.json", "input-catalog.json", "profiles.csv", "backend-metrics.csv", "index.html"]
    names.extend(profile_names)
    names.extend(filename for figure in plots["figures"] for filename in figure["files"])
    source_after = renderer_sources()
    manifest = {
        "schema_version": "active-computeference.visual-export.v1",
        "status": "completed" if source_before == source_after else "inconclusive",
        "renderer_source_stable": source_before == source_after,
        "static_figures": plots,
        "inputs": data["sources"],
        "input_catalog_sha256": data["input_catalog_sha256"],
        "profiling_inputs": [row["reference"] for row in data["profiling"].get("receipts", [])],
        "cohort": data["cohort"],
        "historical_execution_source_sha256": data["execution_source_sha256"],
        "qualified_profiles": data["qualified_profiles"],
        "whole_stack_qualified": data["full_stack_qualified"],
        "host_experiments_executed": False,
        "renderer_runtime": {
            "python": platform.python_version(),
            "implementation": platform.python_implementation(),
        },
        "renderer_sources": source_before,
        "renderer_sources_after": source_after,
        "outputs": {
            name: {
                "sha256": hashlib.sha256((destination / name).read_bytes()).hexdigest(),
                "bytes": (destination / name).stat().st_size,
            }
            for name in sorted(names)
        },
        "limitations": [
            "Historical cohorts are not current-source validation.",
            "Byte integrity does not establish measurement authenticity or scientific qualification.",
            "Required capabilities remain selected scope, not completion fractions.",
            "Static export requires the optional reports dependency; HTML/data remain available without it.",
        ],
    }
    write("manifest.json", manifest)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Render hash-bound retained evidence; no experiments run.")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(render_evidence(args.root, args.catalog, args.output), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
