"""Independent state-path oracle for the tiny-support HMM and its zero control."""

import itertools
import json
import math
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path

import pytest

from active_computeference.inference import PROTOCOL_VERSION, _decode_response, infer
from active_computeference.inference.comparison import _agreement, compare_backends
from active_computeference.notation.loader import load_model

MODEL = Path(__file__).resolve().parents[1] / "models/examples/hmm_tiny_support.gnn.md"
RECORD = [1, None, 0]


@pytest.fixture(scope="module")
def paired_models():
    supported = load_model(MODEL)["parameters"]
    # A[observation,state] has been transposed by the loader. Remove only the
    # selected likelihood from state 0's emission row, then renormalize it.
    emission = [row.copy() for row in supported["emission"]]
    emission[0][0] = 0.0
    remaining = sum(map(Fraction, emission[0]))
    emission[0] = [float(Fraction(value) / remaining) for value in emission[0]]
    return supported, {**supported, "emission": emission}


def _enumerate(parameters, observations):
    # Use the exact rational values of the actual binary64 inputs, including
    # their admitted rounding, rather than renormalizing any source factors.
    initial = list(map(Fraction, parameters["initial"]))
    transition = [list(map(Fraction, row)) for row in parameters["transition"]]
    emission = [list(map(Fraction, row)) for row in parameters["emission"]]
    states = range(len(initial))

    def paths(record):
        return {
            path: initial[path[0]]
            * math.prod(transition[left][right] for left, right in zip(path, path[1:]))
            * math.prod(emission[state][y] for state, y in zip(path, record, strict=True) if y is not None)
            for path in itertools.product(states, repeat=len(record))
        }

    def normalize(masses):
        total = sum(masses)
        return [mass / total for mass in masses]

    def marginal(weights, time):
        return normalize([sum(mass for path, mass in weights.items() if path[time] == k) for k in states])

    length = len(observations)
    full = paths(observations)
    evidence = sum(full.values())
    if not evidence:
        return evidence, None
    return evidence, {
        "filtered": [marginal(paths(observations[:t + 1]), t) for t in range(length)],
        "smoothed": [marginal(full, t) for t in range(length)],
        "next_state": marginal(paths([*observations, None]), length),
        "next_observation": normalize(
            [sum(paths([*observations, y]).values()) for y in range(len(emission[0]))]
        ),
    }


def _log(value):
    with localcontext() as context:
        context.prec = 80
        return float((Decimal(value.numerator) / Decimal(value.denominator)).ln())


def _assert_axes(posterior, expected, *, canonical=False):
    losses = []
    for field, values in expected.items():
        is_trace = field in ("filtered", "smoothed")
        actual = posterior[field]
        assert len(actual) == len(values)
        for time, row in enumerate(values if is_trace else [values]):
            projected = actual[time] if is_trace else actual
            assert len(projected) == len(row)
            if canonical:
                masks = posterior["probability_support"][field]
                assert (masks[time] if is_trace else masks) == [mass > 0 for mass in row]
                weights = posterior["centered_log_weights"][field]
                weights = weights[time] if is_trace else weights
                assert len(weights) == len(row)
                peak = max(row)
            for index, (mass, value) in enumerate(zip(row, projected, strict=True)):
                if canonical and mass:
                    assert weights[index] == pytest.approx(_log(mass / peak), rel=0, abs=1e-9)
                elif canonical:
                    assert weights[index] is None
                if not mass:
                    assert value == 0.0
                elif float(mass) == 0.0:
                    assert canonical and value is None
                    losses.append({"field": field, "index": [time, index] if is_trace else [index]})
                else:
                    assert value > 0
                    assert value == pytest.approx(float(mass), rel=1e-9, abs=0)
    if canonical:
        assert posterior["float64_projection"]["underflow"] == losses
        assert posterior["float64_projection"]["complete"] is (not losses)


def _assert_supported(result, oracle, backend):
    evidence, axes = oracle
    assert result["status"] == "completed", result
    assert result["executed"] is True and result["used_backend"] == backend
    posterior = result["posterior"]
    assert posterior["log_evidence"] == pytest.approx(_log(evidence), rel=0, abs=1e-9)
    _assert_axes(posterior, axes, canonical=backend == "analytic")


def test_analytic_distinguishes_underflow_from_impossibility(paired_models):
    supported, impossible = paired_models
    evidence, axes = _enumerate(supported, RECORD)
    assert 0 < evidence and float(evidence) == 0.0
    assert _enumerate(impossible, RECORD) == (0, None)
    assert sum(map(Fraction, impossible["emission"][0])) == 1

    def analytic(parameters, record):
        return compare_backends("hmm", parameters, record, backends=("analytic",))["results"]["analytic"]

    _assert_supported(analytic(supported, RECORD), (evidence, axes), "analytic")

    prefix = RECORD[:-1]
    positive_prefix = _enumerate(supported, prefix)
    rare_prediction = positive_prefix[1]["next_observation"][0]
    assert 0 < rare_prediction and float(rare_prediction) == 0.0
    _assert_supported(analytic(supported, prefix), positive_prefix, "analytic")

    result = analytic(impossible, RECORD)
    assert result["status"] == "impossible_evidence"
    assert result["executed"] is True and result["used_backend"] == "analytic"
    posterior = result["posterior"]
    assert posterior["impossible_at"] == len(prefix)
    assert posterior["evidence_probability"] == 0.0 and posterior["log_evidence"] is None
    assert posterior["smoothed"] is None
    assert "next_state" not in posterior and "next_observation" not in posterior
    _assert_axes(posterior["filtered_prefix"], {"filtered": _enumerate(impossible, prefix)[1]["filtered"]},
                 canonical=True)
    assert posterior["filtered"] == posterior["filtered_prefix"]["filtered"]


@pytest.mark.parametrize("status", ["completed", "impossible_evidence", "unavailable", "unsupported"])
@pytest.mark.parametrize("exit_code", [0, 1])
def test_native_non_error_response_requires_zero_exit(paired_models, status, exit_code):
    executed = status in ("completed", "impossible_evidence")
    response = {
        "protocol_version": PROTOCOL_VERSION,
        "status": status,
        "executed": executed,
        "used_backend": "numpyro" if executed else None,
        "diagnostics": {},
    }
    if status == "completed":
        response.update(algorithm="numpyro_funsor_exact_enumeration_v1", posterior={"log_evidence": -1.0})
    elif status == "unavailable":
        response["error"] = {"code": "dependency_unavailable", "message": "NumPyro is not installed"}
    elif status == "unsupported":
        response["error"] = {"code": "enumeration_budget", "message": "HMM exceeds the enumeration budget"}

    result = _decode_response(json.dumps(response), "", exit_code, "numpyro")
    assert result["diagnostics"]["process_exit_code"] == exit_code
    if exit_code != 0:
        assert result["status"] == "failed"
        assert result["error"]["code"] == "backend_process_error"
        assert result["executed"] is True and result["used_backend"] is None
    else:
        assert result["status"] == status

    if status == "unavailable":
        supported, _ = paired_models
        reference = infer("hmm", supported, RECORD)
        agreement = _agreement("categorical_hmm", reference, result)
        assert agreement["status"] == "not_assessed"
        if exit_code == 0:
            assert result["error"]["code"] == "dependency_unavailable"
            assert agreement["reason"] == "native backend is unavailable"
        else:
            assert agreement["reason"] == "both computations must complete"


@pytest.mark.parametrize(
    ("reported_backend", "executed", "valid"),
    [
        pytest.param("numpyro", True, True, id="matching"),
        pytest.param("rxinfer", True, False, id="wrong-backend"),
        pytest.param(None, False, False, id="unexecuted"),
    ],
)
def test_native_impossibility_requires_matching_execution(paired_models, reported_backend, executed, valid):
    supported, _ = paired_models
    reference = infer("hmm", supported, RECORD)
    assert reference["status"] == "completed"

    response = json.dumps({
        "protocol_version": PROTOCOL_VERSION,
        "status": "impossible_evidence",
        "executed": executed,
        "used_backend": reported_backend,
        "algorithm": "numpyro_funsor_exact_enumeration_v1",
        "posterior": {
            "filtered": None,
            "smoothed": None,
            "log_evidence": None,
            "evidence_probability": 0.0,
        },
        "diagnostics": {},
    })
    result = _decode_response(response, "", 0, "numpyro")
    agreement = _agreement("categorical_hmm", reference, result)
    if valid:
        assert result["status"] == "impossible_evidence"
        assert agreement["status"] == "failed"
        assert "observation support" in agreement["reason"]
    else:
        assert result["status"] == "failed"
        assert result["error"]["code"] == "execution_identity_mismatch"
        assert result["used_backend"] is None
        assert agreement["status"] == "not_assessed"
        assert "model admission" not in agreement["reason"]


@pytest.mark.parametrize(
    "posterior",
    [
        pytest.param({"log_evidence": -1.0, "evidence_probability": 0.5}, id="both-contradict"),
        pytest.param({"log_evidence": -1400.0, "evidence_probability": 0.0}, id="finite-log-underflow"),
        pytest.param({"log_evidence": None, "evidence_probability": 0.5}, id="positive-probability"),
        pytest.param({"evidence_probability": -0.5}, id="negative-probability"),
        pytest.param({"evidence_probability": False}, id="boolean-probability"),
        pytest.param({"smoothed": [[0.25, 0.75]]}, id="smoothed"),
        pytest.param({"next_state": [0.25, 0.75]}, id="next-state"),
        pytest.param({"next_observation": [0.25, 0.75]}, id="next-observation"),
        pytest.param({"centered_log_weights": {"next_state": [0.0, -1.0]}}, id="canonical-forecast"),
        pytest.param(
            {"filtered_prefix": {"probability_support": {"smoothed": [[True, True]]}}},
            id="prefix-smoothed-support",
        ),
        pytest.param([], id="malformed-posterior"),
    ],
)
def test_native_impossibility_rejects_contradictory_posterior(paired_models, posterior):
    supported, _ = paired_models
    reference = infer("hmm", supported, RECORD)
    assert reference["status"] == "completed"
    response = json.dumps({
        "protocol_version": PROTOCOL_VERSION,
        "status": "impossible_evidence",
        "executed": True,
        "used_backend": "numpyro",
        "algorithm": "numpyro_funsor_exact_enumeration_v1",
        "posterior": posterior,
        "diagnostics": {},
    })

    result = _decode_response(response, "", 0, "numpyro")
    assert result["status"] == "failed"
    assert result["error"]["code"] == "invalid_backend_response"
    assert result["executed"] is True and result["used_backend"] is None
    agreement = _agreement("categorical_hmm", reference, result)
    assert agreement["status"] == "not_assessed"
    assert agreement["metrics"] == {}


def test_native_impossibility_preserves_filtered_prefix(paired_models):
    _, impossible = paired_models
    posterior = infer("hmm", impossible, RECORD)["posterior"]
    assert posterior["filtered_prefix"]["filtered"] == posterior["filtered"]
    response = json.dumps({
        "protocol_version": PROTOCOL_VERSION,
        "status": "impossible_evidence",
        "executed": True,
        "used_backend": "numpyro",
        "posterior": posterior,
        "diagnostics": {},
    })

    result = _decode_response(response, "", 0, "numpyro")
    assert result["status"] == "impossible_evidence"
    assert result["posterior"] == posterior


def test_native_failure_with_unusable_identity_is_retained(paired_models):
    supported, _ = paired_models
    reference = infer("hmm", supported, RECORD)
    response = json.dumps({
        "protocol_version": PROTOCOL_VERSION,
        "status": "failed",
        "executed": True,
        "used_backend": [],
        "diagnostics": {},
    })
    result = _decode_response(response, "", 1, "numpyro")
    assert result["status"] == "failed" and result["used_backend"] == []
    agreement = _agreement("categorical_hmm", reference, result)
    assert agreement["status"] == "not_assessed"


@pytest.mark.backend
@pytest.mark.parametrize("backend", ["numpyro", "rxinfer"])
def test_optional_backend_on_paired_support_controls(paired_models, backend, tmp_path, monkeypatch):
    monkeypatch.setenv("ACTIVE_COMPUTEFERENCE_STATE", str(tmp_path / "state"))
    supported, impossible = paired_models
    positive = compare_backends("hmm", supported, RECORD, backends=("analytic", backend))
    negative = compare_backends("hmm", impossible, RECORD, backends=("analytic", backend))
    absent = negative["results"][backend]
    assert absent["executed"] is False and absent["used_backend"] is None and absent["posterior"] is None
    assert negative["agreements"][backend]["status"] == "not_assessed"
    assert negative["qualification_status"] == "not_qualified"
    if absent["status"] == "unavailable":
        assert absent["error"]["code"] == "native_guest_required"
        assert positive["results"][backend]["status"] == "unavailable"
    else:
        assert absent["status"] == "impossible_evidence"
        assert absent["diagnostics"]["model_admission"] == "zero_probability_observation_sequence"
        assert "before native execution" in negative["agreements"][backend]["reason"]

    native = positive["results"][backend]
    if native["status"] in ("unavailable", "unsupported"):
        code = native["error"]["code"]
        assert native["posterior"] is None
        assert positive["agreements"][backend]["status"] == "not_assessed"
        assert positive["qualification_status"] == "not_qualified"
        if native["status"] == "unavailable":
            assert native["executed"] is False and native["used_backend"] is None
            if absent["status"] == "unavailable":
                assert code == "native_guest_required"
            else:
                backend_codes = {
                    "numpyro": {"enumeration_dependency_unavailable"},
                    "rxinfer": {"runtime_unavailable", "project_unavailable"},
                }
                assert code in {"native_transport_runtime-unavailable", "dependency_unavailable"} | backend_codes[backend]
        else:
            assert code == "numeric_precision_unsupported"
        pytest.skip(f"{backend} unverified: {code}")
    _assert_supported(native, _enumerate(supported, RECORD), backend)
    assert positive["agreements"][backend]["status"] == "passed"
