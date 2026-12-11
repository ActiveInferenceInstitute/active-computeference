"""Generated reports derive claims from retained receipts, never from file presence."""

import json
from html import escape
from pathlib import Path

from .store import Store, now


def build_report(store: Store, output: Path | str | None = None) -> dict:
    from .stack import list_profiles, qualify

    runs = store.runs(1000)
    latest = {}
    for run in runs:
        result = run.get("result") or {}
        candidates = (
            result.get("profiles", [])
            if isinstance(result.get("profiles"), list)
            else [result.get("native_receipt", result)]
        )
        for candidate in candidates:
            identity = candidate.get("profile_id")
            if (
                identity
                and identity not in latest
                and candidate.get("profile_sha256")
                and candidate.get("receipt_sha256")
                and candidate.get("outcome")
            ):
                latest[identity] = candidate
    for retained in store.records("NativeProbeReceipt", 1000):
        candidate = retained["record"]
        identity = candidate.get("profile_id")
        if identity and identity not in latest and candidate.get("receipt_sha256"):
            latest[identity] = candidate
    probe_qualification = qualify(list(latest.values()))
    qualification = probe_qualification
    from .provenance import source_identity

    current_source = source_identity()["sha256"]
    assessments = [
        run["result"]
        for run in runs
        if run["operation"] == "qualify-evidence"
        and run.get("result")
        and run["result"].get("source_stable") is True
        and run["result"].get("source_after", {}).get("sha256") == current_source
    ]
    if assessments:
        qualification = assessments[0]
    cohort_assessments = [
        row
        for row in store.records("NativeCohortAssessment", 1000)
        if row["record"].get("source_before") == row["record"].get("source_after")
        and row["record"].get("source_after", {}).get("sha256") == current_source
    ]
    current_cohort = cohort_assessments[0] if cohort_assessments else None
    if current_cohort is not None:
        body = current_cohort["record"]
        qualification = {
            **body["scientific_assessment"],
            "full_stack_qualified": body["full_stack_qualified"],
            "outcome": body["outcome"],
            "coverage": body["coverage"],
            "cohort_assessment_record_id": current_cohort["id"],
            "global_reasons": body["global_reasons"],
        }
    destination = Path(output) if output else Path.cwd() / "output/reports"
    from .figures import write_figures

    figures = write_figures(store, destination / "figures")
    report = {
        "schema_version": "1.0.0",
        "generated_at": now(),
        "profiles": list_profiles(),
        "qualification": qualification,
        "probe_qualification": probe_qualification,
        "runs": runs,
        "figures": figures,
        "native_receipts": list(latest.values()),
        "native_cohort_assessment": current_cohort,
        "nonclaims": [
            "no physical hardware qualification",
            "source/schema/test presence is not calibration",
            "backend agreement does not establish whole-stack validity",
        ],
    }
    variables = {
        "REQUIRED_PROFILES": len(report["profiles"]),
        "RETAINED_RUNS": len(runs),
        "QUALIFIED_PROFILES": qualification["qualified_profiles"],
        "WHOLE_STACK_QUALIFIED": qualification["full_stack_qualified"],
        "RETAINED_PROFILE_RECEIPTS": len(latest),
        "RETAINED_PROBE_PASSES": sum(item.get("outcome") == "passed" for item in latest.values()),
        "CURRENT_SOURCE_COHORT_ASSESSMENTS": len(cohort_assessments),
        "CURRENT_SOURCE_COVERAGE_PASSED": qualification.get("coverage", {}).get("outcome") == "passed",
    }
    inference_receipts = store.records("NativeInferenceReceipt", 1000)
    variables["RETAINED_NATIVE_INFERENCE_CALLS"] = sum(
        item["record"].get("native_execution_count", 0) for item in inference_receipts
    )
    report["historical_inference_receipts"] = inference_receipts
    report["manuscript_variables"] = variables
    artifact = store.publish(report)
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "manuscript_variables.json").write_text(json.dumps(variables, indent=2))
    (destination / "readiness.json").write_text(json.dumps(report, indent=2, allow_nan=False))
    rows = "".join(
        "<tr><td>"
        + escape(str(run["operation"]))
        + "</td><td>"
        + escape(str(run["state"]))
        + "</td><td>"
        + escape(str(run["id"]))
        + "</td></tr>"
        for run in runs
    )
    body = (
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Active Computeference evidence</title>'
    )
    body += "<style>body{font:16px system-ui;max-width:1100px;margin:3em auto;padding:1em}td,th{padding:.6em;text-align:left;border-bottom:1px solid #ccc}pre{white-space:pre-wrap}</style>"
    body += "<h1>Active_Computeference</h1><p>Evidence-scoped readiness; physical hardware qualification is excluded.</p>"
    body += "<h2>Whole-stack gate</h2><pre>" + escape(json.dumps(qualification, indent=2)) + "</pre>"
    body += "<h2>Profile receipts</h2><p>Probe outcomes describe retained executions. Current-source admission, calibration and composition are assessed separately above.</p><table><tr><th>Profile</th><th>Probe</th><th>Qualified</th></tr>"
    for item in probe_qualification["profiles"]:
        body += (
            "<tr><td>"
            + escape(item["profile_id"])
            + "</td><td>"
            + escape(item["probe_outcome"])
            + "</td><td>"
            + str(item["qualified"])
            + "</td></tr>"
        )
    body += "</table>"
    body += (
        "<h2>Retained runs</h2><table><tr><th>Operation</th><th>Outcome</th><th>Run</th></tr>"
        + rows
        + "</table></html>"
    )
    (destination / "index.html").write_text(body)
    return {
        "status": "completed",
        "artifact": artifact,
        "report": str(destination / "index.html"),
        "qualification": qualification,
    }
