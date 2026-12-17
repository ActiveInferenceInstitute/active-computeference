"""Backend-independent inference with explicit execution identities and no substitution.

The public functions perform mathematical computation only. Empirical experiments and
native backend qualification belong in the project's dedicated VM lab.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from .json_protocol import loads as native_json
from .models import UNIT_MASS_TOLERANCE, AdmissionError, bounded_integer, has_hmm_support, prepare
from .precision import NumericPrecisionError, posterior_reasons

PROTOCOL_VERSION = "active-computeference.inference.v1"
MAX_RESPONSE_BYTES = 16 * 1024 * 1024


def _digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _failure(status: str, code: str, message: str, *, executed: bool = False) -> dict[str, Any]:
    return {
        "status": status,
        "executed": executed,
        "used_backend": None,
        "algorithm": None,
        "posterior": None,
        "diagnostics": {},
        "error": {"code": code, "message": message[:4000]},
    }


def _rxinfer_command() -> list[str] | dict[str, Any]:
    """Resolve trusted runtime resources without executing a native algorithm."""
    executable = os.environ.get("AC_JULIA", "julia")
    if not isinstance(executable, str) or not executable or shutil.which(executable) is None:
        return _failure("unavailable", "runtime_unavailable", "Julia executable is unavailable")
    default_project = Path(__file__).resolve().parents[3] / "backends" / "rxinfer"
    if not (default_project / "worker.jl").is_file():
        default_project = Path(__file__).resolve().parents[1] / "resources" / "backends" / "rxinfer"
    project = Path(os.environ.get("AC_RXINFER_PROJECT", str(default_project))).resolve()
    worker = project / "worker.jl"
    if not worker.is_file() or not (project / "Project.toml").is_file():
        return _failure("unavailable", "project_unavailable", "RxInfer project and worker are unavailable")
    return [
        executable,
        "--startup-file=no",
        "--history-file=no",
        "--threads=1",
        f"--project={project}",
        str(worker),
    ]


def _impossible_support() -> dict[str, Any]:
    return {
        "status": "impossible_evidence",
        "executed": False,
        "used_backend": None,
        "algorithm": "hmm_boolean_support_admission_v1",
        "posterior": None,
        "diagnostics": {
            "model_admission": "zero_probability_observation_sequence",
            "native_inference_executed": False,
            "qualification": "not_claimed",
        },
    }


def _native(model: dict[str, Any], backend: str, seed: int, config: dict[str, Any]) -> dict[str, Any]:
    timeout = config.pop("timeout", 600 if backend == "rxinfer" else 180)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 1 <= timeout <= 1800:
        raise AdmissionError("timeout must be between 1 and 1800 seconds")
    env = os.environ.copy()
    if backend == "numpyro":
        from .numpyro_worker import _options

        config = _options(config)
    else:
        if set(config) - {"iterations"}:
            raise AdmissionError(
                "RxInfer accepts only iterations and timeout; runtime paths are trusted environment settings"
            )
        config = {"iterations": bounded_integer(config.get("iterations", 1), "iterations", 1, 100)}
    from ..lab import is_guest

    if not is_guest():
        return _failure(
            "unavailable", "native_guest_required", "Native inference requires the admitted dedicated lab VM"
        )
    if model["family"] == "categorical_hmm" and not has_hmm_support(
        model["parameters"], model["observations"]
    ):
        return _impossible_support()
    if backend == "numpyro":
        command = [sys.executable, "-m", "active_computeference.inference.numpyro_worker"]
        if env.get("ACTIVE_COMPUTEFERENCE_BACKEND_COVERAGE") == "1":
            command = [
                sys.executable,
                "-m",
                "coverage",
                "run",
                "--parallel-mode",
                "-m",
                "active_computeference.inference.numpyro_worker",
            ]
        env.update(JAX_ENABLE_X64="true", JAX_PLATFORMS="cpu")
        source_root = str(Path(__file__).resolve().parents[2])
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [source_root, env.get("PYTHONPATH", "")]))
    else:
        command = _rxinfer_command()
        if isinstance(command, dict):
            return command
        env.update(LOG_USING_RXINFER="false", CI="true")
    request = {"protocol_version": PROTOCOL_VERSION, **model, "seed": seed, "config": config}
    from .custody import launch

    transport = launch(command, request, env, timeout)
    metadata = transport["custody"]
    if transport["reason"]:
        status = "unavailable" if transport["reason"] == "runtime-unavailable" else "failed"
        result = _failure(
            status,
            "native_transport_" + transport["reason"],
            "Inspect retained native transport custody",
            executed=transport["process"]["pid"] is not None,
        )
    else:
        try:
            result = _decode_response(
                transport["stdout"].decode("utf-8"),
                transport["stderr"].decode("utf-8", errors="replace"),
                transport["returncode"],
                backend,
            )
        except UnicodeDecodeError:
            result = _failure(
                "failed",
                "invalid_backend_response",
                "Native stdout is not UTF-8; exact bytes retained",
                executed=True,
            )
    result["native_custody"] = metadata
    result["evidence_references"] = metadata["evidence_references"]
    result["diagnostics"]["process"] = transport["process"]
    return result


def _has_hmm_conditionals(posterior: dict[str, Any]) -> bool:
    # An impossible record can retain filtering before the first zero-support observation,
    # but none of the posterior representations can carry a smoothed or forecast axis.
    for receipt in (posterior, posterior.get("filtered_prefix")):
        if isinstance(receipt, dict):
            for axes in (receipt, receipt.get("centered_log_weights"), receipt.get("probability_support")):
                if isinstance(axes, dict) and any(
                    axes.get(field) is not None for field in ("smoothed", "next_state", "next_observation")
                ):
                    return True
    return False


def _decode_response(stdout: str, stderr: str, returncode: int, backend: str) -> dict[str, Any]:
    """Validate untrusted response bytes independently of native process execution."""
    if len(stdout.encode()) > MAX_RESPONSE_BYTES:
        return _failure(
            "failed", "response_too_large", "Backend response exceeds the output limit", executed=True
        )
    try:
        result = native_json(stdout)
    except (ValueError, TypeError):
        return _failure(
            "failed",
            "invalid_backend_response",
            f"{backend} returned no valid protocol response (exit {returncode}): " + stderr[-2000:],
            executed=True,
        )
    if not isinstance(result, dict) or result.get("protocol_version") != PROTOCOL_VERSION:
        return _failure(
            "failed", "protocol_mismatch", "Backend returned an incompatible response", executed=True
        )
    status, executed = result.get("status"), result.get("executed")
    requires_zero_exit = status in ("completed", "impossible_evidence", "unavailable", "unsupported")
    if not (requires_zero_exit or status in ("failed", "invalid")) or not isinstance(executed, bool):
        return _failure(
            "failed", "invalid_backend_response", "Backend status or execution flag is invalid", executed=True
        )
    if status == "completed" and (
        not isinstance(result.get("posterior"), dict)
        or not isinstance(result.get("algorithm"), str)
        or not result["algorithm"]
    ):
        return _failure(
            "failed",
            "invalid_backend_response",
            "Backend returned incomplete inference results",
            executed=True,
        )
    if not isinstance(result.get("diagnostics"), dict):
        return _failure(
            "failed", "invalid_backend_response", "Backend diagnostics must be an object", executed=True
        )
    if requires_zero_exit and returncode != 0:
        result = _failure(
            "failed",
            "backend_process_error",
            f"{backend} reported {status} but exited with status {returncode}: " + stderr[-2000:],
            executed=True,
        )
    # Unexecuted impossibility is a facade admission outcome, not a worker result.
    elif status in ("completed", "impossible_evidence") and (
        result.get("used_backend") != backend or not executed
    ):
        return _failure(
            "failed",
            "execution_identity_mismatch",
            "Backend execution identity is inconsistent",
            executed=True,
        )
    elif status == "impossible_evidence":
        posterior = result.get("posterior")
        if posterior is not None and (
            not isinstance(posterior, dict)
            or posterior.get("log_evidence") is not None
            or type(probability := posterior.get("evidence_probability", 0)) not in (int, float)
            or probability != 0
            or _has_hmm_conditionals(posterior)
        ):
            result = _failure(
                "failed",
                "invalid_backend_response",
                "Backend returned a malformed or contradictory posterior for impossible evidence",
                executed=True,
            )
    result["diagnostics"]["process_exit_code"] = returncode
    return result


def _wrap_result(model, backend, seed, result):
    """Bind admitted scalar inputs and retain unsupported observed responses."""
    try:
        precision_errors = posterior_reasons(model, result)
    except OverflowError:
        precision_errors = ["posterior value exceeds finite float64 support"]
    if precision_errors:
        observed = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=True)
        result = {
            **_failure(
                "unsupported",
                "numeric_precision_unsupported",
                "; ".join(precision_errors),
                executed=result.get("executed") is True,
            ),
            "observed_backend_result_json": observed,
            "observed_backend_result_encoding": "decoded response re-encoded as JSON text; nonfinite constants retained as text, no raw-byte identity claim",
            **(
                {"evidence_references": result["evidence_references"]}
                if "evidence_references" in result
                else {}
            ),
        }
    try:
        json.dumps(result, allow_nan=False)
    except (ValueError, TypeError, OverflowError) as error:
        references = result.get("evidence_references")
        observed = json.dumps(result, allow_nan=True)
        result = {
            **_failure(
                "failed", "invalid_backend_result", str(error), executed=result.get("executed") is True
            ),
            "observed_backend_result_json": observed,
            **({"evidence_references": references} if references is not None else {}),
        }
    if model["family"] == "categorical_hmm":
        probability = {"row_sum_tolerance": dict(UNIT_MASS_TOLERANCE)}
        if result.get("used_backend") == "analytic" and result.get("algorithm") == "log_forward_backward_exact_v3":
            probability.update(
                normalization_stage="posterior_and_forecast_vectors",
                log_evidence_semantics="log_of_raw_observation_path_factor_weight",
            )
        result = {**result, "diagnostics": {**result.get("diagnostics", {}), "hmm_probability": probability}}
    return {
        **result,
        "protocol_version": PROTOCOL_VERSION,
        "schema_version": 1,
        "family": model["family"],
        "requested_backend": backend,
        "seed": seed,
        "model_sha256": _digest({"family": model["family"], "parameters": model["parameters"]}),
        "input_sha256": _digest(model["observations"]),
    }


def infer(
    family: str,
    parameters: dict[str, Any],
    data: Any,
    backend: str = "analytic",
    seed: int = 0,
    **config: Any,
) -> dict[str, Any]:
    """Infer an admitted model, returning structured success or failure.

    Families: beta_bernoulli, gaussian_mean, categorical_hmm (alias hmm), and
    scalar linear_gaussian_ssm (alias lgssm). Missing observations use JSON null.
    Native engines execute in separate processes; missing engines never fall back.
    """
    base: dict[str, Any] = {
        "protocol_version": PROTOCOL_VERSION,
        "schema_version": 1,
        "family": family,
        "requested_backend": backend,
        "seed": seed,
    }
    try:
        bounded_integer(seed, "seed", 0, 2**32 - 1)
        if backend not in ("analytic", "numpyro", "rxinfer"):
            return {**base, **_failure("unsupported", "backend_unsupported", f"Unknown backend: {backend}")}
        model = prepare(family, parameters, data)
        base.update(
            family=model["family"],
            model_sha256=_digest({"family": model["family"], "parameters": model["parameters"]}),
            input_sha256=_digest(model["observations"]),
        )
        if model["family"] == "contextual_beta_bernoulli":
            from .contextual import execute

            result = execute(model, backend, seed, dict(config))
        elif backend == "analytic":
            if config:
                raise AdmissionError("analytic inference does not accept backend configuration")
            from .analytic import execute

            result = execute(model)
        else:
            result = _native(model, backend, seed, dict(config))
        return _wrap_result(model, backend, seed, result)
    except NumericPrecisionError as exc:
        return {**base, **_failure("unsupported", "numeric_precision_unsupported", str(exc), executed=True)}
    except AdmissionError as exc:
        return {**base, **_failure("invalid", "model_admission_failed", str(exc))}
    except (ValueError, TypeError, OverflowError, ArithmeticError) as exc:
        return {**base, **_failure("failed", "numerical_or_protocol_error", str(exc), executed=True)}
    except OSError as exc:
        return {**base, **_failure("failed", "backend_process_error", str(exc))}


def backend_status(backend: str) -> dict[str, Any]:
    """Dependency discovery only; native qualification requires a VM execution receipt."""
    if backend == "analytic":
        return {"backend": backend, "available": True, "qualified": False}
    if backend == "rxinfer":
        executable = shutil.which(os.environ.get("AC_JULIA", "julia"))
        return {
            "backend": backend,
            "available": executable is not None,
            "qualified": False,
            "runtime": executable,
            "reason": "runtime discovery does not import or qualify RxInfer",
        }
    if backend == "numpyro":
        import importlib.util

        names = ("numpyro", "jax", "jaxlib", "funsor")
        dependencies = {name: importlib.util.find_spec(name) is not None for name in names}
        return {
            "backend": backend,
            "available": all(dependencies.values()),
            "qualified": False,
            "dependencies": dependencies,
        }
    return {"backend": backend, "available": False, "qualified": False, "reason": "unknown backend"}


from .diagnosis import compare_models, diagnose  # noqa: E402
from .planning import plan_discrete, plan_policies  # noqa: E402

__all__ = ["infer", "backend_status", "compare_models", "diagnose", "plan_discrete", "plan_policies"]
