"""Accessible profiling tables; all receipt-derived strings are escaped."""

import json
from html import escape


def profile_html(profiling: dict, source_links: dict) -> str:
    def e(value):
        return escape(str(value), quote=True)

    body = "<p>Retained CPython3.15 measurements from exact VM source/runtime contexts. No improvement claim or before/after comparison is inferred from these receipts.</p>"
    body += '<div class="table-scroll"><table><caption>Unprofiled baseline and Python allocation measurements</caption><thead><tr><th>Receipt / workload</th><th>Baseline median</th><th>Observed range</th><th>Repetitions</th><th>Traced Python peak</th></tr></thead><tbody>'
    for row in profiling["receipts"]:
        summary = row["unprofiled_summary"]
        memory = next((probe["memory"] for probe in row["probes"] if probe["memory"]), None)
        body += (
            '<tr><td><a href="'
            + e(source_links["profile:" + row["label"]])
            + '">'
            + e(row["label"])
            + "</a><br>"
            + e(row["workload_identity"]["name"])
            + "</td>"
        )
        if summary:
            body += f'<td class="num">{summary["median"] / 1000:,.3f} μs</td><td class="num">{summary["minimum"] / 1000:,.3f}–{summary["maximum"] / 1000:,.3f} μs</td><td class="num">{summary["repetitions"]}</td>'
        else:
            body += '<td colspan="3">Unavailable</td>'
        peak = f"{memory['peak_bytes'] / 2**20:,.3f} MiB" if memory else "Unavailable"
        note = row["reference"].get(
            "memory_scope_note",
            "Allocation-window scope follows the retained receipt; workload-only comparison is unassessed.",
        )
        body += '<td class="num">' + e(peak) + '<br><span class="quiet">' + e(note) + "</span></td></tr>"
    body += '</tbody></table></div><p class="quiet">Ranges span retained repetitions, without population confidence intervals. Tracemalloc accounts for Python allocation traces; RSS/native allocations remain unassessed. Fresh probe processes and observer overhead prevent treating instrumented durations as unprofiled latency.</p>'
    for row in profiling["receipts"]:
        body += "<details><summary>" + e(row["label"]) + " · identities and probe outcomes</summary>"
        scope_notes = row["reference"].get("scope_notes", [])
        if scope_notes:
            body += '<p class="scope">' + e(" ".join(scope_notes)) + "</p>"
        body += (
            "<p>CPython "
            + e(row["runtime_identity"]["version"])
            + "; workload status: "
            + e(row["status"])
            + ". Run <code>"
            + e(row["run_id"])
            + "</code>.<br>Source <code>"
            + e(row["source_sha256"])
            + "</code>.<br>Executable <code>"
            + e(row["runtime_identity"]["executable_sha256"])
            + "</code>.<br>Context <code>"
            + e(row["context_sha256"])
            + "</code>.</p>"
        )
        body += "<table><thead><tr><th>Probe</th><th>Outcome</th><th>Samples</th><th>Scope / raw artifact</th></tr></thead><tbody>"
        for probe in row["probes"]:
            sampling = probe["sampling"] or {}
            sample_count = (
                str(sampling["samples_total"]) + " observed stack samples"
                if sampling
                else str(len(probe["samples"])) + " workload timing repetitions"
            )
            detail = (
                probe.get("reason")
                or probe.get("raw_artifact")
                or "See the retained measurement in evidence.json"
            )
            body += (
                "<tr><td>"
                + e(probe["mode"])
                + "</td><td>"
                + e(probe["status"])
                + "</td><td>"
                + e(sample_count)
                + "</td><td><code>"
                + e(detail)
                + "</code></td></tr>"
            )
        body += (
            "</tbody></table><h3>Measurement contract and workload identity</h3><pre>"
            + e(
                json.dumps(
                    {
                        "contract": row["measurement_contract"],
                        "workload": row["workload_identity"],
                        "context": row["context_identity"],
                    },
                    indent=2,
                    allow_nan=False,
                )
            )
            + "</pre></details>"
        )
    body += (
        "<p>"
        + e(" ".join(profiling["limits"]))
        + '</p><p><a href="profiling-repetitions.csv">All retained timing repetitions (CSV)</a></p>'
    )
    return body
