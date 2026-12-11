"""Bounded evidence admission and small presentation models, independent of plotting."""

from __future__ import annotations

import csv
import hashlib
import io
import math
import re
from pathlib import Path, PurePosixPath

from ..files import read_project_regular, read_regular
from ..json_codec import loads

SHA = re.compile(r"[0-9a-f]{64}")
PROFILE_IDS = {f"H{i:02}" for i in range(1, 15)} | {f"S{i:02}" for i in range(1, 17)}


def _json(payload: bytes) -> dict:
    result = loads(payload)
    if not isinstance(result, dict):
        raise ValueError("evidence document must be an object")
    return result


def _bound(root: Path, item: dict, maximum: int = 32 * 1024 * 1024) -> bytes:
    name, expected = item["path"], item["sha256"]
    if not isinstance(name, str) or not isinstance(expected, str):
        raise ValueError("evidence path and SHA-256 must be strings")
    path = PurePosixPath(name)
    if (
        not isinstance(name, str)
        or path.is_absolute()
        or ".." in path.parts
        or not path.parts
        or not SHA.fullmatch(expected)
    ):
        raise ValueError("evidence reference requires a relative contained path and SHA-256")
    payload = read_project_regular(root, name, maximum)
    if hashlib.sha256(payload).hexdigest() != expected:
        raise ValueError(f"evidence hash mismatch: {name}")
    return payload


def _finite(value) -> float:
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
        raise ValueError("plot values must be finite numbers")
    return float(value)


def _leaves(value):
    if isinstance(value, list):
        return [leaf for item in value for leaf in _leaves(item)]
    return [_finite(value)]


def _backend_rows(document: dict) -> list[dict]:
    if document.get("source_stable") is not True:
        raise ValueError("native comparison source must be stable")
    families = {"beta_bernoulli", "gaussian_mean", "categorical_hmm", "linear_gaussian_ssm"}
    comparisons = document["comparison_reports"]
    if len(comparisons) != 4 or {item["family"] for item in comparisons} != families:
        raise ValueError("native comparison figure requires four declared shared families")
    rows = []
    for comparison in document["comparison_reports"]:
        for backend, agreement in comparison["agreements"].items():
            actual = comparison["results"][backend]
            if actual.get("executed") is not True or actual.get("used_backend") != backend:
                raise ValueError("backend identity cannot be substituted by a figure")
            for name, metric in agreement["metrics"].items():
                errors = _leaves(metric["absolute_error"])
                tolerances = _leaves(metric["tolerance"])
                if len(tolerances) == 1:
                    tolerances *= len(errors)
                if len(errors) != len(tolerances) or not errors or min(errors) < 0 or min(tolerances) <= 0:
                    raise ValueError("comparison components require positive matching tolerances")
                rows.append(
                    {
                        "family": comparison["family"],
                        "backend": backend,
                        "metric": name,
                        "maximum_ratio": max(e / t for e, t in zip(errors, tolerances, strict=True)),
                        "components": len(errors),
                        "method": agreement["method"],
                        "status": metric["status"],
                        "diagnostic_gate_passed": agreement["diagnostic_gate_passed"],
                        "algorithm": actual["algorithm"],
                        "unassessed_metrics": agreement.get("unassessed_metrics", []),
                    }
                )
    return rows


def _h09(root: Path, sources: dict, receipt: dict, figure_manifest: dict) -> dict:
    base = PurePosixPath(sources["h09_campaign"]["path"]).parent
    if receipt.get("source_stable") is not True:
        raise ValueError("H09 figures require stable retained source")
    calls = {}
    for call in receipt["calls"]:
        pair = {}
        for field in ("request", "response"):
            ref = call[field]
            raw = _bound(root, {"path": str(base / ref["path"]), "sha256": ref["sha256"]})
            pair[field] = _json(raw)
        calls[call["label"]] = pair
    if figure_manifest["campaign_receipt_sha256"] != sources["h09_campaign"]["sha256"]:
        raise ValueError("H09 derived data refer to a different campaign")
    group_bytes = _bound(root, sources["h09_groups"])
    if hashlib.sha256(group_bytes).hexdigest() != figure_manifest["outputs"]["groups.csv"]:
        raise ValueError("H09 CSV is not bound by the retained figure manifest")
    groups = []
    for row in csv.DictReader(io.StringIO(group_bytes.decode("utf-8"))):
        count, ones = int(row["observed"]), int(row["ones"])
        rate, control = float(row["observed_rate"]), float(row["controlled_invalid_probability"])
        if count <= 0 or not 0 <= ones <= count or rate != ones / count or not 0 <= control <= 1:
            raise ValueError("inconsistent retained H09 group count or rate")
        # Recheck each derivative against the hash-verified native response and request.
        native = calls[row["group"]]
        if len(native["response"]["batch"]["events"]) != count:
            raise ValueError("H09 CSV group count differs from native events")
        if native["request"]["parameters"]["configuration"]["invalid_descriptor_probability"] != control:
            raise ValueError("H09 controlled workload differs from native request")
        groups.append({**row, "observed": count, "ones": ones, "observed_rate": rate, "control": control})
    if sum(row["observed"] for row in groups) != receipt["native_syscall_count"]:
        raise ValueError("H09 total differs from the retained campaign")
    intervals = {}
    for label in ("validate-analytic", "heldout-analytic"):
        for group in calls[label]["response"]["data"]["groups"]:
            low, high = group["predictive_count_interval"]
            if not 0 <= low <= high <= group["observed"]:
                raise ValueError("retained predictive count interval is invalid")
            intervals[group["group"]] = [low / group["observed"], high / group["observed"]]
    return {
        "groups": groups,
        "predictive_rate_intervals": intervals,
        "predicted_rate": calls["fit-analytic"]["response"]["data"]["posterior"]["mean"],
        "fit_gates": figure_manifest["fit_gates"],
        "thresholds": figure_manifest["thresholds"],
        "outcomes": receipt["outcomes"],
        "native_calls": receipt["native_syscall_count"],
        "source_sha256": receipt["source_before"]["sha256"],
        "limitations": figure_manifest["limitations"],
        "verified_typed_calls": len(calls),
    }


def load_evidence(root: Path | str, catalog: Path | str) -> dict:
    """Validate pinned input bytes and build a small, JSON-safe presentation model.

    The caller supplies an explicit catalog. New files appearing under ``output``
    are never interpreted as evidence, and this function does not grant qualification.
    """
    root = Path(root).resolve()
    catalog_payload = read_regular(catalog, 128 * 1024)
    catalog = _json(catalog_payload)
    if catalog.get("schema_version") != "active-computeference.visual-inputs.v1":
        raise ValueError("unsupported visualization catalog")
    sources = catalog["sources"]
    required = {
        "readiness",
        "release",
        "capabilities",
        "backend",
        "h09_campaign",
        "h09_figures",
        "h09_groups",
    }
    if not required <= sources.keys():
        raise ValueError("visualization catalog is missing required evidence")
    documents = {name: _json(_bound(root, ref)) for name, ref in sources.items() if name != "h09_groups"}
    report, release, scope = (documents[name] for name in ("readiness", "release", "capabilities"))
    profiles, qualification = report["profiles"], report["qualification"]
    if (
        len(profiles) != 30
        or {p["profile_id"] for p in profiles} != PROFILE_IDS
        or set(scope["profiles"]) != PROFILE_IDS
    ):
        raise ValueError("visual evidence must retain all30 selected profiles")
    if set(scope["compositions"]) != {"storage", "request", "dma", "boot", "retry"}:
        raise ValueError("visual evidence must retain five selected compositions")
    for section in ("profiles", "compositions"):
        for identity, values in scope[section].items():
            if (
                not isinstance(values, list)
                or not values
                or len(set(values)) != len(values)
                or any(not isinstance(value, str) or not value.startswith(identity + ":") for value in values)
            ):
                raise ValueError("selected capability IDs must be unique and scoped")
    assessments = {p["profile_id"]: p for p in qualification["profiles"]}
    if len(qualification["profiles"]) != 30 or set(assessments) != PROFILE_IDS:
        raise ValueError("qualification assessment omits selected profiles")
    if (
        any(type(item["qualified"]) is not bool for item in assessments.values())
        or type(qualification["full_stack_qualified"]) is not bool
    ):
        raise ValueError("qualification decisions must be explicit booleans")
    qualified = sum(p["qualified"] is True for p in assessments.values())
    if (
        qualified != qualification["qualified_profiles"]
        or qualified != release["scope"]["qualified_profiles"]
    ):
        raise ValueError("qualification totals disagree across retained sources")
    if qualification["full_stack_qualified"] and qualified != 30:
        raise ValueError("whole-stack qualification contradicts profile decisions")
    profile_rows = [
        {
            "profile_id": p["profile_id"],
            "name": p["name"],
            "implementation": p["status"],
            "required_capabilities": scope["profiles"][p["profile_id"]],
            **{k: assessments[p["profile_id"]][k] for k in ("qualified", "probe_outcome", "reasons")},
        }
        for p in profiles
    ]
    profiling = {"status": "unavailable", "reason": "No pinned Python3.15 profiling receipt was supplied."}
    if "profiling_inventory" in documents:
        from .profiling import load_profile_inventory

        profiling = load_profile_inventory(root, documents["profiling_inventory"])
    return {
        "schema_version": "active-computeference.visual-evidence.v1",
        "input_catalog": catalog,
        "input_catalog_sha256": hashlib.sha256(catalog_payload).hexdigest(),
        "title": "Active_Computeference · retained evidence atlas",
        "cohort": catalog["cohort"],
        "assessment_at": report["generated_at"],
        "execution_source_sha256": release["source_sha256"],
        "sources": sources,
        "profiles": profile_rows,
        "compositions": scope["compositions"],
        "qualified_profiles": qualified,
        "full_stack_qualified": qualification["full_stack_qualified"],
        "software_validation": release["software_validation"],
        "backend_rows": _backend_rows(documents["backend"]),
        "h09": _h09(root, sources, documents["h09_campaign"], documents["h09_figures"]),
        "profiling": profiling,
        "nonclaims": report["nonclaims"],
    }
