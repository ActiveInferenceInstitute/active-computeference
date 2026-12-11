"""Scoped profiling figures from observed repetitions and attribution counts only."""

from __future__ import annotations

import hashlib
import re
import textwrap


def write_profile_plots(profiling: dict, plt, save) -> None:
    if profiling["status"] != "completed":
        return
    receipts = profiling["receipts"]
    figure, axis = plt.subplots(figsize=(12.5, max(3.5, 1.15 * len(receipts))), layout="constrained")
    labels = []
    legend_labels = set()
    all_times = []
    for index, receipt in enumerate(receipts):
        baseline = next((probe for probe in receipt["probes"] if probe["mode"] == "baseline"), None)
        labels.append(receipt["label"])
        if not baseline or not baseline["samples"]:
            axis.text(0.05, index, "Baseline unavailable", va="center")
            continue
        for field, offset, color, shape, label in (
            ("wall_ns_per_invocation", -0.12, "#0072B2", "o", "Wall time"),
            ("cpu_ns_per_invocation", 0.12, "#D55E00", "s", "Process CPU time"),
        ):
            values = [row[field] / 1000 for row in baseline["samples"]]
            all_times.extend(values)
            axis.plot([min(values), max(values)], [index + offset] * 2, color=color, linewidth=1)
            axis.scatter(
                values,
                [index + offset] * len(values),
                marker=shape,
                color=color,
                alpha=0.8,
                s=34,
                label=label if label not in legend_labels else None,
                zorder=3,
            )
            legend_labels.add(label)
    axis.set_yticks(range(len(receipts)), labels, fontsize=10)
    axis.invert_yaxis()
    axis.set(
        xlabel="Unprofiled time per workload invocation (μs; symmetric log scale)",
        title="Python3.15 · observed baseline repetitions",
    )
    axis.set_xscale("symlog", linthresh=1)
    if all_times:
        axis.set_xlim(min(all_times) * 0.8, max(all_times) * 1.1 if max(all_times) > 0 else 1)
    axis.grid(axis="x", alpha=0.5)
    if legend_labels:
        axis.legend(loc="best", fontsize=10)
    save(
        figure,
        "runtime315-baselines",
        "Every dot is one retained unprofiled repetition; joining segments span the observed range. Repetitions within each baseline share one process after one untimed warmup. Workloads have different meanings and configurations; no cross-workload speed ranking or confidence interval is claimed.",
        "VM CPython3.15, exact source/runtime/context per receipt; no before/after comparison.",
    )

    grouped = {}
    for receipt in receipts:
        grouped.setdefault(receipt["workload_identity"]["name"], []).append(receipt)
    for workload, cohort in grouped.items():
        _attribution(workload, cohort, plt, save)


def _attribution(workload, receipts, plt, save):
    figure, axes = plt.subplots(
        len(receipts), 3, figsize=(16, max(4, 3.8 * len(receipts))), layout="constrained", squeeze=False
    )
    for index, receipt in enumerate(receipts):
        probes = {probe["mode"]: probe for probe in receipt["probes"]}
        for column, mode in enumerate(("trace", "wall", "cpu")):
            axis = axes[index, column]
            probe = probes.get(mode, {})
            if mode == "trace":
                rows = (probe.get("trace") or {}).get("rows", [])[:5]
                values = [row["self_seconds"] * 1000 for row in rows]
                xlabel = "Traced self time (ms; instrumented process)"
                note = f"{receipt['measurement_contract']['iterations']} declared invocations"
            else:
                sampling = probe.get("sampling") or {}
                rows = sampling.get("frames", [])[:5]
                values = [row["self_samples"] for row in rows]
                xlabel = "Observed self-attributed samples (count)"
                note = (
                    f"{sampling['samples_total']} total observed samples"
                    if "samples_total" in sampling
                    else "No admitted sample count"
                )
            if rows:
                axis.barh(
                    range(len(rows)),
                    values,
                    color={"trace": "#617180", "wall": "#0072B2", "cpu": "#D55E00"}[mode],
                    height=0.6,
                )
                names = [f"{n + 1}. {row['function'][:26]} :{row['line']}" for n, row in enumerate(rows)]
                axis.set_yticks(range(len(rows)), names, fontsize=9)
                axis.invert_yaxis()
                axis.set_xlim(left=0)
            else:
                if mode == "trace":
                    missing = "No retained tracing rows"
                elif "samples_total" not in (probe.get("sampling") or {}):
                    missing = "No admitted sample count"
                elif probe["sampling"]["samples_total"] == 0:
                    missing = "Zero observed samples; attribution unavailable"
                else:
                    missing = "No retained attribution rows"
                axis.text(
                    0.5,
                    0.5,
                    missing,
                    transform=axis.transAxes,
                    ha="center",
                    wrap=True,
                )
                axis.set_xticks([])
                axis.set_yticks([])
            axis.set(
                title=textwrap.fill(f"{receipt['label']} · {mode}", width=32) + f"\n{note}", xlabel=xlabel
            )
            axis.title.set_fontsize(12)
            axis.grid(axis="x", alpha=0.5)
            axis.set_axisbelow(True)
    figure.suptitle(f"Python3.15 attribution · {workload}", fontsize=17)
    slug = re.sub(r"[^a-z0-9]+", "-", workload.lower()).strip("-")[:80]
    short_hash = hashlib.sha256(workload.encode()).hexdigest()[:8]
    save(
        figure,
        f"runtime315-attribution-{slug}-{short_hash}",
        "Five retained rows per probe. Trace bars are profiler self durations; sampling bars are observed stack attribution counts. Sampling includes imports/warmup and excludes non-Python workers. Labels shorten function names; complete file/function/line identities and rows remain in evidence.json. Synthetic <native> attribution is not C-stack unwinding, and counts do not establish achieved Hz.",
        "Top-five attribution rows only, separately instrumented processes; missing probes stay unavailable. Cohorts remain bound to their individual source/context identities.",
    )
