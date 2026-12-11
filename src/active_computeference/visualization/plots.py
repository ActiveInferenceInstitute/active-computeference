"""Publication graphics; transforms of retained results, without fitting or execution."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

COLORS = {"rxinfer": "#0072B2", "numpyro": "#D55E00", "ink": "#172B3A", "muted": "#617180"}
PARTITIONS = {
    "fit": "#617180",
    "validation": "#0072B2",
    "held-out": "#009E73",
    "forward": "#8064A2",
    "changed context": "#D55E00",
}


def write_plots(data: dict, destination: Path) -> dict:
    """Produce deterministic PNG/PDF/SVG exports, or an explicit optional-dependency outcome."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return {
            "status": "unavailable",
            "reason": "Install the reports extra for static figures.",
            "figures": [],
        }
    matplotlib.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 11,
            "axes.titlesize": 14,
            "axes.labelsize": 11,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.labelcolor": COLORS["ink"],
            "text.color": COLORS["ink"],
            "xtick.color": COLORS["muted"],
            "ytick.color": COLORS["ink"],
            "axes.edgecolor": "#ABB5BD",
            "grid.color": "#DBE1E5",
            "pdf.fonttype": 42,
            "svg.fonttype": "none",
            "svg.hashsalt": "computeference-retained-v1",
        }
    )
    figures = []

    def save(figure, name, caption, scope):
        try:
            files = []
            for extension in ("png", "pdf", "svg"):
                filename = f"{name}.{extension}"
                metadata = {"Creator": "Active_Computeference retained evidence renderer"}
                if extension == "pdf":
                    stamp = datetime(2000, 1, 1, tzinfo=timezone.utc)
                    metadata.update(CreationDate=stamp, ModDate=stamp)
                elif extension == "svg":
                    metadata["Date"] = "2000-01-01T00:00:00Z"
                figure.savefig(destination / filename, dpi=180, metadata=metadata)
                files.append(filename)
            figures.append({"name": name, "caption": caption, "scope": scope, "files": files})
        finally:
            plt.close(figure)

    figure, axes = plt.subplots(1, 2, figsize=(14, 10.5), layout="constrained", sharex=True)
    for axis, prefix, title in zip(
        axes, ("H", "S"), ("Hardware and operating system", "Software, network and distributed"), strict=True
    ):
        rows = [row for row in data["profiles"] if row["profile_id"].startswith(prefix)]
        y = list(range(len(rows)))
        sizes = [len(row["required_capabilities"]) for row in rows]
        axis.barh(y, sizes, height=0.6, color="#DFE8EE", edgecolor="#93A8B6")
        for index, row in enumerate(rows):
            axis.text(sizes[index] + 0.12, index, str(sizes[index]), va="center", fontsize=10)
            symbol = "●" if row["qualified"] else "○"
            axis.text(-0.35, index, symbol, va="center", ha="center", color=COLORS["ink"], fontsize=14)
        axis.set_yticks(y, [f"{row['profile_id']}  {row['name']}" for row in rows], fontsize=10)
        axis.invert_yaxis()
        axis.set(title=title, xlabel="Selected capability obligations (count)", xlim=(-0.6, max(sizes) + 0.8))
        axis.set_xticks(range(0, max(sizes) + 1, 2))
        axis.grid(axis="x", alpha=0.6)
        axis.set_axisbelow(True)
    figure.suptitle(
        f"Selected breadth and qualification · {data['qualified_profiles']}/30 profiles qualified",
        fontsize=18,
    )
    save(
        figure,
        "profile-evidence-matrix",
        "Bars count required capabilities; hollow circles mean unqualified. These counts are scope, not completion fractions. Historical bounded probe outcomes are available in the dashboard table.",
        "Thirty selected virtual/emulated profiles; physical behavior excluded.",
    )

    families = list(dict.fromkeys(row["family"] for row in data["backend_rows"]))
    figure, axes = plt.subplots(2, 2, figsize=(12.5, 9), layout="constrained", squeeze=False)
    for axis, family in zip(axes.flat, families, strict=True):
        rows = [row for row in data["backend_rows"] if row["family"] == family]
        labels = list(dict.fromkeys(row["metric"] for row in rows))
        for backend, offset, marker in (("rxinfer", -0.14, "o"), ("numpyro", 0.14, "s")):
            subset = [row for row in rows if row["backend"] == backend]
            axis.scatter(
                [r["maximum_ratio"] for r in subset],
                [labels.index(r["metric"]) + offset for r in subset],
                label=backend,
                marker=marker,
                s=38,
                color=COLORS[backend],
                zorder=3,
            )
        axis.axvline(1, color=COLORS["ink"], linestyle="--", linewidth=1, label="Declared limit")
        axis.set_xscale("symlog", linthresh=1e-7)
        axis.set_xlim(-2e-8, max(1.3, max(row["maximum_ratio"] for row in data["backend_rows"]) * 1.2))
        axis.set(xlabel="Maximum component |error| / declared tolerance", title=family.replace("_", " "))
        axis.set_yticks(range(len(labels)), labels, fontsize=10)
        axis.invert_yaxis()
        axis.grid(axis="x", alpha=0.6)
    handles, labels = axes[0, 0].get_legend_handles_labels()
    figure.legend(handles, labels, loc="outside lower center", ncol=3, fontsize=10, frameon=False)
    figure.suptitle("Native backend agreement with independent mathematical references", fontsize=17)
    save(
        figure,
        "backend-reference-agreement",
        "Recorded zero remains zero. Each point is a maximum over one retained metric's components. NumPyro sampling limits use recorded Monte Carlo uncertainty; exact limits use absolute tolerance. Unassessed metrics stay listed in evidence.json.",
        "Four historical VM comparison requests; numerical agreement does not qualify a layer.",
    )

    h09 = data["h09"]
    figure, axis = plt.subplots(figsize=(12.5, 6), layout="constrained")
    seen = set()
    for index, row in enumerate(h09["groups"]):
        partition = row["partition"]
        interval = h09["predictive_rate_intervals"].get(row["group"])
        if interval:
            axis.vlines(index, *interval, color="#90A4B2", linewidth=8, alpha=0.5, zorder=1)
        axis.scatter(
            index,
            row["observed_rate"],
            s=65,
            color=PARTITIONS[partition],
            edgecolor="white",
            linewidth=0.7,
            label=partition if partition not in seen else None,
            zorder=3,
        )
        axis.scatter(index, row["control"], s=65, marker="_", color=COLORS["ink"], zorder=4)
        axis.annotate(
            f"{row['ones']}/{row['observed']}",
            (index, row["observed_rate"]),
            xytext=(0, 10),
            textcoords="offset points",
            ha="center",
            fontsize=10,
        )
        seen.add(partition)
    axis.axhline(
        h09["predicted_rate"], color="#617180", linestyle="--", linewidth=1.1, label="Frozen training mean"
    )
    axis.set_xticks(
        range(len(h09["groups"])), [row["group"].replace("-", "\n", 1) for row in h09["groups"]], fontsize=10
    )
    axis.set(
        ylim=(0, 1),
        ylabel="Read/EBADF incidence (fraction)",
        xlabel="Disjoint retained collection groups",
        title=f"H09 controlled workload · {h09['native_calls']:,} actual libc.read calls",
    )
    axis.grid(axis="y", alpha=0.6)
    axis.legend(ncol=3, loc="upper left", fontsize=10)
    save(
        figure,
        "h09-retained-groups",
        "Dots are retained rates; short black marks are controlled invalid-descriptor probabilities. Wide vertical bars show previously computed predictive intervals for validation/held-out groups only. The changed configuration makes the frozen fit stale; it is not a diagnosed spontaneous fault.",
        "Controlled read/EBADF subset only; no whole-H09 or physical timing qualification.",
    )
    from .profile_plots import write_profile_plots

    write_profile_plots(data["profiling"], plt, save)
    return {"status": "completed", "matplotlib": matplotlib.__version__, "figures": figures}
