"""Project-owned NumPyro JSON worker; qualify native execution inside the VM lab."""

from __future__ import annotations

import json
import math
import os
import sys
from typing import Any

from . import PROTOCOL_VERSION, _failure, _impossible_support
from .json_protocol import loads
from .models import AdmissionError, bounded_integer, has_hmm_support, number, prepare

MAX_REQUEST_BYTES = 2 * 1024 * 1024


def _options(config: dict[str, Any]) -> dict[str, Any]:
    aliases = {
        "num_warmup": "warmup",
        "num_samples": "samples",
        "num_chains": "chains",
        "target_accept_prob": "target_accept",
    }
    config = dict(config)
    for old, new in aliases.items():
        if old in config:
            if new in config:
                raise AdmissionError(f"specify only one of {old} and {new}")
            config[new] = config.pop(old)
    unknown = set(config) - {"warmup", "samples", "chains", "target_accept", "max_tree_depth"}
    if unknown:
        raise AdmissionError(f"unknown NumPyro options: {sorted(unknown)}")
    result = {
        "warmup": bounded_integer(config.get("warmup", 1000), "warmup", 0, 10000),
        "samples": bounded_integer(config.get("samples", 2000), "samples", 4, 20000),
        "chains": bounded_integer(config.get("chains", 4), "chains", 1, 8),
        "max_tree_depth": bounded_integer(config.get("max_tree_depth", 10), "max_tree_depth", 1, 12),
        "target_accept": number(config.get("target_accept", 0.9), "target_accept", positive=True),
    }
    if result["target_accept"] >= 1:
        raise AdmissionError("target_accept must be below one")
    return result


def execute(request: dict[str, Any]) -> dict[str, Any]:
    try:
        model = prepare(request["family"], request["parameters"], request["observations"])
        options = _options(request.get("config", {}))
        seed = bounded_integer(request.get("seed", 0), "seed", 0, 2**32 - 1)
    except (KeyError, ValueError, TypeError) as error:
        raise AdmissionError(str(error)) from error
    from ..lab import is_guest

    if not is_guest():
        return _failure(
            "unavailable", "native_guest_required", "Native inference requires the admitted dedicated lab VM"
        )
    if model["family"] == "categorical_hmm" and not has_hmm_support(
        model["parameters"], model["observations"]
    ):
        return _impossible_support()
    # These settings are private to the worker, avoiding global JAX changes in clients.
    os.environ["JAX_ENABLE_X64"] = "true"
    os.environ["JAX_PLATFORMS"] = "cpu"
    try:
        import jax
        import jax.numpy as jnp
        import numpy as np
        import numpyro
        import numpyro.distributions as dist
        from numpyro.diagnostics import effective_sample_size, summary
        from numpyro.infer import MCMC, NUTS
    except ImportError as exc:
        return _failure("unavailable", "dependency_unavailable", str(exc))
    jax.config.update("jax_enable_x64", True)
    if not jax.config.x64_enabled or str(jnp.ones(1, dtype=jnp.float64).dtype) != "float64":
        return _failure("failed", "precision_unavailable", "Native float64 is required")
    p, ys, family = model["parameters"], model["observations"], model["family"]
    diagnostics: dict[str, Any] = {
        "runtime": f"Python {sys.version.split()[0]}",
        "numpyro_version": numpyro.__version__,
        "jax_version": jax.__version__,
        "jaxlib_version": __import__("jaxlib").__version__,
        "platform": jax.default_backend(),
        "precision": "float64",
        "calibration": "not_claimed",
        "options": options,
        "observations": len(ys),
        "observed": sum(y is not None for y in ys),
    }
    if family == "categorical_hmm":
        try:
            import funsor
            from numpyro.contrib.funsor import config_enumerate, enum, log_density, markov
        except ImportError as exc:
            return _failure("unavailable", "enumeration_dependency_unavailable", str(exc))
        if len(ys) > 128 or len(ys) * len(p["initial"]) > 512:
            return _failure("unsupported", "enumeration_budget", "NumPyro HMM requires T<=128 and T*K<=512")
        initial, transition, emission = (
            jnp.asarray(p[k], dtype=jnp.float64) for k in ("initial", "transition", "emission")
        )

        def hmm(observations: list[Any], pin: tuple[int, int] | None = None) -> None:
            previous = None
            for t in markov(range(len(observations))):
                probabilities = initial if t == 0 else transition[previous]
                state = numpyro.sample(
                    f"state_{t}",
                    # Our admission has already checked normalized nonnegative
                    # probabilities. -inf is the correct log of a structural zero;
                    # NumPyro's generic real-vector validation rejects that value.
                    dist.Categorical(logits=jnp.log(probabilities), validate_args=False),
                    obs=jnp.asarray(pin[1], dtype=jnp.int32) if pin is not None and pin[0] == t else None,
                )
                if observations[t] is not None:
                    numpyro.sample(
                        f"obs_{t}",
                        dist.Categorical(logits=jnp.log(emission[state]), validate_args=False),
                        obs=jnp.asarray(observations[t], dtype=jnp.int32),
                    )
                previous = state

        enumerated = enum(config_enumerate(hmm), first_available_dim=-1)

        def evidence(observations: list[Any], pin: tuple[int, int] | None = None) -> float:
            value, _ = log_density(enumerated, (observations, pin), {}, {})
            return float(value)

        if not ys:
            posterior = {
                "filtered": [],
                "smoothed": [],
                "log_evidence": 0.0,
                "next_state": p["initial"],
                "next_observation": np.asarray(initial @ emission).tolist(),
            }
        else:
            total = evidence(ys)
            if not math.isfinite(total):
                return {
                    "status": "impossible_evidence",
                    "executed": True,
                    "used_backend": "numpyro",
                    "algorithm": "numpyro_funsor_exact_enumeration_v1",
                    "posterior": {
                        "filtered": None,
                        "smoothed": None,
                        "log_evidence": None,
                        "evidence_probability": 0.0,
                    },
                    "diagnostics": diagnostics,
                }
            smoothed, filtered = [], []
            for t in range(len(ys)):
                smoothed.append([math.exp(evidence(ys, (t, k)) - total) for k in range(len(initial))])
                prefix = ys[: t + 1]
                local_evidence = evidence(prefix)
                filtered.append(
                    [math.exp(evidence(prefix, (t, k)) - local_evidence) for k in range(len(initial))]
                )
            next_state = np.asarray(filtered[-1]) @ np.asarray(transition)
            posterior = {
                "filtered": filtered,
                "smoothed": smoothed,
                "log_evidence": total,
                "next_state": next_state.tolist(),
                "next_observation": (next_state @ np.asarray(emission)).tolist(),
            }
        diagnostics.update(
            exact=True, funsor_version=funsor.__version__, evidence_method="funsor_variable_elimination"
        )
        return {
            "status": "completed",
            "executed": True,
            "used_backend": "numpyro",
            "algorithm": "numpyro_funsor_exact_enumeration_v1",
            "posterior": posterior,
            "diagnostics": diagnostics,
        }

    if family == "linear_gaussian_ssm" and (len(ys) > 256 or p["process_variance"] == 0):
        return _failure(
            "unsupported",
            "nuts_state_admission",
            "NumPyro LGSSM requires T<=256 and positive process_variance",
        )
    observed = jnp.asarray([y for y in ys if y is not None], dtype=jnp.float64)

    def beta_model() -> None:
        theta = numpyro.sample("theta", dist.Beta(p["alpha"], p["beta"]))
        if len(observed):
            with numpyro.plate("observations", len(observed)):
                numpyro.sample("y", dist.Bernoulli(probs=theta), obs=observed)

    def gaussian_model() -> None:
        mu = numpyro.sample("mu", dist.Normal(p["prior_mean"], math.sqrt(p["prior_variance"])))
        if len(observed):
            with numpyro.plate("observations", len(observed)):
                numpyro.sample("y", dist.Normal(mu, math.sqrt(p["observation_variance"])), obs=observed)

    def state_model() -> None:
        previous = None
        for t, y in enumerate(ys):
            mean = p["initial_mean"] if t == 0 else p["transition"] * previous
            variance = p["initial_variance"] if t == 0 else p["process_variance"]
            state = numpyro.sample(f"x_{t}", dist.Normal(mean, math.sqrt(variance)))
            if y is not None:
                numpyro.sample(
                    f"y_{t}",
                    dist.Normal(p["observation"] * state, math.sqrt(p["observation_variance"])),
                    obs=y,
                )
            previous = state

    if family == "linear_gaussian_ssm" and not ys:
        return _failure("unsupported", "empty_state_model", "Native LGSSM requires at least one time step")
    operation = {
        "beta_bernoulli": beta_model,
        "gaussian_mean": gaussian_model,
        "linear_gaussian_ssm": state_model,
    }[family]
    sampler = MCMC(
        NUTS(
            operation, target_accept_prob=options["target_accept"], max_tree_depth=options["max_tree_depth"]
        ),
        num_warmup=options["warmup"],
        num_samples=options["samples"],
        num_chains=options["chains"],
        chain_method="sequential",
        progress_bar=False,
    )
    sampler.run(jax.random.key(seed), extra_fields=("potential_energy", "num_steps", "accept_prob"))
    samples = sampler.get_samples(group_by_chain=True)
    statistics = summary(samples, group_by_chain=True)
    extras = sampler.get_extra_fields(group_by_chain=True)
    stats: dict[str, Any] = {}
    for name, values in samples.items():
        values = np.asarray(values)
        ess = float(statistics[name]["n_eff"])
        rhat = float(statistics[name]["r_hat"])
        std = float(np.std(values, ddof=1))
        squared_deviation = (values - float(np.mean(values))) ** 2
        variance_ess = float(effective_sample_size(squared_deviation))
        stats[name] = {
            "mean": float(np.mean(values)),
            "variance": std**2,
            "effective_sample_size": ess if math.isfinite(ess) else None,
            "split_r_hat": rhat if math.isfinite(rhat) else None,
            "mcse_mean": std / math.sqrt(ess) if ess > 0 and math.isfinite(ess) else None,
            "mcse_variance": math.sqrt(float(np.var(squared_deviation, ddof=1)) / variance_ess)
            if variance_ess > 0 and math.isfinite(variance_ess)
            else None,
            "finite": bool(np.isfinite(values).all()),
        }
    divergences = int(np.asarray(extras["diverging"]).sum())
    diagnostics.update(
        exact=False,
        sampling_diagnostics=stats,
        divergences=divergences,
        finite_potential_energy=bool(np.isfinite(np.asarray(extras["potential_energy"])).all()),
        mean_accept_probability=float(np.asarray(extras["accept_prob"]).mean()),
        max_num_steps=int(np.asarray(extras["num_steps"]).max()),
        evidence_method="not_available_from_nuts",
    )
    diagnostics["diagnostic_gate_passed"] = (
        options["chains"] >= 2
        and divergences == 0
        and diagnostics["finite_potential_energy"]
        and all(
            s["finite"]
            and s["split_r_hat"] is not None
            and s["split_r_hat"] <= 1.01
            and s["effective_sample_size"] is not None
            and s["effective_sample_size"] >= 400
            for s in stats.values()
        )
    )
    if family == "beta_bernoulli":
        posterior = {
            "mean": stats["theta"]["mean"],
            "variance": stats["theta"]["variance"],
            "predictive_probability": stats["theta"]["mean"],
            "log_evidence": None,
        }
    elif family == "gaussian_mean":
        posterior = {
            "mean": stats["mu"]["mean"],
            "variance": stats["mu"]["variance"],
            "predictive_mean": stats["mu"]["mean"],
            "predictive_variance": stats["mu"]["variance"] + p["observation_variance"],
            "log_evidence": None,
        }
    else:
        posterior = {
            "smoothed_mean": [stats[f"x_{t}"]["mean"] for t in range(len(ys))],
            "smoothed_variance": [stats[f"x_{t}"]["variance"] for t in range(len(ys))],
            "filtered_mean": None,
            "filtered_variance": None,
            "log_evidence": None,
        }
        diagnostics["filtering"] = "not_computed_by_batch_nuts"
    return {
        "status": "completed",
        "executed": True,
        "used_backend": "numpyro",
        "algorithm": "numpyro_nuts_v1",
        "posterior": posterior,
        "diagnostics": diagnostics,
    }


def main() -> int:
    try:
        raw = sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1)
        if len(raw) > MAX_REQUEST_BYTES:
            raise AdmissionError("request exceeds size limit")
        try:
            request = loads(raw)
        except (ValueError, TypeError) as error:
            raise AdmissionError(str(error)) from error
        if not isinstance(request, dict) or request.get("protocol_version") != PROTOCOL_VERSION:
            raise AdmissionError("incompatible inference protocol")
        response = execute(request)
    except AdmissionError as exc:
        response = _failure("invalid", "request_or_model_invalid", str(exc))
    except Exception as exc:  # Native engine failures must remain structured and explicit.
        response = _failure("failed", type(exc).__name__, str(exc), executed=True)
    response["protocol_version"] = PROTOCOL_VERSION
    response["schema_version"] = 1
    response["requested_backend"] = "numpyro"
    try:
        encoded = json.dumps(response, allow_nan=False)
    except ValueError:
        response = {
            **_failure(
                "failed",
                "nonfinite_backend_result",
                "Native backend produced non-finite values",
                executed=True,
            ),
            "protocol_version": PROTOCOL_VERSION,
        }
        encoded = json.dumps(response)
    print(encoded)
    return (
        0 if response["status"] in ("completed", "impossible_evidence", "unavailable", "unsupported") else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
