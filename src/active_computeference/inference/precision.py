"""Float64 representability and posterior-support guards, never model fitting."""

from __future__ import annotations

import math

from .models import UNIT_MASS_TOLERANCE

ABSOLUTE_COMPARISON_CEILING = 1e-9
RELATIVE_COMPARISON_CAP = 1e-9
COMPARISON_ULPS = 8
HMM_CANONICAL_FIELDS = (
    "representation", "centered_log_weights", "probability_support", "float64_projection"
)


def numeric_floor(value):
    """A stricter finite numerical allowance, before any Monte Carlo term.

    A small positive variance must not agree with an arbitrary other positive
    value just because both are smaller than an absolute tolerance. Nonzero
    reference values use a relative cap with an eight-ULP rounding allowance;
    the existing absolute bound is always an upper ceiling. Structural zero
    support remains a separate model-admission obligation.
    """
    if isinstance(value, list):
        return [numeric_floor(item) for item in value]
    if type(value) not in (int, float):
        return ABSOLUTE_COMPARISON_CEILING
    try:
        number = float(value)
    except OverflowError:
        return ABSOLUTE_COMPARISON_CEILING
    if not math.isfinite(number) or number == 0:
        return ABSOLUTE_COMPARISON_CEILING
    return min(
        ABSOLUTE_COMPARISON_CEILING,
        max(RELATIVE_COMPARISON_CAP * abs(number), COMPARISON_ULPS * math.ulp(number)),
    )


def comparison_contract():
    return {
        "version": "scale-capped-numerical-allowance.v2",
        "absolute_ceiling": ABSOLUTE_COMPARISON_CEILING,
        "nonzero_relative_cap": RELATIVE_COMPARISON_CAP,
        "rounding_allowance_ulps": COMPARISON_ULPS,
        "zero_reference": "absolute ceiling; independent structural-support guards remain required",
        "sampling": "five reported Monte Carlo standard errors plus the numerical allowance",
    }


class NumericPrecisionError(ArithmeticError):
    """An admitted model needs a returned value outside reliable float64 support."""


def finite(value, name):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise NumericPrecisionError(name + " is not a finite float64 value; rescale the model")
    return value


def positive(value, name):
    finite(value, name)
    if value <= 0:
        raise NumericPrecisionError(name + " lost strictly positive variance in float64; rescale the model")
    return value


def beta_moments(alpha, beta):
    """Finite shape-ratio moments without overflowing a cubic denominator."""
    positive(alpha, "Beta alpha")
    positive(beta, "Beta beta")
    if alpha <= beta:
        ratio = alpha / beta
        mean = ratio / (1 + ratio)
        complement = 1 / (1 + ratio)
    else:
        ratio = beta / alpha
        mean = 1 / (1 + ratio)
        complement = ratio / (1 + ratio)
    if not 0 < mean < 1:
        raise NumericPrecisionError("Beta posterior mean cannot retain interior probability in float64")
    total = alpha + beta
    if math.isfinite(total) and math.isfinite(total + 1):
        variance = mean * complement / (total + 1)
    else:
        log_total = math.log(max(alpha, beta)) + math.log1p(min(alpha, beta) / max(alpha, beta))
        log_total_plus_one = log_total + math.log1p(math.exp(-log_total))
        try:
            variance = math.exp(math.log(mean) + math.log(complement) - log_total_plus_one)
        except OverflowError as error:
            raise NumericPrecisionError("Beta variance exceeds float64 range") from error
    return mean, positive(variance, "Beta posterior variance")


def _hmm_reasons(model, posterior):
    """Admit probability support using Boolean reachability, not an oracle fit."""
    p, observations = model["parameters"], model["observations"]
    initial = [value > 0 for value in p["initial"]]
    transition = [[value > 0 for value in row] for row in p["transition"]]
    emission = [[value > 0 for value in row] for row in p["emission"]]
    states = len(initial)
    likelihoods, filtered = [], []
    reachable = initial
    for time, observation in enumerate(observations):
        if time:
            reachable = [any(reachable[i] and transition[i][j] for i in range(states)) for j in range(states)]
        likelihood = [observation is None or row[observation] for row in emission]
        reachable = [present and admitted for present, admitted in zip(reachable, likelihood, strict=True)]
        likelihoods.append(likelihood)
        filtered.append(reachable)
    smoothed = [None] * len(observations)
    backward = [True] * states
    for time in range(len(observations) - 1, -1, -1):
        smoothed[time] = [a and b for a, b in zip(filtered[time], backward, strict=True)]
        if time:
            backward = [
                any(transition[i][j] and likelihoods[time][j] and backward[j] for j in range(states))
                for i in range(states)
            ]
    next_state = (
        [any(reachable[i] and transition[i][j] for i in range(states)) for j in range(states)]
        if observations
        else initial
    )
    next_observation = [
        any(next_state[i] and emission[i][j] for i in range(states)) for j in range(len(emission[0]))
    ]
    if any(name in posterior for name in HMM_CANONICAL_FIELDS):
        from .hmm_probability import canonical_hmm_reasons

        return canonical_hmm_reasons(
            posterior,
            {
                "filtered": filtered,
                "smoothed": smoothed,
                "next_state": next_state,
                "next_observation": next_observation,
            },
        )
    reasons = []

    def vector(value, support, name):
        if not isinstance(value, list) or len(value) != len(support):
            reasons.append(name + " does not retain the admitted probability axis")
            return
        valid = True
        for index, (number, possible) in enumerate(zip(value, support, strict=True)):
            if (
                type(number) not in (int, float)
                or not math.isfinite(number)
                or not 0 <= number <= 1
                or (number > 0) != possible
            ):
                valid = False
                reasons.append(
                    name + "[" + str(index) + "] contradicts Boolean positive/zero probability support"
                )
        # Every legacy numeric vector must be a probability distribution, not
        # merely a collection of individually bounded, supported cells. Match
        # the existing finite-input normalization tolerance without changing it.
        if valid and not math.isclose(math.fsum(value), 1.0, **UNIT_MASS_TOLERANCE):
            reasons.append(name + " probabilities must sum to one")

    for name, support in (("filtered", filtered), ("smoothed", smoothed)):
        values = posterior.get(name)
        if not isinstance(values, list) or len(values) != len(support):
            reasons.append(name + " does not retain the admitted state-time extent")
        else:
            for time, (row, mask) in enumerate(zip(values, support, strict=True)):
                vector(row, mask, name + "[" + str(time) + "]")
    vector(posterior.get("next_state"), next_state, "next_state")
    vector(posterior.get("next_observation"), next_observation, "next_observation")
    return reasons


def posterior_reasons(model, result):
    """Check probability/covariance support from the model without an oracle.

    Positive observation noise cannot yield a zero conditional variance for a
    non-deterministic scalar state. An actual deterministic state remains allowed.
    NumPyro batch NUTS does not claim filtering or next-state outputs.
    """
    if result.get("status") != "completed" or model["family"] not in (
        "beta_bernoulli",
        "gaussian_mean",
        "categorical_hmm",
        "linear_gaussian_ssm",
    ):
        return []
    posterior = result.get("posterior")
    if not isinstance(posterior, dict):
        return ["posterior is not a structured object"]
    if model["family"] == "categorical_hmm":
        if result.get("algorithm") == "log_forward_backward_exact_v3" and not all(
            name in posterior for name in HMM_CANONICAL_FIELDS
        ):
            return ["analytic HMM v3 requires its complete canonical probability representation"]
        if any(name in posterior for name in HMM_CANONICAL_FIELDS) and (
            result.get("used_backend") != "analytic"
            or result.get("algorithm") != "log_forward_backward_exact_v3"
        ):
            return [
                "canonical HMM centered weights require their actual analytic v3 producer; native support is not inferred"
            ]
        return _hmm_reasons(model, posterior)
    reasons = []

    def scalar(value, name, strict=False):
        if (
            type(value) not in (int, float)
            or not math.isfinite(value)
            or (strict and value <= 0)
            or (not strict and value < 0)
        ):
            reasons.append(name + " is nonfinite, negative, or zero despite positive modeled variance")

    if model["family"] == "beta_bernoulli":
        scalar(posterior.get("variance"), "variance", True)
        mean = posterior.get("mean")
        if type(mean) not in (int, float) or not math.isfinite(mean) or not 0 < mean < 1:
            reasons.append("Beta mean lost interior probability support in float64")
        return reasons
    if model["family"] == "gaussian_mean":
        for name in ("variance", "predictive_variance"):
            scalar(posterior.get(name), name, True)
        return reasons
    p, count = model["parameters"], len(model["observations"])
    for name in ("smoothed_variance", "filtered_variance"):
        values = posterior.get(name)
        if name == "filtered_variance" and result.get("algorithm") == "numpyro_nuts_v1" and values is None:
            continue
        if not isinstance(values, list) or len(values) != count:
            reasons.append(name + " does not retain the admitted state-time extent")
            continue
        for index, value in enumerate(values):
            scalar(
                value,
                name + "[" + str(index) + "]",
                index == 0 or p["process_variance"] > 0 or p["transition"] != 0,
            )
    if "next_variance" in posterior:
        scalar(
            posterior["next_variance"],
            "next_variance",
            not count or p["process_variance"] > 0 or p["transition"] != 0,
        )
    return reasons


def comparison_reasons(family, reference, result):
    """Prevent absolute metric tolerances from admitting collapsed covariance."""
    if family not in ("beta_bernoulli", "gaussian_mean", "linear_gaussian_ssm"):
        return []
    expected, actual = reference.get("posterior"), result.get("posterior")
    if not isinstance(expected, dict) or not isinstance(actual, dict):
        return []
    names = (
        ("variance",)
        if family == "beta_bernoulli"
        else ("variance", "predictive_variance")
        if family == "gaussian_mean"
        else ("filtered_variance", "smoothed_variance", "next_variance")
    )
    reasons = []
    for name in names:
        if name not in expected or actual.get(name) is None:
            continue
        want, got = expected[name], actual[name]
        if not isinstance(want, list):
            want, got = [want], [got]
        if not isinstance(got, list) or len(want) != len(got):
            continue  # The ordinary numeric shape gate reports this separately.
        for index, (a, b) in enumerate(zip(want, got, strict=True)):
            if (
                type(a) in (int, float)
                and a > 0
                and (type(b) not in (int, float) or not math.isfinite(b) or b <= 0)
            ):
                reasons.append(name + "[" + str(index) + "] lost positive finite covariance support")
    return reasons
