"""Held-out scoring and deliberate discrepancy review, without invented qualification."""

from __future__ import annotations

import math
import statistics
from fractions import Fraction

from .contracts import CalibrationProtocol, Discrepancy


def _scalar(value, name="calibration values"):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(name + " must be finite real scalars")
    try:
        number = float(value)
    except OverflowError as error:
        raise ValueError(name + " must be finite real scalars") from error
    if not math.isfinite(number):
        raise ValueError(name + " must be finite real scalars")
    return number


def score(protocol: dict, observations: list[dict]) -> dict:
    contract = CalibrationProtocol.model_validate(protocol)
    if not isinstance(observations, list) or any(not isinstance(row, dict) for row in observations):
        raise ValueError("calibration observations must be a list of objects")
    if any(x.get("group") is not None and not isinstance(x["group"], str) for x in observations):
        raise ValueError("calibration group names must be strings or null")
    accepted_groups = set(contract.test_groups)
    test = [x for x in observations if x.get("group") in accepted_groups]
    if not test:
        return {"status": "inconclusive", "reason": "no held-out observations", "sample_size": 0}
    paired = [x for x in test if x.get("observed") is not None and x.get("predicted") is not None]
    missing = len(test) - len(paired)
    if not paired:
        return {
            "status": "inconclusive",
            "reason": "all held-out observations are missing",
            "sample_size": 0,
            "missing": missing,
        }
    observed = [_scalar(x["observed"]) for x in paired]
    predicted = [_scalar(x["predicted"]) for x in paired]
    residual = [prediction - observation for prediction, observation in zip(predicted, observed, strict=True)]
    if any(not math.isfinite(value) for value in residual):
        raise ValueError("calibration residual exceeds finite float64 range; rescale observations")
    scale, count = max(map(abs, residual)), len(residual)
    # Scale before squaring. The stdlib mean/pstdev routines retain cancellation
    # and avoid overflowing intermediate sums of finite binary-float inputs.
    metrics = {
        "mae": statistics.mean(map(abs, residual)),
        "rmse": scale * math.sqrt(math.fsum((value / scale) ** 2 for value in residual) / count)
        if scale
        else 0.0,
        "bias_abs": abs(statistics.mean(residual)),
        "missing_fraction": missing / len(test),
    }
    if scale and (metrics["mae"] == 0 or metrics["rmse"] == 0):
        raise ValueError("calibration error is positive below float64 output range; rescale observations")
    if metrics["bias_abs"] == 0:
        try:
            nonzero_bias = math.fsum(residual) != 0
        except OverflowError:
            # Only exceptional cancellation needs exact accumulation; binary
            # float ratios have a bounded denominator, independent of sample count.
            nonzero_bias = sum(map(Fraction, residual), Fraction(0)) != 0
        if nonzero_bias:
            raise ValueError("calibration bias is positive below float64 output range; rescale observations")
    # Population deviation / sqrt(n-1) equals sample deviation / sqrt(n),
    # without first constructing a potentially overflowing sample deviation.
    standard_error = statistics.pstdev(residual) / math.sqrt(count - 1) if count > 1 else None
    if standard_error == 0 and any(value != residual[0] for value in residual):
        raise ValueError("calibration standard error is positive below float64 output range")
    if not all(math.isfinite(value) for value in metrics.values()) or (
        standard_error is not None and not math.isfinite(standard_error)
    ):
        raise ValueError("calibration statistics exceed finite float64 range; rescale observations")
    if all("lower" in x and "upper" in x for x in paired):
        bounds = [
            (
                _scalar(x["lower"], "prediction interval bounds"),
                _scalar(x["upper"], "prediction interval bounds"),
            )
            for x in paired
        ]
        if any(lower > upper for lower, upper in bounds):
            raise ValueError("prediction intervals must have finite ordered bounds")
        metrics["interval_miscoverage"] = 1 - sum(
            lower <= value <= upper for (lower, upper), value in zip(bounds, observed, strict=True)
        ) / len(paired)
    unknown = set(contract.metrics) - metrics.keys()
    if unknown:
        return {"status": "unsupported", "reason": "unsupported metrics: " + ",".join(sorted(unknown))}
    if set(contract.thresholds) != set(contract.metrics):
        raise ValueError("each metric requires exactly one maximum-error threshold")
    passed = all(metrics[name] <= contract.thresholds[name] for name in contract.metrics)
    return {
        "status": "passed" if passed else "failed",
        "plane": "empirical-calibration"
        if contract.target_kind in ("virtual", "physical")
        else "simulator-comparison",
        "target": contract.target,
        "target_kind": contract.target_kind,
        "protocol_id": contract.protocol_id,
        "sample_size": len(paired),
        "missing": missing,
        "metrics": metrics,
        "thresholds": contract.thresholds,
        "test_groups": contract.test_groups,
        "uncertainty": {"residual_standard_error": standard_error},
        "limitations": [
            "standard error assumes independent residuals; correlated workloads require grouped uncertainty estimation"
        ],
    }


def review(record: dict, *, adoption: str, reviewer: str, rationale: str) -> dict:
    existing = Discrepancy.model_validate(record)
    return Discrepancy.model_validate(
        {**existing.model_dump(), "adoption": adoption, "reviewer": reviewer, "rationale": rationale}
    ).model_dump(mode="json")
