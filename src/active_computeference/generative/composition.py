"""Bounded, authored shared-regime joints over actual local GNN models.

The declared law is p(z) product_i p_i(x_i, y_i | z).  Components are
conditionally independent only under the supplied modeling assumptions.  This
module does not turn ontology relations or native contracts into likelihoods.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import math
import sys
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator
from scipy.special import logsumexp

from ..files import read_project_regular
from ..inference import infer
from ..inference.models import FAMILIES, has_hmm_support, prepare
from ..inference.precision import NumericPrecisionError, posterior_reasons
from ..json_codec import canonical, digest
from ..json_codec import loads as strict_loads
from ..notation import load_model
from ..notation.parser_release import ACTIVE_RELEASE
from ..paths import project_root

SPEC_VERSION = "active-computeference.finite-regime-composition.v1"
RESULT_VERSION = "active-computeference.finite-regime-result.v1"
MAX_REGIMES = 8
MAX_COMPONENTS = 32
MAX_OBSERVATIONS = 4096
MAX_WORK_UNITS = 2_000_000
MAX_CONDITIONAL_FACTORS = 512
MAX_SOURCE_BYTES = 32 * 1024 * 1024
MAX_SPEC_BYTES = 2 * 1024 * 1024
Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$")]
Text = Annotated[str, StringConstraints(min_length=1, max_length=4096, strip_whitespace=True)]
LAW = "p(z, local_latents, observations) = p(z) * product_i p_i(local_latents_i, observations_i | z)"
LIMITS = [
    "Conditional independence across component observation blocks is an authored assumption, not established by profile names or distinct input values.",
    "Units and observable names are declarations; source/byte checks do not authenticate native measurements, model adequacy or causal mechanisms.",
    "Missing outcomes and observed context assignments are conditioned on; no missingness or context-allocation mechanism is inferred.",
    "Conditional posteriors are retained by regime. A mixture is not relabeled as one Beta, Gaussian, HMM or state-space posterior.",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class RegimeSpec(_Strict):
    regime_id: Identifier
    prior: float = Field(gt=0, le=1, allow_inf_nan=False)


class ComponentSpec(_Strict):
    component_id: Identifier
    profile_id: Annotated[str, StringConstraints(pattern=r"^(H(0[1-9]|1[0-4])|S(0[1-9]|1[0-6]))$")] | None = (
        None
    )
    mathematical_control: Text | None = None
    observable_id: Identifier
    units: Text
    model_refs: dict[Identifier, str] = Field(min_length=1, max_length=MAX_REGIMES)
    observations: list[Any] = Field(max_length=MAX_OBSERVATIONS)

    @model_validator(mode="after")
    def identity(self):
        if (self.profile_id is None) == (self.mathematical_control is None):
            raise ValueError("provide exactly one profile_id or mathematical_control label")
        for name in self.model_refs.values():
            path = PurePosixPath(name)
            if (
                path.is_absolute()
                or ".." in path.parts
                or "\\" in name
                or path.parts[:1] != ("models",)
                or not name.endswith(".gnn.md")
                or str(path) != name
                or len(name.encode()) > 4096
            ):
                raise ValueError("model_refs require contained explicit models/*.gnn.md paths")
        return self


class CompositionSpec(_Strict):
    schema_version: Literal["active-computeference.finite-regime-composition.v1"]
    composition_id: Identifier
    scope: Text
    assumptions: list[Text] = Field(min_length=1, max_length=32)
    regimes: list[RegimeSpec] = Field(min_length=1, max_length=MAX_REGIMES)
    components: list[ComponentSpec] = Field(min_length=1, max_length=MAX_COMPONENTS)

    @model_validator(mode="after")
    def complete(self):
        names = [row.regime_id for row in self.regimes]
        if len(set(names)) != len(names):
            raise ValueError("regime identities must be unique")
        if not math.isclose(math.fsum(row.prior for row in self.regimes), 1.0, rel_tol=0, abs_tol=1e-12):
            raise ValueError("explicit regime priors must sum to one; no normalization is performed")
        for field in ("component_id", "observable_id"):
            values = [getattr(row, field) for row in self.components]
            if len(set(values)) != len(values):
                raise ValueError(field + " identities must be unique")
        if sum(len(row.observations) for row in self.components) > MAX_OBSERVATIONS:
            raise ValueError("composition exceeds the total observation budget")
        if any(set(row.model_refs) != set(names) for row in self.components):
            raise ValueError("every component requires exactly one real GNN reference per regime")
        return self


class CompositionError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _source_names(spec):
    names = set()
    for component in spec.components:
        for name in component.model_refs.values():
            names.update((name, name.removesuffix(".gnn.md") + ".stack.yaml"))
    return sorted(names)


def _sources(root, names):
    package = Path(__file__).resolve().parents[1]
    implementation = {"generative/composition.py", "files.py", "json_codec.py", "paths.py"}
    implementation.update(
        str(p.relative_to(package))
        for folder in ("inference", "notation")
        for p in (package / folder).glob("*.py")
    )
    result, total = {}, 0
    for key, base, name in [(name, root, name) for name in names] + [
        ("@implementation/" + name, package, name) for name in sorted(implementation)
    ]:
        payload = read_project_regular(base, name, 2 * 1024 * 1024)
        total += len(payload)
        if total > MAX_SOURCE_BYTES:
            raise CompositionError("source_budget_exceeded", "selected composition sources exceed 32 MiB")
        result[key] = {"sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload)}
    return result


def _axes(model):
    family, p = FAMILIES.get(model["family"]), model["parameters"]
    if family is None:
        raise CompositionError(
            "unsupported_component_family", "only the five ordinary inference families compose"
        )
    if family == "contextual_beta_bernoulli":
        return {"contexts": model["metadata"]["interface"]["contexts"], "rate_parameters": len(p["alpha"])}
    if family == "categorical_hmm":
        return {"states": len(p["initial"]), "categories": len(p["emission"][0])}
    return (
        {"rate_parameters": 1}
        if family == "beta_bernoulli"
        else {"latent_dimension": 1, "observation_dimension": 1}
    )


def _admit(spec, root, before, *, _parser_release=ACTIVE_RELEASE):
    loaded, prepared, components, work, factors = {}, {}, [], 0, 0
    for component in spec.components:
        variants, contract = {}, None
        for regime in spec.regimes:
            name = component.model_refs[regime.regime_id]
            if name not in loaded:
                model = load_model(root / name, _parser_release=_parser_release)
                if model["provenance"]["gnn_sha256"] != before[name]["sha256"] or (
                    model["provenance"]["sidecar_sha256"]
                    != before[name.removesuffix(".gnn.md") + ".stack.yaml"]["sha256"]
                ):
                    raise CompositionError("source_changed", "GNN loading differs from captured source bytes")
                loaded[name] = model
            model = loaded[name]
            if not model["executable"]:
                raise CompositionError(
                    "nonexecutable_component", "semantic projections cannot supply numerical likelihoods"
                )
            if component.profile_id is not None and (
                model["metadata"].get("layer_id") != component.profile_id
                or model["metadata"].get("role") != "empirical"
            ):
                raise CompositionError(
                    "profile_model_mismatch",
                    "profile components require matching actual empirical GNN identities",
                )
            axes = _axes(model)
            interface = model["metadata"].get("interface") or {}
            if not isinstance(interface, dict):
                raise CompositionError(
                    "incompatible_component_axes", "source interface metadata must be an object or absent"
                )
            declared_units, declared_observable = interface.get("units"), interface.get("observable_id")
            if declared_units is not None and declared_units != component.units:
                raise CompositionError(
                    "incompatible_component_units",
                    "source-declared units differ from the explicit component units",
                )
            if declared_observable is not None and declared_observable != component.observable_id:
                raise CompositionError(
                    "incompatible_component_observable",
                    "source-declared observable differs from the component",
                )
            value = prepare(model["family"], model["parameters"], component.observations)
            horizon = (model.get("time") or {}).get("horizon")
            if horizon is not None and (
                type(horizon) is not int or horizon < 1 or len(value["observations"]) > horizon
            ):
                raise CompositionError(
                    "model_horizon_exceeded", "observations exceed the source-declared GNN horizon"
                )
            calibration = model["metadata"].get("calibration") or {}
            if not isinstance(calibration, dict):
                raise CompositionError(
                    "incompatible_component_contract", "calibration metadata must be an object or absent"
                )
            observation_contract = {
                "native_contract": model["metadata"].get("native_contract"),
                "interface": interface,
                "contracts": model["metadata"].get("contracts"),
                "calibration": {k: v for k, v in calibration.items() if k not in ("prior", "status")},
            }
            signature = (
                value["family"],
                model["metadata"]["role"],
                model["metadata"].get("layer_id"),
                axes,
                observation_contract,
                horizon,
            )
            if contract is not None and canonical(list(contract)) != canonical(list(signature)):
                raise CompositionError(
                    "incompatible_component_axes",
                    "regime variants must preserve family, role, layer and ordered axes",
                )
            contract = signature
            count = len(value["observations"])
            work += max(1, count) * (axes["states"] ** 2 if value["family"] == "categorical_hmm" else 1)
            if value["family"] == "contextual_beta_bernoulli":
                work += axes["rate_parameters"]
            factors += axes.get("rate_parameters", 1)
            if factors > MAX_CONDITIONAL_FACTORS:
                raise CompositionError(
                    "factor_budget_exceeded", "composition exceeds 512 retained scalar/context factors"
                )
            if work > MAX_WORK_UNITS:
                raise CompositionError(
                    "work_budget_exceeded", "composition exceeds its 2,000,000 family-work-unit budget"
                )
            variants[regime.regime_id] = value
        first = variants[spec.regimes[0].regime_id]
        observed = sum(
            (row["value"] is not None if isinstance(row, dict) else row is not None)
            for row in first["observations"]
        )
        components.append(
            {
                "component_id": component.component_id,
                "profile_id": component.profile_id,
                "mathematical_control": component.mathematical_control,
                "observable_id": component.observable_id,
                "units": component.units,
                "family": contract[0],
                "role": contract[1],
                "axes": contract[3],
                "model_contract": {"observation": contract[4], "declared_horizon": contract[5]},
                "model_refs": dict(component.model_refs),
                "observation_count": len(first["observations"]),
                "observed_count": observed,
                "missing_count": len(first["observations"]) - observed,
            }
        )
        prepared[component.component_id] = variants
    return prepared, components, work


def _local_evidence(result):
    if result["status"] == "impossible_evidence":
        return None
    if result["status"] != "completed":
        raise CompositionError(
            "component_inference_incomplete", "a requested analytic component did not complete"
        )
    posterior = result["posterior"]
    values = (
        [row["log_evidence"] for row in posterior["contexts"]]
        if result["family"] == "contextual_beta_bernoulli"
        else [posterior["log_evidence"]]
    )
    if any(type(x) not in (int, float) or not math.isfinite(x) for x in values):
        raise NumericPrecisionError("completed local evidence must be finite")
    return _finite_sum(values, "local log evidence exceeds float64 range")


def _finite_sum(values, message):
    """Exact float64 sum of finite values; an unrepresentable total is a typed refusal.

    ``math.fsum`` never returns a nonfinite total for finite inputs: it raises a raw
    ``OverflowError`` instead, which is converted here so no caller can leak it.
    """
    try:
        return math.fsum(values)
    except OverflowError as error:
        raise NumericPrecisionError(message) from error


def _weights(spec, evidence):
    supported = [x for x in evidence if x is not None]
    if not supported:
        return None, None
    center = max(supported)
    scores = []
    for regime, value in zip(spec.regimes, evidence, strict=True):
        score = -math.inf if value is None else value - center + math.log(regime.prior)
        if value is not None and not math.isfinite(score):
            raise NumericPrecisionError("finite regime log-evidence difference exceeds float64 range")
        scores.append(score)
    normalizer = float(logsumexp(scores))
    probabilities = [math.exp(x - normalizer) for x in scores]
    if any(value is not None and weight == 0 for value, weight in zip(evidence, probabilities, strict=True)):
        raise NumericPrecisionError("positive regime posterior is below float64 output range")
    total = center + normalizer
    if not math.isfinite(total):
        raise NumericPrecisionError("joint log evidence exceeds float64 range")
    return probabilities, total


def _validate_conditional(model, response, seed=0):
    expected = {
        "family": model["family"],
        "requested_backend": "analytic",
        "model_sha256": digest({"family": model["family"], "parameters": model["parameters"]}),
        "input_sha256": digest(model["observations"]),
    }
    if not isinstance(response, dict) or any(response.get(k) != v for k, v in expected.items()):
        raise CompositionError(
            "invalid_conditional_identity", "conditional model/input/backend identity differs"
        )
    if type(response.get("seed")) is not int or response["seed"] != seed:
        raise CompositionError("invalid_conditional_identity", "conditional seed identity differs")
    status = response.get("status")
    if status not in ("completed", "impossible_evidence", "unsupported", "failed", "invalid"):
        raise CompositionError("invalid_conditional_status", "unrecognized analytic conditional outcome")
    if status not in ("completed", "impossible_evidence"):
        return
    if response.get("used_backend") != "analytic" or response.get("executed") is not True:
        raise CompositionError(
            "invalid_conditional_identity", "conditional response lacks actual analytic execution identity"
        )
    supported = (
        has_hmm_support(model["parameters"], model["observations"])
        if model["family"] == "categorical_hmm"
        else True
    )
    if (status == "impossible_evidence") == supported:
        raise CompositionError(
            "invalid_conditional_support", "conditional status contradicts actual Boolean model support"
        )
    if status == "impossible_evidence":
        return
    if model["family"] == "contextual_beta_bernoulli":
        count = len(model["parameters"]["alpha"])
        factors, posterior = response.get("context_results"), response.get("posterior")
        if (
            not isinstance(factors, list)
            or len(factors) != count
            or not isinstance(posterior, dict)
            or set(posterior) != {"contexts"}
            or not isinstance(posterior["contexts"], list)
            or len(posterior["contexts"]) != count
        ):
            raise CompositionError(
                "invalid_conditional_axes", "contextual result does not retain its exact factor axis"
            )
        for index, factor in enumerate(factors):
            scalar = prepare(
                "beta_bernoulli",
                {key: model["parameters"][key][index] for key in ("alpha", "beta")},
                [row["value"] for row in model["observations"] if row["context"] == index],
            )
            _validate_conditional(scalar, factor, (seed + index) % 2**32)
            if factor["status"] != "completed":
                raise CompositionError(
                    "invalid_conditional_status", "completed contextual parent has an unsuccessful factor"
                )
        if canonical(posterior) != canonical({"contexts": [factor["posterior"] for factor in factors]}):
            raise CompositionError(
                "invalid_conditional_axes", "contextual parent and factor posteriors differ"
            )
    else:
        reasons = posterior_reasons(model, response)
        if reasons:
            raise CompositionError("invalid_conditional_support", "; ".join(reasons))


def _no_unsuccessful_weights(result):
    if (
        result["posterior"]["regime_probabilities"] is not None
        or canonical(result.get("regimes", [])) != canonical([])
        or result.get("log_evidence") is not None
    ):
        raise CompositionError(
            "invalid_composition_weights",
            "unsuccessful outcomes cannot advertise regime weights or joint evidence",
        )


def _identities(spec, before):
    raw = spec.model_dump()
    model = {
        **raw,
        "components": [{k: v for k, v in row.items() if k != "observations"} for row in raw["components"]],
    }
    data = {row.component_id: row.observations for row in spec.components}
    return {
        "spec_sha256": digest(raw),
        "model_sha256": digest({"spec": model, "sources": before}),
        "input_sha256": digest(data),
    }


def _seal(value):
    return {**value, "result_sha256": digest(value)}


def _runtime():
    return {
        "python": sys.version.split()[0],
        **{name: importlib.metadata.version(name) for name in ("numpy", "scipy", "pydantic")},
    }


def compose_models(spec, *, root=None, _parser_release=ACTIVE_RELEASE) -> dict:
    """Condition an explicit finite shared-regime joint using analytic models.

    Direct use with mathematical fixtures is host-safe. Application-data public
    operation admission remains with the project's VM-aware operation registry.
    No default prior, observations, native backend, sampling or Store is used.
    """
    result = {
        "schema_version": RESULT_VERSION,
        "kind": "FiniteRegimeComposition",
        "status": "invalid",
        "joint_law": LAW,
        "native_qualification": False,
        "causal_identification": False,
        "empirical_observations_generated": False,
        "limitations": list(LIMITS),
        "posterior": {"regime_probabilities": None, "conditional_results": {}},
    }
    result["runtime"] = _runtime()
    try:
        frozen = canonical(spec)
        if len(frozen) > MAX_SPEC_BYTES:
            raise CompositionError("spec_budget_exceeded", "composition request exceeds 2 MiB")
        request = CompositionSpec.model_validate(strict_loads(frozen))
        root = Path(root or project_root()).resolve(strict=True)
        names = _source_names(request)
        before = _sources(root, names)
        result.update(
            composition_id=request.composition_id,
            scope=request.scope,
            assumptions=request.assumptions,
            spec=request.model_dump(),
            **_identities(request, before),
        )
        result["source_receipt"] = {"before": before, "after": None, "stable": False}
        prepared, components, work = _admit(request, root, before, _parser_release=_parser_release)
        result.update(components=components, family_work_units=work, used_backend="analytic")
        conditional = result["posterior"]["conditional_results"]
        evidence, failures = [], []
        for regime in request.regimes:
            rows = conditional[regime.regime_id] = {}
            local = []
            for component in request.components:
                model = prepared[component.component_id][regime.regime_id]
                response = infer(
                    model["family"], model["parameters"], model["observations"], backend="analytic"
                )
                rows[component.component_id] = response
                if response["status"] not in ("completed", "impossible_evidence"):
                    failures.append(response)
                else:
                    local.append(_local_evidence(response))
            value = (
                None
                if failures or any(x is None for x in local)
                else _finite_sum(local, "regime log evidence exceeds float64 range")
            )
            evidence.append(value)
        after = _sources(root, names)
        result["source_receipt"].update(after=after, stable=before == after)
        if before != after:
            raise CompositionError("source_changed", "composition sources changed; no posterior is admitted")
        if failures:
            result["status"] = (
                "unsupported" if any(row["status"] == "unsupported" for row in failures) else "failed"
            )
            result["error"] = {
                "code": "component_inference_incomplete",
                "message": "inspect retained conditional results; no component was substituted",
            }
            return _seal(result)
        weights, total = _weights(request, evidence)
        result["regimes"] = [
            {
                "regime_id": row.regime_id,
                "prior": row.prior,
                "log_evidence": value,
                "posterior_probability": None if weights is None else weights[index],
            }
            for index, (row, value) in enumerate(zip(request.regimes, evidence, strict=True))
        ]
        result["log_evidence"] = total
        result["status"] = "impossible_evidence" if weights is None else "completed"
        result["posterior"]["regime_probabilities"] = (
            None
            if weights is None
            else {row.regime_id: weights[index] for index, row in enumerate(request.regimes)}
        )
        return _seal(result)
    except (NumericPrecisionError, OverflowError) as error:
        result["status"], code = "unsupported", "numeric_precision_unsupported"
        message = str(error)
    except CompositionError as error:
        result["status"], code = ("stale" if error.code == "source_changed" else "invalid"), error.code
        message = str(error)
    except (ValidationError, ValueError, TypeError, KeyError, OSError) as error:
        result["status"], code = "invalid", "composition_admission_failed"
        message = str(error)
    if "source_receipt" in result:
        try:
            after = _sources(root, names)
            stable = after == result["source_receipt"]["before"]
            result["source_receipt"].update(after=after, stable=stable)
            if not stable:
                result["status"], code, message = (
                    "stale",
                    "source_changed",
                    "composition sources changed; no posterior is admitted",
                )
        except (ValueError, OSError):
            result["status"], code, message = (
                "stale",
                "source_changed",
                "composition sources could not be revalidated",
            )
    result["error"] = {"code": code, "message": message}
    result["posterior"]["regime_probabilities"] = None
    return _seal(result)


def validate_composition_result(result, *, root=None) -> dict:
    """Validate retained identities/sources/evidence algebra, without refitting.

    This is integrity and consistency checking, not authentication of a producer
    or an independent recomputation of its conditional posterior values.
    """
    if not isinstance(result, dict) or result.get("schema_version") != RESULT_VERSION:
        raise CompositionError("invalid_composition_result", "unsupported composition result schema")
    body = {k: v for k, v in result.items() if k != "result_sha256"}
    if result.get("result_sha256") != digest(body):
        raise CompositionError("invalid_composition_result", "composition result digest differs")
    if any(
        result.get(key) is not False
        for key in ("native_qualification", "causal_identification", "empirical_observations_generated")
    ):
        raise CompositionError(
            "invalid_composition_scope", "mathematical receipts cannot acquire native/causal qualification"
        )
    runtime = result.get("runtime")
    if (
        not isinstance(runtime, dict)
        or set(runtime) != {"python", "numpy", "scipy", "pydantic"}
        or any(not isinstance(v, str) or not 1 <= len(v) <= 128 for v in runtime.values())
    ):
        raise CompositionError(
            "invalid_composition_runtime", "producer runtime version receipt is incomplete"
        )
    request = CompositionSpec.model_validate(result["spec"])
    root = Path(root or project_root()).resolve(strict=True)
    current = _sources(root, _source_names(request))
    receipt = result.get("source_receipt", {})
    if (
        receipt.get("stable") is not True
        or receipt.get("before") != current
        or receipt.get("after") != current
    ):
        raise CompositionError(
            "source_changed", "retained composition is not bound to current stable source bytes"
        )
    if any(result.get(key) != value for key, value in _identities(request, current).items()):
        raise CompositionError("invalid_composition_identity", "retained model/input/spec identities differ")
    prepared, components, work = _admit(request, root, current)
    if (
        canonical(result.get("components")) != canonical(components)
        or type(result.get("family_work_units")) is not int
        or result["family_work_units"] != work
    ):
        raise CompositionError(
            "invalid_composition_axes", "retained component declarations differ from actual GNN models"
        )
    if result.get("status") not in ("completed", "impossible_evidence", "unsupported", "failed"):
        raise CompositionError(
            "invalid_composition_status", "no stable admitted mathematical composition is retained"
        )
    conditional = result["posterior"]["conditional_results"]
    if set(conditional) != {row.regime_id for row in request.regimes}:
        raise CompositionError("invalid_conditional_results", "retained regime results are incomplete")
    evidence, failures, unrepresentable = [], [], None
    for regime in request.regimes:
        rows = conditional[regime.regime_id]
        if set(rows) != {row.component_id for row in request.components}:
            raise CompositionError("invalid_conditional_results", "retained component results are incomplete")
        admitted = []
        for component in request.components:
            model, response = prepared[component.component_id][regime.regime_id], rows[component.component_id]
            _validate_conditional(model, response)
            if response["status"] not in ("completed", "impossible_evidence"):
                failures.append(response)
            else:
                admitted.append(response)
        try:
            local = [_local_evidence(response) for response in admitted]
            value = (
                None
                if failures or any(x is None for x in local)
                else _finite_sum(local, "regime log evidence exceeds float64 range")
            )
        except NumericPrecisionError as error:
            # Same typed outcome the producer retains; never a raw OverflowError.
            unrepresentable, value = error, None
        evidence.append(value)
    if failures:
        if (
            result["status"] not in ("unsupported", "failed")
            or result["posterior"]["regime_probabilities"] is not None
        ):
            raise CompositionError(
                "invalid_composition_status", "an unsuccessful component cannot acquire mixture probabilities"
            )
        _no_unsuccessful_weights(result)
    else:
        try:
            if unrepresentable is not None:
                raise unrepresentable
            weights, total = _weights(request, evidence)
        except NumericPrecisionError:
            if result["status"] != "unsupported" or result["posterior"]["regime_probabilities"] is not None:
                raise CompositionError(
                    "invalid_composition_status", "unrepresentable weights cannot acquire a posterior"
                )
            _no_unsuccessful_weights(result)
        else:
            expected = (
                None
                if weights is None
                else {row.regime_id: weights[i] for i, row in enumerate(request.regimes)}
            )
            if canonical(result["posterior"]["regime_probabilities"]) != canonical(expected) or canonical(
                result.get("log_evidence")
            ) != canonical(total):
                raise CompositionError(
                    "invalid_composition_weights", "retained shared-regime evidence algebra differs"
                )
            expected_rows = [
                {
                    "regime_id": row.regime_id,
                    "prior": row.prior,
                    "log_evidence": evidence[i],
                    "posterior_probability": None if weights is None else weights[i],
                }
                for i, row in enumerate(request.regimes)
            ]
            expected_status = "impossible_evidence" if weights is None else "completed"
            if (
                canonical(result.get("regimes")) != canonical(expected_rows)
                or result["status"] != expected_status
            ):
                raise CompositionError(
                    "invalid_composition_weights", "displayed regimes/status differ from retained evidence"
                )
    if _sources(root, _source_names(request)) != current:
        raise CompositionError("source_changed", "composition source bytes changed during validation")
    return {
        "status": "passed",
        "source_files": len(current),
        "components": len(components),
        "scope": "source/input/schema and retained evidence recombination only; conditional posteriors were not refitted",
    }
