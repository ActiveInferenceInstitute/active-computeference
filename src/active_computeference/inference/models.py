"""Admission rules and frozen conventions shared by inference implementations."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any

FAMILIES = {
    "beta_bernoulli": "beta_bernoulli",
    "contextual_beta_bernoulli": "contextual_beta_bernoulli",
    "gaussian_mean": "gaussian_mean",
    "categorical_hmm": "categorical_hmm",
    "hmm": "categorical_hmm",
    "linear_gaussian_ssm": "linear_gaussian_ssm",
    "lgssm": "linear_gaussian_ssm",
}
MAX_OBSERVATIONS = 4096
MAX_STATES = 32
UNIT_MASS_TOLERANCE = MappingProxyType({"rel_tol": 1e-9, "abs_tol": 1e-10})


def has_hmm_support(parameters: Mapping[str, Any], observations: Sequence[Any]) -> bool:
    """Boolean path existence only; this never computes likelihoods or posteriors.

    Parameters and observations must already have passed ``prepare``. This exact
    structural check prevents native probability regularization from admitting a
    mathematically impossible target. Tiny positive probabilities remain positive.
    """
    reachable = [value > 0 for value in parameters["initial"]]
    for time, observation in enumerate(observations):
        if time:
            reachable = [
                any(
                    reachable[previous] and parameters["transition"][previous][state] > 0
                    for previous in range(len(reachable))
                )
                for state in range(len(reachable))
            ]
        if observation is not None:
            reachable = [
                present and parameters["emission"][state][observation] > 0
                for state, present in enumerate(reachable)
            ]
        if not any(reachable):
            return False
    return True


class AdmissionError(ValueError):
    """A model or request is outside the explicitly supported mathematical domain."""


def number(value: Any, name: str, *, positive: bool = False, nonnegative: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AdmissionError(f"{name} must be a finite number")
    try:
        result = float(value)
    except OverflowError as exc:
        raise AdmissionError(f"{name} must be finite") from exc
    if not math.isfinite(result):
        raise AdmissionError(f"{name} must be finite")
    if positive and result <= 0:
        raise AdmissionError(f"{name} must be positive")
    if nonnegative and result < 0:
        raise AdmissionError(f"{name} must be nonnegative")
    return result


def bounded_integer(value: Any, name: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise AdmissionError(f"{name} must be an integer in [{low}, {high}]")
    return value


def probability_vector(value: Any, name: str, *, max_size: int = MAX_STATES) -> list[float]:
    if not isinstance(value, (list, tuple)) or not 1 <= len(value) <= max_size:
        raise AdmissionError(f"{name} must contain 1 to {max_size} probabilities")
    result = [number(x, name, nonnegative=True) for x in value]
    if any(probability > 1 for probability in result):
        raise AdmissionError(f"{name} probabilities must lie between zero and one")
    if not math.isclose(math.fsum(result), 1.0, **UNIT_MASS_TOLERANCE):
        raise AdmissionError(f"{name} must sum to one; probabilities are not silently normalized")
    return result


def _matrix(value: Any, name: str, rows: int, columns: int) -> list[list[float]]:
    if not isinstance(value, (list, tuple)) or len(value) != rows:
        raise AdmissionError(f"{name} must have {rows} rows")
    result = [probability_vector(row, name, max_size=MAX_STATES) for row in value]
    if any(len(row) != columns for row in result):
        raise AdmissionError(f"{name} must have {columns} columns")
    return result


def _observations(data: Any) -> list[Any]:
    if isinstance(data, Mapping):
        if "observations" not in data:
            raise AdmissionError("data must contain observations")
        data = data["observations"]
    if not isinstance(data, Sequence) or isinstance(data, (str, bytes)):
        raise AdmissionError("observations must be a list")
    if len(data) > MAX_OBSERVATIONS:
        raise AdmissionError(f"at most {MAX_OBSERVATIONS} observations are supported")
    return list(data)


def _scalar(value: Any, name: str) -> Any:
    # Native GNN scalar matrices are accepted only when their shape really is 1x1.
    while isinstance(value, (list, tuple)) and len(value) == 1:
        value = value[0]
    return value


def _keys(parameters: dict[str, Any], allowed: set[str]) -> None:
    unknown = set(parameters) - allowed
    if unknown:
        raise AdmissionError(f"unknown model parameters: {sorted(unknown, key=str)}")


def _transpose_native(value: Any, name: str) -> list[list[Any]]:
    if (
        not isinstance(value, (list, tuple))
        or not value
        or not all(isinstance(row, (list, tuple)) and row for row in value)
        or any(len(row) != len(value[0]) for row in value)
    ):
        raise AdmissionError(f"{name} must be a rectangular nonempty matrix")
    return list(map(list, zip(*value, strict=True)))


def prepare(family: str, parameters: Mapping[str, Any], data: Any) -> dict[str, Any]:
    """Validate inputs without fitting, clipping, renormalizing or choosing a backend.

    HMM matrices are row stochastic: transition[previous,next], emission[state,obs].
    The first observation belongs to the initial state (there is no initial transition).
    The admitted LGSSM is scalar, with the same initial-time convention.
    """
    if not isinstance(family, str) or family not in FAMILIES:
        raise AdmissionError(f"unsupported model family: {family}")
    family = FAMILIES[family]
    if not isinstance(parameters, Mapping):
        raise AdmissionError("parameters must be an object")
    p = dict(parameters)
    observations = _observations(data)
    try:
        if family == "contextual_beta_bernoulli":
            _keys(p, {"alpha", "beta"})
            if any(not isinstance(p.get(key), (list, tuple)) for key in ("alpha", "beta")):
                raise AdmissionError("contextual priors require explicit alpha/beta vectors")
            count = len(p["alpha"])
            if not 2 <= count <= 32 or len(p["beta"]) != count:
                raise AdmissionError("contextual priors require matching vectors of length 2..32")
            p = {key: [number(x, key, positive=True) for x in p[key]] for key in ("alpha", "beta")}
            admitted = []
            for item in observations:
                if not isinstance(item, dict) or set(item) != {"context", "value"}:
                    raise AdmissionError("contextual observations require exactly context and value")
                index = bounded_integer(item["context"], "context", 0, count - 1)
                y = item["value"]
                if y is not None and (type(y) is not int or y not in (0, 1)):
                    raise AdmissionError("contextual outcomes require integer 0/1 or null")
                admitted.append({"context": index, "value": y})
            observations = admitted
        elif family == "beta_bernoulli":
            _keys(p, {"alpha", "beta"})
            p = {key: number(p[key], key, positive=True) for key in ("alpha", "beta")}
            for y in observations:
                if y is not None and (not isinstance(y, (int, float, bool)) or y not in (0, 1)):
                    raise AdmissionError("Bernoulli observations must be 0, 1 or null")
            observations = [None if y is None else int(y) for y in observations]
        elif family == "gaussian_mean":
            _keys(p, {"prior_mean", "prior_variance", "observation_variance"})
            p = {
                "prior_mean": number(p["prior_mean"], "prior_mean"),
                "prior_variance": number(p["prior_variance"], "prior_variance", positive=True),
                "observation_variance": number(
                    p["observation_variance"], "observation_variance", positive=True
                ),
            }
            observations = [None if y is None else number(y, "observation") for y in observations]
        elif family == "categorical_hmm":
            if {"A", "B", "D"} <= p.keys():
                _keys(p, {"A", "B", "D"})
                p = {
                    "initial": p["D"],
                    "transition": _transpose_native(p["B"], "B"),
                    "emission": _transpose_native(p["A"], "A"),
                }
            _keys(p, {"initial", "transition", "emission"})
            initial = probability_vector(p["initial"], "initial")
            states = len(initial)
            emission = p["emission"]
            if not isinstance(emission, (list, tuple)) or not emission or not emission[0]:
                raise AdmissionError("emission must be a nonempty matrix")
            categories = len(emission[0])
            p = {
                "initial": initial,
                "transition": _matrix(p["transition"], "transition", states, states),
                "emission": _matrix(emission, "emission", states, categories),
            }
            observations = [
                None if y is None else bounded_integer(y, "category", 0, categories - 1) for y in observations
            ]
        else:
            if "F" in p:
                _keys(p, {"F", "H", "Q", "R", "prior_mean", "prior_cov"})
                p = {
                    "initial_mean": _scalar(p["prior_mean"], "prior_mean"),
                    "initial_variance": _scalar(p["prior_cov"], "prior_cov"),
                    "transition": _scalar(p["F"], "F"),
                    "process_variance": _scalar(p["Q"], "Q"),
                    "observation": _scalar(p["H"], "H"),
                    "observation_variance": _scalar(p["R"], "R"),
                }
            _keys(
                p,
                {
                    "initial_mean",
                    "initial_variance",
                    "transition",
                    "process_variance",
                    "observation",
                    "observation_variance",
                },
            )
            positive = {"initial_variance", "observation_variance"}
            p = {
                key: number(p[key], key, positive=key in positive, nonnegative=key == "process_variance")
                for key in (
                    "initial_mean",
                    "initial_variance",
                    "transition",
                    "process_variance",
                    "observation",
                    "observation_variance",
                )
            }
            observations = [None if y is None else number(y, "observation") for y in observations]
    except (KeyError, TypeError, IndexError) as exc:
        raise AdmissionError(f"missing or malformed {family} parameters: {exc}") from exc
    return {"family": family, "parameters": p, "observations": observations}
