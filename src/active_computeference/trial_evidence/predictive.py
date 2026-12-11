"""Bounded Beta-binomial prediction from stable finite-count log recurrences.

The distribution is unchanged. No large nearly equal log-beta functions are
subtracted, and no positive predictive tail is returned as structural zero.
The count bound matches the total retained-trial bound in projection.py.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.special import logsumexp

from ..inference.models import AdmissionError, bounded_integer, number
from ..inference.precision import NumericPrecisionError

MAX_PREDICTIVE_COUNT = 100000
MAX_DRIFT_TESTS = 128 * 32  # Admitted batches times the GNN context-axis bound.


def _log_ratio(left, right):
    """Log of a positive ratio, retaining close magnitudes without overflow."""
    high, low = (left, right) if left >= right else (right, left)
    ratio = (high - low) / low
    result = math.log1p(ratio) if math.isfinite(ratio) else math.log(high) - math.log(low)
    return result if left >= right else -result


def beta_log_probabilities(alpha, beta):
    """Return log success/failure shares without forming alpha+beta or 1-mean."""
    alpha = number(alpha, "alpha", positive=True)
    beta = number(beta, "beta", positive=True)

    def share(selected, other):
        return (
            -math.log1p(other / selected)
            if selected >= other
            else math.log(selected) - math.log(other) - math.log1p(selected / other)
        )

    return share(alpha, beta), share(beta, alpha)


@dataclass(frozen=True)
class BetaBinomialPrediction:
    count: int
    log_probabilities: np.ndarray = field(repr=False)
    _log_cdf: np.ndarray = field(repr=False)
    _log_upper: np.ndarray = field(repr=False)

    def log_probability(self, successes):
        index = bounded_integer(successes, "successes", 0, self.count)
        return float(self.log_probabilities[index])

    def interval(self, mass):
        mass = number(mass, "interval mass", positive=True)
        if mass >= 1:
            raise AdmissionError("interval mass must be below one")
        log_half = -math.log(2)
        log_tail = math.log1p(-mass) + log_half
        if log_tail == log_half:
            raise NumericPrecisionError("positive interval mass cannot retain distinct tail quantiles in float64")
        lower = int(np.searchsorted(self._log_cdf, log_tail, side="left"))
        # Compare survival mass directly; 1-tail can round to one.
        upper_candidates = np.flatnonzero(self._log_upper[1:] <= log_tail)
        upper = int(upper_candidates[0]) if upper_candidates.size else self.count
        if not 0 <= lower <= upper <= self.count:
            raise NumericPrecisionError("predictive interval cannot retain ordered finite-count bounds")
        return [lower, upper]

    def two_sided_tail(self, successes):
        index = bounded_integer(successes, "successes", 0, self.count)
        log_tail = min(0.0, math.log(2) + min(float(self._log_cdf[index]), float(self._log_upper[index])))
        probability = math.exp(log_tail)
        if probability == 0:
            raise NumericPrecisionError("positive predictive tail probability is below float64 output range")
        return probability


def beta_binomial(count, alpha, beta):
    """Build at most 100001 finite log masses with two linear recurrences.

    A mode anchor keeps central masses close to zero even when endpoint log
    probabilities are enormous. Normalization is of mathematical weights;
    supplied model parameters and observations are never altered.
    """
    count = bounded_integer(count, "predictive count", 0, MAX_PREDICTIVE_COUNT)
    alpha = number(alpha, "alpha", positive=True)
    beta = number(beta, "beta", positive=True)
    if alpha > 1 and beta > 1:
        left, right = alpha - 1, beta - 1
        ratio = (left / right) / (1 + left / right) if left <= right else 1 / (1 + right / left)
        mode = min(count, int((count + 1) * ratio))
    else:
        mode = count if alpha > beta else 0
    logits = np.empty(count + 1, dtype=np.float64)
    logits[mode] = 0.0

    def increment(index):
        return _log_ratio(count - index, index + 1) + _log_ratio(
            alpha + index, beta + (count - index - 1)
        )

    for indexes, direction in ((range(mode, count), 1), (range(mode - 1, -1, -1), -1)):
        value, correction = 0.0, 0.0
        for index in indexes:
            term = direction * increment(index) - correction
            updated = value + term
            correction = (updated - value) - term
            value = updated
            logits[index + 1 if direction == 1 else index] = value
    logits -= float(np.max(logits))
    logits -= float(logsumexp(logits))
    if not np.isfinite(logits).all():
        raise NumericPrecisionError("predictive log probabilities exceed finite float64 range")
    log_cdf = np.minimum(np.logaddexp.accumulate(logits), 0.0)
    log_upper = np.minimum(np.logaddexp.accumulate(logits[::-1])[::-1], 0.0)
    log_cdf[-1], log_upper[0] = 0.0, 0.0
    for array in (logits, log_cdf, log_upper):
        array.setflags(write=False)
    return BetaBinomialPrediction(count, logits, log_cdf, log_upper)


def predictive_drift_tests(groups, posteriors, family_wise_alpha):
    """Retain each declared group and each unavailable numerical observation."""
    if not 1 <= len(groups) <= MAX_DRIFT_TESTS or len(groups) != len(posteriors):
        raise AdmissionError("predictive drift requires one bounded posterior per group/context test")
    counts = [bounded_integer(row["observed"], "observed count", 0, MAX_PREDICTIVE_COUNT) for row in groups]
    if sum(counts) > MAX_PREDICTIVE_COUNT:
        raise AdmissionError("predictive drift exceeds the total retained-trial budget")
    alpha = number(family_wise_alpha, "family-wise alpha", positive=True)
    if alpha >= 1:
        raise AdmissionError("family-wise alpha must be below one")
    threshold = alpha / len(groups)
    tests, errors = [], []
    for row, posterior, count in zip(groups, posteriors, counts, strict=True):
        try:
            if threshold == 0:
                raise NumericPrecisionError("positive Bonferroni threshold is below float64 output range")
            distribution = beta_binomial(count, posterior["alpha"], posterior["beta"])
            tail = distribution.two_sided_tail(row["ones"])
            tests.append(
                {**row, "two_sided_predictive_tail_probability": tail,
                 "bonferroni_threshold": threshold, "flagged": tail < threshold}
            )
        except NumericPrecisionError as error:
            reason = "numeric_precision_unsupported: " + str(error)
            label = row.get("context", row["group"]) + ": " + row["group"]
            errors.append(label + ": " + reason)
            tests.append(
                {**row, "two_sided_predictive_tail_probability": None,
                 "bonferroni_threshold": threshold if threshold else None,
                 "flagged": None, "precision_error": reason}
            )
    return tests, errors
