"""Exact, bounded reference computations; these do not calibrate physical systems."""

from __future__ import annotations

import itertools
import math
from fractions import Fraction
from typing import Any

import numpy as np
from scipy.special import logsumexp

from .hmm_probability import encode_hmm_filtered_prefix, encode_hmm_posterior
from .models import AdmissionError, prepare
from .precision import NumericPrecisionError, beta_moments, finite, positive


def _bernoulli(p: dict[str, Any], observations: list[Any]) -> dict[str, Any]:
    alpha, beta, evidence = p["alpha"], p["beta"], 0.0
    for y in observations:
        if y is None:
            continue
        selected, other = (alpha, beta) if y else (beta, alpha)
        # Predictive sequence evidence avoids subtracting nearly equal enormous
        # log-beta functions. log1p also retains near-one probabilities.
        log_probability = (
            -math.log1p(other / selected)
            if selected >= other
            else math.log(selected) - math.log(other) - math.log1p(selected / other)
        )
        evidence = finite(evidence + log_probability, "Beta sequence log evidence")
        alpha += y
        beta += 1 - y
    mean, variance = beta_moments(alpha, beta)
    return {
        "alpha": alpha,
        "beta": beta,
        "mean": mean,
        "variance": variance,
        "predictive_probability": mean,
        "log_evidence": evidence,
    }


def _log_sum_positive(left, right):
    if left == 0:
        return math.log(right) if right else -math.inf
    if right == 0:
        return math.log(left)
    low, high = sorted((left, right))
    return math.log(high) + math.log1p(low / high)


def _signed_ratio(terms, denominator, name):
    """Accumulate two signed scalar products exactly before float64 rounding.

    Logarithms erase adjacent large magnitudes or adjacent weights before they
    cancel. The bounded scalar reference instead uses the exact rational values
    of its binary-float inputs; every returned state mean remains float64.
    """
    numerator = sum((math.prod(Fraction(value) for value in term) for term in terms), Fraction(0))
    quotient = numerator / denominator
    try:
        value = float(quotient)
    except OverflowError as error:
        raise NumericPrecisionError(name + " exceeds float64 range; rescale the model") from error
    finite(value, name)
    if quotient and value == 0:
        raise NumericPrecisionError(name + " is nonzero below float64 output range; rescale the model")
    return value


def _normal_log_density(value, mean, log_variance):
    residual = value - mean
    if residual == 0:
        square = 0.0
    else:
        log_residual = (
            math.log(abs(residual)) if math.isfinite(residual) else _log_sum_positive(abs(value), abs(mean))
        )
        exponent = 2 * log_residual - log_variance
        try:
            square = math.exp(exponent)
        except OverflowError:
            # The density needs half the standardized quadratic. Its full
            # exponential can overflow while that final term is representable.
            try:
                half_square = math.exp(exponent - math.log(2.0))
            except OverflowError as error:
                raise NumericPrecisionError(
                    "Gaussian log likelihood exceeds float64 range; rescale observations"
                ) from error
            return finite(
                -0.5 * (math.log(2 * math.pi) + log_variance) - half_square,
                "Gaussian log likelihood",
            )
    return finite(-0.5 * (math.log(2 * math.pi) + log_variance + square), "Gaussian log likelihood")


def _innovation_log_density(residual: Fraction, innovation: Fraction, log_innovation: float) -> float:
    """Round the standardized half-quadratic after exact residual arithmetic."""
    try:
        half_quadratic = float(residual**2 / (2 * innovation))
    except OverflowError as error:
        raise NumericPrecisionError(
            "Gaussian log likelihood exceeds float64 range; rescale observations"
        ) from error
    return finite(-0.5 * (math.log(2 * math.pi) + log_innovation) - half_quadratic, "Gaussian log likelihood")


def _conjugate_update(mean, variance, value, noise):
    if variance == 0:
        return mean, 0.0
    low, high = sorted((variance, noise))
    posterior = positive(low / (1 + low / high), "Gaussian posterior variance")
    updated = _signed_ratio(
        ((mean, noise), (value, variance)),
        Fraction(variance) + Fraction(noise),
        "Gaussian posterior mean",
    )
    return updated, posterior


def _gaussian(p: dict[str, Any], observations: list[Any]) -> dict[str, Any]:
    mean, variance, evidence = p["prior_mean"], p["prior_variance"], 0.0
    noise = p["observation_variance"]
    for y in observations:
        if y is None:
            continue
        evidence = finite(
            evidence + _normal_log_density(y, mean, _log_sum_positive(variance, noise)),
            "Gaussian log evidence",
        )
        mean, variance = _conjugate_update(mean, variance, y, noise)
    return {
        "mean": mean,
        "variance": variance,
        "predictive_mean": mean,
        "predictive_variance": positive(variance + noise, "Gaussian predictive variance"),
        "log_evidence": evidence,
    }


def _probabilities(log_values, name):
    values = np.exp(log_values)
    if np.any(np.isfinite(log_values) & (values == 0)):
        raise NumericPrecisionError(name + " has positive probability below float64 output range")
    return values


def _hmm(p: dict[str, Any], observations: list[Any]) -> dict[str, Any]:
    initial = np.asarray(p["initial"], dtype=np.float64)
    transition = np.asarray(p["transition"], dtype=np.float64)
    emission = np.asarray(p["emission"], dtype=np.float64)
    states, length = len(initial), len(observations)
    with np.errstate(divide="ignore"):
        log_initial = np.log(initial)
        log_transition = np.log(transition)
        log_emission = np.log(emission)
    if not length:
        prediction = logsumexp(log_initial[:, None] + log_emission, axis=0)
        return encode_hmm_posterior(
            {"filtered": [], "smoothed": [], "next_state": log_initial, "next_observation": prediction},
            {
                "filtered": [],
                "smoothed": [],
                "next_state": initial.tolist(),
                "next_observation": np.exp(prediction).tolist(),
            },
            0.0,
        )
    # Keep path weights in log space: a positive prior and likelihood may
    # individually be representable even when their product is below float64.
    # Only an all-minus-infinity support sum establishes impossible evidence.
    log_likelihood = np.stack([np.zeros(states) if y is None else log_emission[:, y] for y in observations])
    log_filtered = np.empty((length, states))
    log_scales = np.empty(length)
    belief = log_initial.copy()
    for t in range(length):
        if t:
            belief = logsumexp(belief[:, None] + log_transition, axis=0)
        belief = belief + log_likelihood[t]
        log_scales[t] = logsumexp(belief)
        if np.isneginf(log_scales[t]):
            prefix = encode_hmm_filtered_prefix(log_filtered[:t], np.exp(log_filtered[:t]).tolist())
            return {
                "filtered": prefix["filtered"],
                "filtered_prefix": prefix,
                "smoothed": None,
                "log_evidence": None,
                "impossible_at": t,
                "evidence_probability": 0.0,
            }
        belief = belief - log_scales[t]
        log_filtered[t] = belief
    backward = np.zeros(states)
    log_smoothed = np.empty_like(log_filtered)
    for t in range(length - 1, -1, -1):
        q = log_filtered[t] + backward
        log_smoothed[t] = q - logsumexp(q)
        if t:
            backward = (
                logsumexp(log_transition + (log_likelihood[t] + backward)[None, :], axis=1) - log_scales[t]
            )
    predicted = logsumexp(log_filtered[-1, :, None] + log_transition, axis=0)
    predicted_observation = logsumexp(predicted[:, None] + log_emission, axis=0)
    return encode_hmm_posterior(
        {
            "filtered": log_filtered,
            "smoothed": log_smoothed,
            "next_state": predicted,
            "next_observation": predicted_observation,
        },
        {
            "filtered": np.exp(log_filtered).tolist(),
            "smoothed": np.exp(log_smoothed).tolist(),
            "next_state": np.exp(predicted).tolist(),
            "next_observation": np.exp(predicted_observation).tolist(),
        },
        math.fsum(log_scales.tolist()),
    )


def exhaustive_hmm(parameters: dict[str, Any], data: Any, *, max_paths: int = 1_000_000) -> dict[str, Any]:
    """Independent path enumeration for small models, not the forward/backward code.

    Enumerates paths independently and sums their weights in log space before
    projecting each marginal. A positive marginal below the float64 output
    range raises NumericPrecisionError; it is never returned as structural zero.
    No forward/backward or canonical-posterior routine is used by this oracle.
    """
    model = prepare("categorical_hmm", parameters, data)
    p, observations = model["parameters"], model["observations"]
    states, length = len(p["initial"]), len(observations)
    if (
        isinstance(max_paths, bool)
        or not isinstance(max_paths, int)
        or max_paths < 1
        or states**length > max_paths
    ):
        raise AdmissionError("exhaustive HMM exceeds the declared path budget")
    if not length:
        return {"smoothed": [], "log_evidence": 0.0, "paths": 1}
    paths, weights = [], []
    for path in itertools.product(range(states), repeat=length):
        factors = [p["initial"][path[0]]]
        factors.extend(p["transition"][path[t - 1]][path[t]] for t in range(1, length))
        factors.extend(p["emission"][path[t]][y] for t, y in enumerate(observations) if y is not None)
        weight = -math.inf if 0 in factors else math.fsum(math.log(x) for x in factors)
        paths.append(path)
        weights.append(weight)
    origin = max(weights)
    if not math.isfinite(origin):
        return {"smoothed": None, "log_evidence": None, "paths": len(paths), "evidence_probability": 0.0}
    # A common log offset belongs to evidence, not marginal normalization.
    # Remove it before reduction so tiny relative weights are not subtracted
    # from a large evidence value after precision has already been lost.
    centered_weights = [weight - origin for weight in weights]
    centered_evidence = float(logsumexp(centered_weights))
    evidence = origin + centered_evidence
    # An individual path can underflow even when its marginal, after summing
    # other paths, is representable. Accumulate independent enumerated path
    # weights by coordinate before the only float64 probability projection.
    log_marginal = np.full((length, states), -math.inf)
    time_axis = np.arange(length)
    for path, log_weight in zip(paths, centered_weights, strict=True):
        np.logaddexp.at(log_marginal, (time_axis, path), log_weight)
    marginal = [[0.0] * states for _ in observations]
    for t in range(length):
        for state in range(states):
            log_mass = float(log_marginal[t, state])
            if log_mass == -math.inf:
                continue  # No positive path reaches this coordinate.
            value = math.exp(log_mass - centered_evidence)
            if value == 0:
                raise NumericPrecisionError(
                    f"exhaustive HMM smoothed[{t}][{state}] has positive mass below float64 output range"
                )
            marginal[t][state] = value
    return {"smoothed": marginal, "log_evidence": evidence, "paths": len(paths)}


def _positive_product_sum(terms, name):
    """Sum nonnegative products/ratios before rounding to the float64 range.

    Separate binary exponents prevent intermediate products from overflowing or
    underflowing. Adding scaled mantissas first also preserves two subnormal
    contributions whose individual rounded values would both be zero.
    """
    scaled = []
    for numerators, denominators in terms:
        if any(value == 0 for value in numerators):
            continue
        mantissa, exponent = 1.0, 0
        for values, divide in ((numerators, False), (denominators, True)):
            for value in values:
                part, power = math.frexp(abs(value))
                mantissa = mantissa / part if divide else mantissa * part
                exponent += -power if divide else power
                mantissa, power = math.frexp(mantissa)
                exponent += power
        scaled.append((mantissa, exponent))
    if not scaled:
        return 0.0
    largest = max(exponent for _, exponent in scaled)
    mantissa = math.fsum(math.ldexp(value, exponent - largest) for value, exponent in scaled)
    try:
        result = math.ldexp(mantissa, largest)
    except OverflowError as error:
        raise NumericPrecisionError(name + " exceeds float64 range; rescale the model") from error
    return positive(result, name)


def _propagate_variance(factor, variance, noise):
    return _positive_product_sum(
        [((factor, factor, variance), ()), ((noise,), ())], "LGSSM predicted variance"
    )


def _lgssm(p: dict[str, Any], observations: list[Any]) -> dict[str, Any]:
    f, h, q, r = (p[key] for key in ("transition", "observation", "process_variance", "observation_variance"))
    mean, variance = p["initial_mean"], p["initial_variance"]
    gain, noise = Fraction(h), Fraction(r)
    gain_squared = gain**2
    filtered_mean, filtered_variance, predicted_variance = [], [], []
    evidence = 0.0
    for t, y in enumerate(observations):
        if t:
            mean = finite(f * mean, "LGSSM predicted mean")
            variance = _propagate_variance(f, variance, q)
        predicted_variance.append(variance)
        if y is not None:
            prior_variance = Fraction(variance)
            innovation = gain_squared * prior_variance + noise
            observation = Fraction(y)
            # An unrounded projection preserves small residuals after cancellation.
            residual = observation - gain * Fraction(mean)
            log_signal = 2 * math.log(abs(h)) + math.log(variance) if h and variance else -math.inf
            log_innovation = float(logsumexp([log_signal, math.log(r)]))
            evidence = finite(
                evidence + _innovation_log_density(residual, innovation, log_innovation),
                "LGSSM log evidence",
            )
            if h and variance:
                # Keep the innovation and both numerators in observation units.
                # Round the output only, since r/h² or y/h can exceed float64
                # even when both posterior moments are representable.
                mean = _signed_ratio(
                    ((mean, noise), (observation, gain, prior_variance)), innovation, "LGSSM posterior mean"
                )
                variance = positive(
                    float(prior_variance * noise / innovation), "LGSSM posterior variance"
                )
        filtered_mean.append(mean)
        filtered_variance.append(variance)
    smoothed_mean, smoothed_variance = filtered_mean.copy(), filtered_variance.copy()
    for t in range(len(observations) - 2, -1, -1):
        vf, next_v = filtered_variance[t], predicted_variance[t + 1]
        if not f or not vf:
            continue  # Future states are independent, or the current state is deterministic.
        # Positive conditional-covariance decomposition avoids Vf+J²(Vs-P)
        # cancellation, which can erase a small representable variance entirely.
        smoothed_variance[t] = _positive_product_sum(
            [
                ((vf, q), (next_v,)),
                ((vf, vf, f, f, smoothed_variance[t + 1]), (next_v, next_v)),
            ],
            "LGSSM smoothed variance",
        )
        smoothed_mean[t] = _signed_ratio(
            ((filtered_mean[t], q), (vf, f, smoothed_mean[t + 1])),
            Fraction(next_v),
            "LGSSM smoothed mean",
        )
    return {
        "filtered_mean": filtered_mean,
        "filtered_variance": filtered_variance,
        "smoothed_mean": smoothed_mean,
        "smoothed_variance": smoothed_variance,
        "log_evidence": evidence,
        "next_mean": finite(f * mean if observations else mean, "LGSSM next mean"),
        "next_variance": _propagate_variance(f, variance, q) if observations else variance,
    }


ALGORITHMS = {
    "beta_bernoulli": "beta_bernoulli_conjugate_exact_v1",
    "gaussian_mean": "gaussian_conjugate_innovations_exact_v2",
    "categorical_hmm": "log_forward_backward_exact_v3",
    "linear_gaussian_ssm": "scalar_kalman_rts_exact_v4",
}


def execute(model: dict[str, Any]) -> dict[str, Any]:
    family, p, observations = model["family"], model["parameters"], model["observations"]
    operation = {
        "beta_bernoulli": _bernoulli,
        "gaussian_mean": _gaussian,
        "categorical_hmm": _hmm,
        "linear_gaussian_ssm": _lgssm,
    }[family]
    posterior = operation(p, observations)
    return {
        "status": "impossible_evidence" if posterior.get("evidence_probability") == 0 else "completed",
        "executed": True,
        "used_backend": "analytic",
        "algorithm": ALGORITHMS[family],
        "posterior": posterior,
        "diagnostics": {
            "exact": True,
            "precision": "float64",
            **(
                {
                    "scalar_mean_accumulation": "exact rational products/ratio of binary-float inputs, rounded to float64 at each state update",
                    "covariance_arithmetic": "float64 stable scalar variance ratios"
                    if family == "gaussian_mean"
                    else "exact rational innovation updates; float64 binary-exponent propagation and smoothing",
                }
                if family in ("gaussian_mean", "linear_gaussian_ssm")
                else {}
            ),
            **(
                {"log_likelihood_arithmetic": "exact rational residual and standardized half-quadratic"}
                if family == "linear_gaussian_ssm"
                else {}
            ),
            "calibration": "not_claimed",
            "observations": len(observations),
            "observed": sum(y is not None for y in observations),
        },
    }
