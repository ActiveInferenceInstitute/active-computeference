"""Source-bound native backend comparisons against independent analytic references."""

from __future__ import annotations

import hashlib
import json
import math
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from ..evidence_references import MAX_REFERENCES, ReferenceSet
from . import infer
from .models import AdmissionError, bounded_integer, prepare
from .precision import comparison_contract, comparison_reasons, numeric_floor

EXACT_TOLERANCE = 1e-9
MONTE_CARLO_MULTIPLIER = 5.0


def _comparison_references(results):
    """Close explicit result custody links without searching arbitrary hashes."""
    merged = {"artifacts": [], "files": []}
    seen = {key: set() for key in merged}
    for result in results.values():
        declared = ReferenceSet.model_validate(result.get("evidence_references", {})).model_dump()
        for kind in merged:
            for reference in declared[kind]:
                identity = tuple(reference.items())
                if identity not in seen[kind]:
                    seen[kind].add(identity)
                    merged[kind].append(reference)
    if len(merged["artifacts"]) + len(merged["files"]) > MAX_REFERENCES:
        raise ValueError("artifact reference limit exceeded")
    return ReferenceSet.model_validate(merged).model_dump()


def _source_binding() -> dict[str, str]:
    directory = Path(__file__).resolve().parent
    sources = {"inference/" + path.name: path for path in directory.glob("*.py")}
    sources.update(
        {
            name: directory.parent / name
            for name in ("json_codec.py", "files.py", "evidence_references.py", "store.py")
        }
    )
    project = Path(os.environ.get("AC_RXINFER_PROJECT", directory.parents[2] / "backends/rxinfer"))
    if not project.is_dir():
        project = directory.parent / "resources/backends/rxinfer"
    sources.update(
        {"rxinfer/" + path.name: path for path in project.glob("*") if path.suffix in {".jl", ".toml"}}
    )
    return {
        name: hashlib.sha256(path.read_bytes()).hexdigest()
        for name, path in sorted(sources.items())
        if path.is_file()
    }


def _numeric_agreement(expected: Any, observed: Any, *, tolerance: Any = EXACT_TOLERANCE) -> dict[str, Any]:
    """Compare numeric values without interpreting them as execution evidence."""
    if expected is None or observed is None or tolerance is None:
        return {"status": "unsupported", "reason": "required numeric value or uncertainty is unavailable"}

    def contains_null(value):
        return value is None or isinstance(value, list) and any(contains_null(item) for item in value)

    if contains_null(expected) or contains_null(observed):
        return {
            "status": "unsupported",
            "reason": "float64 projection has an unavailable cell; canonical HMM centered log weights require their own admitted comparison",
        }
    def numeric_cells(value):
        # Check cells before NumPy coercion can erase Boolean/string identity.
        # Keep real numeric ndarray controls supported alongside JSON numbers.
        if isinstance(value, np.ndarray):
            if value.dtype.kind in "iuf":
                return True
            return value.dtype.kind == "O" and all(numeric_cells(item) for item in value.flat)
        if isinstance(value, (list, tuple)):
            return all(numeric_cells(item) for item in value)
        return isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(
            value, (bool, np.bool_)
        )

    if not all(numeric_cells(value) for value in (expected, observed, tolerance)):
        return {"status": "unsupported", "reason": "metric or uncertainty has a nonnumeric cell"}
    try:
        reference = np.asarray(expected, dtype=np.float64)
        actual = np.asarray(observed, dtype=np.float64)
        bound = np.asarray(tolerance, dtype=np.float64)
    except (ValueError, TypeError, OverflowError):
        return {"status": "unsupported", "reason": "metric is not numeric"}
    if reference.shape != actual.shape:
        return {"status": "failed", "reason": "metric shape mismatch"}
    if not (np.isfinite(reference).all() and np.isfinite(actual).all() and np.isfinite(bound).all()):
        return {"status": "unsupported", "reason": "metric or uncertainty is non-finite"}
    if np.any(bound < 0):
        return {"status": "unsupported", "reason": "uncertainty must be nonnegative"}
    if bound.shape not in ((), reference.shape):
        return {"status": "unsupported", "reason": "uncertainty shape mismatch"}
    with np.errstate(over="ignore"):
        error = np.abs(actual - reference)
    passed = bool(np.all(error <= bound))
    result = {
        "status": "passed" if passed else "failed",
        "reference": reference.tolist(),
        "observed": actual.tolist(),
        "absolute_error": np.where(np.isfinite(error), error, None).tolist(),
        "tolerance": bound.tolist(),
    }
    if not np.isfinite(error).all():
        result["error_range_exceeded"] = (~np.isfinite(error)).tolist()
        result["reason"] = "finite metrics differ beyond the float64 absolute-error range"
    return result


def _exact_metrics(family: str) -> tuple[str, ...]:
    return {
        "beta_bernoulli": ("alpha", "beta", "mean", "variance", "predictive_probability", "log_evidence"),
        "gaussian_mean": ("mean", "variance", "predictive_mean", "predictive_variance", "log_evidence"),
        "categorical_hmm": ("filtered", "smoothed", "next_state", "next_observation", "log_evidence"),
        "linear_gaussian_ssm": (
            "filtered_mean",
            "filtered_variance",
            "smoothed_mean",
            "smoothed_variance",
            "next_mean",
            "next_variance",
            "log_evidence",
        ),
    }[family]


def _agreement(family: str, reference: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    reference_status, result_status = reference.get("status"), result.get("status")
    used_backend = result.get("used_backend")
    native_executed = (
        result.get("executed") is True and isinstance(used_backend, str) and used_backend in {"rxinfer", "numpyro"}
    )
    if family == "categorical_hmm":
        if result_status == "unavailable":
            return {"status": "not_assessed", "reason": "native backend is unavailable", "metrics": {}}
        if result_status == "impossible_evidence" and result.get("executed") is False:
            return {
                "status": "not_assessed",
                "reason": "model admission found impossible evidence before native execution",
                "metrics": {},
            }
        if native_executed and {reference_status, result_status} == {"completed", "impossible_evidence"}:
            return {
                "status": "failed",
                "reason": "analytic and native executions disagree on observation support",
                "metrics": {},
            }
        if native_executed and reference_status == result_status == "impossible_evidence":
            return {
                "status": "not_assessed",
                "reason": "impossible evidence leaves no conditional posterior to compare",
                "metrics": {},
            }
    if reference_status != "completed" or result_status != "completed":
        return {"status": "not_assessed", "reason": "both computations must complete", "metrics": {}}
    if not native_executed:
        return {"status": "not_assessed", "reason": "native execution identity is unavailable", "metrics": {}}
    if family == "contextual_beta_bernoulli":
        expected_factors, factors = reference.get("context_results", []), result.get("context_results", [])
        if not expected_factors or len(expected_factors) != len(factors):
            return {"status": "failed", "reason": "context inventory differs", "metrics": {}}
        contexts = [
            _agreement("beta_bernoulli", a, b) for a, b in zip(expected_factors, factors, strict=True)
        ]
        statuses = {row["status"] for row in contexts}
        return {
            "status": "passed"
            if statuses == {"passed"}
            else "failed"
            if "failed" in statuses
            else "not_assessed",
            "method": "every conditional factor independently compared",
            "contexts": contexts,
            "metrics": {str(i): row["metrics"] for i, row in enumerate(contexts)},
        }
    precision_errors = comparison_reasons(family, reference, result)
    if precision_errors:
        return {
            "status": "not_assessed",
            "reason": "numeric_precision_unsupported: " + "; ".join(precision_errors),
            "error": {"code": "numeric_precision_unsupported"},
            "metrics": {},
        }
    posterior, expected, diagnostics = result["posterior"], reference["posterior"], result["diagnostics"]
    metrics = {}
    sampling = result.get("algorithm") == "numpyro_nuts_v1"
    if sampling:
        compared_fields = (
            ("smoothed_mean", "smoothed_variance")
            if family == "linear_gaussian_ssm"
            else ("mean", "variance")
        )
        stats = diagnostics.get("sampling_diagnostics", {})
        if family == "linear_gaussian_ssm":
            variables = [(f"x_{t}", t) for t in range(len(expected["smoothed_mean"]))]
        else:
            variables = [("theta" if family == "beta_bernoulli" else "mu", None)]
        for name, index in variables:
            diagnostic = stats.get(name, {})
            for moment in ("mean", "variance"):
                key = moment if index is None else "smoothed_" + moment
                exact_value = expected[key] if index is None else expected[key][index]
                values = posterior.get(key)
                actual_value = (
                    values
                    if index is None
                    else (values[index] if isinstance(values, list) and len(values) > index else None)
                )
                mcse = diagnostic.get("mcse_" + moment)
                tolerance = None
                if (
                    isinstance(mcse, (int, float))
                    and not isinstance(mcse, bool)
                    and math.isfinite(mcse)
                    and mcse >= 0
                ):
                    tolerance = MONTE_CARLO_MULTIPLIER * mcse + numeric_floor(exact_value)
                metrics[f"{name}.{moment}"] = _numeric_agreement(
                    exact_value, actual_value, tolerance=tolerance
                )
        gate = diagnostics.get("diagnostic_gate_passed") is True
    else:
        compared_fields = _exact_metrics(family)
        for key in compared_fields:
            metrics[key] = _numeric_agreement(
                expected.get(key), posterior.get(key), tolerance=numeric_floor(expected.get(key))
            )
        gate = diagnostics.get("exact") is True
    statuses = {metric["status"] for metric in metrics.values()}
    status = (
        "failed"
        if "failed" in statuses or not gate
        else ("not_assessed" if not metrics or "unsupported" in statuses else "passed")
    )
    return {
        "status": status,
        "method": "five_mcse_plus_scale_capped_absolute_tolerance_v2"
        if sampling
        else "scale_capped_absolute_tolerance_v2",
        "comparison_contract": comparison_contract(),
        "diagnostic_gate_passed": gate,
        "metrics": metrics,
        "compared_posterior_fields": list(compared_fields),
        "unassessed_metrics": sorted((set(expected) | set(posterior)) - set(compared_fields)),
    }


def compare_backends(
    family: str,
    parameters: Mapping[str, Any],
    data: Any,
    backends: Sequence[str] = ("analytic", "rxinfer", "numpyro"),
    seed: int = 0,
    config: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Execute requested engines and compare supported numerical quantities explicitly.

    The analytic reference must be requested. Duplicate or unknown engine identities
    are invalid. Configuration maps each requested engine to its own options. Native
    execution is admitted independently by ``infer`` and remains VM-only. A completed
    computation and a passed numerical comparison are different result fields.
    """
    if (
        not isinstance(backends, (list, tuple))
        or not 1 <= len(backends) <= 3
        or any(
            not isinstance(name, str) or name not in {"analytic", "rxinfer", "numpyro"} for name in backends
        )
        or len(set(backends)) != len(backends)
        or "analytic" not in backends
    ):
        raise AdmissionError("request 1 to 3 unique known backends including the analytic reference")
    seed = bounded_integer(seed, "seed", 0, 2**32 - 1)
    model = prepare(family, parameters, data)
    if config is None:
        config = {}
    if not isinstance(config, Mapping) or set(config) - set(backends):
        raise AdmissionError("configuration must map only requested backends to option objects")
    if any(not isinstance(options, Mapping) for options in config.values()):
        raise AdmissionError("each backend configuration must be an option object")
    if config.get("analytic"):
        raise AdmissionError("analytic inference does not accept options")
    config = {name: dict(options) for name, options in config.items()}
    request = {**model, "seed": seed, "backends": list(backends), "configuration": config}
    try:
        request_bytes = json.dumps(request, sort_keys=True, allow_nan=False).encode()
    except (TypeError, ValueError, OverflowError) as error:
        raise AdmissionError("comparison configuration must contain finite JSON values") from error
    before = _source_binding()
    results = {
        name: infer(
            model["family"],
            model["parameters"],
            model["observations"],
            backend=name,
            seed=seed,
            **dict(config.get(name, {})),
        )
        for name in backends
    }
    after = _source_binding()
    stable = before == after
    agreements = {
        name: _agreement(model["family"], results["analytic"], result)
        for name, result in results.items()
        if name != "analytic"
    }
    execution_completed = all(result["status"] == "completed" for result in results.values())
    agreement_statuses = {row["status"] for row in agreements.values()}
    numerical = (
        "failed"
        if "failed" in agreement_statuses
        else ("passed" if agreements and agreement_statuses == {"passed"} else "not_assessed")
    )
    return {
        "status": "completed" if execution_completed and stable else "inconclusive",
        "execution_status": "completed" if execution_completed else "incomplete",
        "numerical_agreement": numerical if stable else "not_assessed",
        "qualification_status": "passed" if numerical == "passed" and stable else "not_qualified",
        "family": model["family"],
        "seed": seed,
        "reference_backend": "analytic",
        "results": results,
        "evidence_references": _comparison_references(results),
        "agreements": agreements,
        "request_sha256": hashlib.sha256(request_bytes).hexdigest(),
        "source_stable": stable,
        "source_sha256_before": before,
        "source_sha256_after": after,
        "physical_calibration": False,
        "entire_stack_qualification": False,
        "scope": "only admitted numerical metrics, model family, input and backend configurations in this comparison",
    }
