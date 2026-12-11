"""Canonical centered HMM log weights and honest optional float64 projections.

Finite weights define probabilities by real softmax per vector. A null weight
means mathematical zero; a null probability projection means positive mass lost
by the float64 projection. No floor, clipping or backend substitution is used.
"""

from __future__ import annotations

import math
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .precision import NumericPrecisionError

REPRESENTATION = "hmm-centered-log-weights.v1"
PROJECTION = "float64-or-null-positive-underflow.v1"
FIELDS = ("filtered", "smoothed", "next_state", "next_observation")
PROJECTION_REL_TOL = 1e-9
PROJECTION_MASS_ROUNDOFF = 8 * math.ulp(1.0)
Finite = Annotated[float, Field(allow_inf_nan=False)]
Cell = Finite | None
Vector = Annotated[list[Cell], Field(max_length=32)]
Rows = Annotated[list[Vector], Field(max_length=4096)]
Index = Annotated[int, Field(ge=0, le=4095)]
SupportVector = Annotated[list[bool], Field(max_length=32)]
SupportRows = Annotated[list[SupportVector], Field(max_length=4096)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class HMMWeightAxes(_Strict):
    filtered: Rows
    smoothed: Rows
    next_state: Vector
    next_observation: Vector


class HMMSupportAxes(_Strict):
    filtered: SupportRows
    smoothed: SupportRows
    next_state: SupportVector
    next_observation: SupportVector


class HMMProjectionLoss(_Strict):
    field: Literal["filtered", "smoothed", "next_state", "next_observation"]
    index: Annotated[list[Index], Field(min_length=1, max_length=2)]


class HMMFloat64Projection(_Strict):
    semantics: Literal["float64-or-null-positive-underflow.v1"]
    complete: bool
    underflow: Annotated[list[HMMProjectionLoss], Field(max_length=262208)]


class HMMCanonicalPosterior(HMMWeightAxes):
    representation: Literal["hmm-centered-log-weights.v1"]
    centered_log_weights: HMMWeightAxes
    probability_support: HMMSupportAxes
    float64_projection: HMMFloat64Projection
    log_evidence: Finite


def _softmax_projection(weights):
    """Project max-centered weights, including subnormals, after normalization."""
    normalizer = math.log(math.fsum(math.exp(weight) for weight in weights if weight is not None))
    return [0.0 if weight is None else math.exp(weight - normalizer) for weight in weights]


def _encode_axes(log_axes, probabilities, fields):
    """Preserve normalized ordinary projections and compute unavailable cells.

    Admitted near-unit input rows can leave raw forecast masses off unit mass.
    Normalizing the output vector preserves its relative canonical weights and
    leaves the original model factors and ordered evidence calculation intact.
    """
    result = {"representation": REPRESENTATION, "centered_log_weights": {}, "probability_support": {}}
    losses = []

    def vector(logs, projected, name, prefix):
        logs = list(map(float, logs))
        if any(math.isnan(value) or value == math.inf for value in logs):
            raise NumericPrecisionError("HMM canonical log weights are nonfinite")
        finite = [value for value in logs if value != -math.inf]
        if not finite:
            raise NumericPrecisionError("HMM completed probability vector has no support")
        center = max(finite)
        weights = [None if value == -math.inf else value - center for value in logs]
        if any(weight is not None and not math.isfinite(weight) for weight in weights):
            raise NumericPrecisionError("HMM centered log weight exceeds finite range")
        support = [weight is not None for weight in weights]
        values = list(map(float, projected))
        if len(values) != len(weights):
            raise ValueError("HMM log and probability axes differ")
        if any(
            not math.isfinite(value) or value < 0 or (not possible and value != 0)
            for value, possible in zip(values, support, strict=True)
        ):
            raise NumericPrecisionError("HMM raw projection is nonfinite, negative or contradicts structural zero")
        normalized = _softmax_projection(weights)
        if not (
            all(
                value <= 1 and math.isclose(value, expected, rel_tol=PROJECTION_REL_TOL, abs_tol=0)
                for value, expected in zip(values, normalized, strict=True)
            )
            and math.isclose(math.fsum(values), 1.0, rel_tol=0, abs_tol=PROJECTION_MASS_ROUNDOFF)
        ):
            values = normalized
        for index, (possible, probability) in enumerate(zip(support, values, strict=True)):
            if possible and probability == 0:
                values[index] = None
                losses.append({"field": name, "index": [*prefix, index]})
        return weights, values, support

    for name in fields:
        logs, projected = log_axes[name], probabilities[name]
        if name in ("filtered", "smoothed"):
            rows = [
                vector(a, b, name, [time]) for time, (a, b) in enumerate(zip(logs, projected, strict=True))
            ]
            weights, values, support = ([row[index] for row in rows] for index in range(3))
        else:
            weights, values, support = vector(logs, projected, name, [])
        result["centered_log_weights"][name] = weights
        result[name] = values
        result["probability_support"][name] = support
    result["float64_projection"] = {"semantics": PROJECTION, "complete": not losses, "underflow": losses}
    return result


def encode_hmm_posterior(log_axes, probabilities, log_evidence):
    """Completed analytic posterior, with finite canonical weights on all axes."""
    return {**_encode_axes(log_axes, probabilities, FIELDS), "log_evidence": log_evidence}


def encode_hmm_filtered_prefix(logs, probabilities):
    """A successful prefix retained before a structurally impossible record.

    This partial receipt contains only filtered vectors; it never advertises a
    conditional distribution after impossible evidence or a next-state forecast.
    """
    return _encode_axes({"filtered": logs}, {"filtered": probabilities}, ("filtered",))


def canonical_hmm_reasons(posterior, supports):
    """Validate axes/support/softmax gauge/projection, without refitting the HMM."""
    try:
        HMMCanonicalPosterior.model_validate(posterior)
    except ValueError as error:
        return ["invalid canonical HMM schema: " + str(error)[:1200]]
    reasons, losses = [], []

    def vector(value, weights, declared, actual, name, prefix):
        if not all(isinstance(row, list) and len(row) == len(actual) for row in (value, weights, declared)):
            reasons.append(name + " does not retain the admitted probability axis")
            return
        if any(
            type(mask) is not bool or mask is not wanted
            for mask, wanted in zip(declared, actual, strict=True)
        ):
            reasons.append(name + " support mask contradicts Boolean model support")
        finite = [weight for weight in weights if weight is not None]
        if not finite or max(finite) != 0:
            reasons.append(name + " weights are not in the canonical max-zero gauge")
            return
        projected = _softmax_projection(weights)
        for index, (probability, weight, possible, expected) in enumerate(
            zip(value, weights, actual, projected, strict=True)
        ):
            label = name + str([*prefix, index])
            if not possible:
                if weight is not None or type(probability) not in (int, float) or probability != 0:
                    reasons.append(label + " does not retain structural zero")
                continue
            if weight is None or type(weight) not in (int, float) or not math.isfinite(weight) or weight > 0:
                reasons.append(label + " lost positive canonical log support")
                continue
            if expected == 0:
                losses.append({"field": name, "index": [*prefix, index]})
                if probability is not None:
                    reasons.append(label + " positive projection underflow must be null")
            elif (
                probability is None
                or type(probability) not in (int, float)
                or not math.isfinite(probability)
                or not 0 < probability <= 1
            ):
                reasons.append(label + " has an unavailable or invalid representable projection")
            elif not math.isclose(probability, expected, rel_tol=PROJECTION_REL_TOL, abs_tol=0):
                reasons.append(label + " projection contradicts canonical softmax")

    for name in FIELDS:
        actual = supports[name]
        values, weights, declared = (
            posterior[name],
            posterior["centered_log_weights"][name],
            posterior["probability_support"][name],
        )
        if name in ("filtered", "smoothed"):
            if any(len(rows) != len(actual) for rows in (values, weights, declared)):
                reasons.append(name + " does not retain state-time extent")
                continue
            for time, (value, weight, mask, wanted) in enumerate(
                zip(values, weights, declared, actual, strict=True)
            ):
                vector(value, weight, mask, wanted, name, [time])
        else:
            vector(values, weights, declared, actual, name, [])
    if posterior["float64_projection"]["underflow"] != losses or posterior["float64_projection"][
        "complete"
    ] is not (not losses):
        reasons.append("HMM projection metadata does not name the exact underflow coordinates")
    return reasons


def require_float64_belief(value):
    """A float64-only planner/controller must refuse an unavailable projection."""
    if (
        not isinstance(value, list)
        or not value
        or any(type(x) not in (int, float) or not math.isfinite(x) or not 0 <= x <= 1 for x in value)
    ):
        raise NumericPrecisionError(
            "controller requires a representable float64 filtered belief; canonical HMM log weights are retained"
        )
    return value
